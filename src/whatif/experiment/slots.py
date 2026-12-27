"""Runs each posting slot from opening to release: pick a video, hold it for review, let it go.

Guarantees, in order of importance:
  1. No video is released before its owner has had the full review window, counted from the moment
     the preview was delivered. A preview that never arrives means no post.
  2. Released groups follow the rotation exactly. A missed slot hands its place to the next slot,
     and another group is never substituted.
  3. Nothing is released later than the grace period, so an outage never ends in a burst of posts.

Every method runs in one write transaction, so a veto and a release can never both succeed.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from whatif.config import AppConfig
from whatif.db.engine import Database
from whatif.db.models import Publication, Review, RotationEpoch, Slot, Video
from whatif.db.states import transition
from whatif.domain import Group, Platform, ReviewDecision, ReviewMode, SlotStatus, VideoState
from whatif.experiment.rotation import RotationPlan

DAY = dt.timedelta(days=1)
MAX_BACKFILL = dt.timedelta(days=30)


class MissReason(StrEnum):
    NO_VIDEO = "no finished video was ready for this group"
    VETOED = "the video was vetoed too late to review a replacement"
    NOT_DELIVERED = "the preview never reached you"
    NOT_APPROVED = "the video was not approved in time"
    WINDOW_UNFINISHED = "the review window ended too late for this slot"
    OFFLINE = "the system was not running"


@dataclass(frozen=True)
class SlotOpened:
    slot_id: int
    group: Group
    scheduled_at: dt.datetime


@dataclass(frozen=True)
class PreviewDue:
    """Send this video to the owner, then call `preview_delivered`."""

    slot_id: int
    video_id: str


@dataclass(frozen=True)
class BufferEmpty:
    slot_id: int
    group: Group


@dataclass(frozen=True)
class SlotReleased:
    slot_id: int
    video_id: str
    late_by: dt.timedelta


@dataclass(frozen=True)
class SlotMissed:
    slot_id: int
    group: Group
    scheduled_at: dt.datetime
    reason: MissReason


SlotEvent = SlotOpened | PreviewDue | BufferEmpty | SlotReleased | SlotMissed


class TooLate(Exception):
    """The video has already been handed to the publishers."""


class SlotService:
    def __init__(self, db: Database, config: AppConfig) -> None:
        self.db = db
        self.config = config

    # --- called by the scheduler -------------------------------------------------------------

    def tick(self, now: dt.datetime) -> list[SlotEvent]:
        """Do whatever is due. Safe to call at any interval and after any outage."""
        with self.db.write() as session:
            events: list[SlotEvent] = []
            slot = self._open_slot(session)
            if slot is None:
                slot = self._open_next(session, now, events)
            if slot is not None:
                self._advance(session, slot, now, events)
            return events

    # --- called by the messaging worker ------------------------------------------------------

    def preview_delivered(self, slot_id: int, video_id: str, now: dt.datetime) -> dt.datetime | None:
        """Start the review clock. Returns the veto deadline, or None if there is no time limit."""
        with self.db.write() as session:
            review = self._review(session, slot_id, video_id)
            if review.preview_sent_at is None:
                review.preview_sent_at = now
                if self.config.review.mode is ReviewMode.VETO_WINDOW:
                    review.deadline = now + self.config.review.window
            return review.deadline

    def approve(self, video_id: str, now: dt.datetime) -> None:
        """The owner is happy: no need to wait for the window to finish."""
        with self.db.write() as session:
            slot = self._slot_holding(session, video_id)
            if slot is None:
                raise TooLate(video_id)
            self._decide(self._review(session, slot.id, video_id), ReviewDecision.APPROVED, now)

    def veto(self, video_id: str, now: dt.datetime, note: str | None = None) -> list[SlotEvent]:
        """Discard a video for good. If its slot is still winnable, a replacement is lined up."""
        with self.db.write() as session:
            video = session.get_one(Video, video_id)
            if video.state in (VideoState.RELEASED, VideoState.DONE):
                raise TooLate(video_id)
            if video.state is VideoState.VETOED:
                return []
            events: list[SlotEvent] = []
            slot = self._slot_holding(session, video_id)
            transition(session, video, VideoState.VETOED)
            if slot is not None:
                review = self._review(session, slot.id, video_id)
                review.note = note
                self._decide(review, ReviewDecision.VETOED, now)
                slot.video_id = None
                session.flush()
                self._advance(session, slot, now, events)
            return events

    # --- slot lifecycle ----------------------------------------------------------------------

    def _open_next(self, session: Session, now: dt.datetime, events: list[SlotEvent]) -> Slot | None:
        epoch = self._epoch(session, now)
        latest = session.scalar(select(func.max(Slot.scheduled_at)))
        # Starting from the epoch stops a new schedule from inventing misses in its own past.
        since = max(latest or epoch.started_at, epoch.started_at, now - MAX_BACKFILL)
        for scheduled_at in self._slot_times(since, now + self._lead(session, now)):
            slot = self._new_slot(session, epoch, scheduled_at)
            if now <= scheduled_at + self.config.schedule.grace:
                events.append(SlotOpened(slot.id, slot.group_id, scheduled_at))
                return slot
            self._miss(session, slot, MissReason.OFFLINE, now, events)
        return None

    def _advance(self, session: Session, slot: Slot, now: dt.datetime, events: list[SlotEvent]) -> None:
        cutoff = slot.scheduled_at + self.config.schedule.grace
        if slot.video_id is None:
            needs_review = self._mode(session, now) is ReviewMode.VETO_WINDOW
            earliest_release = now + self.config.review.window if needs_review else now
            if earliest_release > cutoff:
                self._miss(session, slot, self._why_unfilled(session, slot), now, events)
                return
            if not self._assign(session, slot, now, events):
                return

        assert slot.video_id is not None
        review = self._review(session, slot.id, slot.video_id)
        if now > cutoff:
            self._miss(session, slot, self._why_unreviewed(review), now, events)
        elif review.decision is ReviewDecision.PENDING and review.preview_sent_at is None:
            events.append(PreviewDue(slot.id, slot.video_id))  # repeated until delivery is confirmed
        elif review.decision is ReviewDecision.PENDING and review.deadline and review.deadline > cutoff:
            self._miss(session, slot, MissReason.WINDOW_UNFINISHED, now, events)
        elif now >= slot.scheduled_at and self._cleared(review, now):
            self._release(session, slot, now, events)

    def _assign(self, session: Session, slot: Slot, now: dt.datetime, events: list[SlotEvent]) -> bool:
        video = self._next_ready(session, slot)
        if video is None:
            events.append(BufferEmpty(slot.id, slot.group_id))
            return False
        transition(session, video, VideoState.RESERVED)
        slot.video_id = video.id
        review = session.scalar(select(Review).where(Review.slot_id == slot.id, Review.video_id == video.id))
        if review is None:
            review = Review(slot_id=slot.id, video_id=video.id, decision=ReviewDecision.PENDING)
            session.add(review)
        if self._mode(session, now) is ReviewMode.AUTO:
            self._decide(review, ReviewDecision.ELAPSED, now)
        session.flush()
        return True

    def _release(self, session: Session, slot: Slot, now: dt.datetime, events: list[SlotEvent]) -> None:
        assert slot.video_id is not None
        review = self._review(session, slot.id, slot.video_id)
        if review.decision is ReviewDecision.PENDING:
            self._decide(review, ReviewDecision.ELAPSED, now)
        transition(session, session.get_one(Video, slot.video_id), VideoState.RELEASED)
        transition(session, slot, SlotStatus.FILLED, released_at=now)
        for platform in self.config.publishers.enabled:
            session.add(
                Publication(
                    video_id=slot.video_id,
                    platform=platform,
                    backend=self._backend(platform),
                    dry_run=self.config.publishers.dry_run,
                    idempotency_key=f"{slot.video_id}:{platform}",
                    next_attempt_at=now,
                )
            )
        events.append(SlotReleased(slot.id, slot.video_id, max(now - slot.scheduled_at, dt.timedelta())))

    def _miss(
        self, session: Session, slot: Slot, reason: MissReason, now: dt.datetime, events: list[SlotEvent]
    ) -> None:
        if slot.video_id is not None:  # nothing wrong with the video: put it back in the buffer
            self._decide(self._review(session, slot.id, slot.video_id), ReviewDecision.WITHDRAWN, now)
            transition(session, session.get_one(Video, slot.video_id), VideoState.READY)
        transition(session, slot, SlotStatus.MISSED, video_id=None, miss_reason=reason.name.lower())
        events.append(SlotMissed(slot.id, slot.group_id, slot.scheduled_at, reason))

    # --- review rules ------------------------------------------------------------------------

    def _mode(self, session: Session, now: dt.datetime) -> ReviewMode:
        """The configured mode, until the trial period after the first live post is over."""
        review = self.config.review
        if review.mode is ReviewMode.VETO_WINDOW and review.auto_after_days is not None:
            first_live = session.scalar(
                select(func.min(Publication.published_at)).where(Publication.dry_run.is_(False))
            )
            if first_live is not None and now >= first_live + review.auto_after_days * DAY:
                return ReviewMode.AUTO
        return review.mode

    def _lead(self, session: Session, now: dt.datetime) -> dt.timedelta:
        return self.config.review.model_copy(update={"mode": self._mode(session, now)}).lead

    @staticmethod
    def _cleared(review: Review, now: dt.datetime) -> bool:
        if review.decision in (ReviewDecision.APPROVED, ReviewDecision.ELAPSED):
            return True
        return (
            review.decision is ReviewDecision.PENDING
            and review.deadline is not None
            and now >= review.deadline
        )

    @staticmethod
    def _why_unreviewed(review: Review) -> MissReason:
        if review.decision is not ReviewDecision.PENDING:
            return MissReason.OFFLINE  # cleared to go, but nobody was running to release it
        if review.preview_sent_at is None:
            return MissReason.NOT_DELIVERED
        return MissReason.NOT_APPROVED if review.deadline is None else MissReason.OFFLINE

    @staticmethod
    def _decide(review: Review, decision: ReviewDecision, now: dt.datetime) -> None:
        review.decision = decision
        review.decided_at = now

    def _why_unfilled(self, session: Session, slot: Slot) -> MissReason:
        vetoes = select(Review.id).where(Review.slot_id == slot.id, Review.decision == ReviewDecision.VETOED)
        if session.scalar(vetoes.limit(1)) is not None:
            return MissReason.VETOED
        return (
            MissReason.NO_VIDEO if self._next_ready(session, slot) is None else MissReason.WINDOW_UNFINISHED
        )

    # --- rotation and calendar ---------------------------------------------------------------

    def _epoch(self, session: Session, now: dt.datetime) -> RotationEpoch:
        """The current stretch of unchanged posting rules; a new one starts when the rules change."""
        rules = {
            "order": [str(group) for group in self.config.rotation.order],
            "weights": {str(g): self.config.rotation.weights[g] for g in Group},
            "timezone": self.config.schedule.timezone,
            "slots": [t.strftime("%H:%M") for t in self.config.schedule.slots],
            "dry_run": self.config.publishers.dry_run,
        }
        epoch = session.scalar(select(RotationEpoch).order_by(RotationEpoch.id.desc()).limit(1))
        if epoch is None or epoch.rules != rules:
            epoch = RotationEpoch(rules=rules, started_at=now)
            session.add(epoch)
            session.flush()
        return epoch

    def _new_slot(self, session: Session, epoch: RotationEpoch, scheduled_at: dt.datetime) -> Slot:
        position = session.scalar(
            select(func.count())
            .select_from(Slot)
            .where(Slot.epoch_id == epoch.id, Slot.status == SlotStatus.FILLED)
        )
        plan = self.plan()
        slot = Slot(
            scheduled_at=scheduled_at,
            epoch_id=epoch.id,
            position=position or 0,
            group_id=plan.group_at(position or 0),
            status=SlotStatus.OPEN,
        )
        session.add(slot)
        session.flush()
        return slot

    def plan(self) -> RotationPlan:
        rotation = self.config.rotation
        return RotationPlan.build(rotation.order, rotation.weights, len(self.config.schedule.slots))

    def _slot_times(self, after: dt.datetime, until: dt.datetime) -> Iterator[dt.datetime]:
        """Scheduled times in (after, until], as UTC, following the local clock through DST changes."""
        tz = self.config.schedule.tz
        day = after.astimezone(tz).date()
        while day <= until.astimezone(tz).date():
            for clock in self.config.schedule.slots:
                at = dt.datetime.combine(day, clock, tzinfo=tz).astimezone(dt.UTC)
                if after < at <= until:
                    yield at
            day += DAY

    # --- lookups -----------------------------------------------------------------------------

    @staticmethod
    def _open_slot(session: Session) -> Slot | None:
        return session.scalar(select(Slot).where(Slot.status == SlotStatus.OPEN))

    @staticmethod
    def _next_ready(session: Session, slot: Slot) -> Video | None:
        """The video of this slot's group that has waited longest."""
        return session.scalar(
            select(Video)
            .where(Video.state == VideoState.READY, Video.group_id == slot.group_id)
            .order_by(Video.ready_at, Video.id)
            .limit(1)
        )

    @staticmethod
    def _slot_holding(session: Session, video_id: str) -> Slot | None:
        return session.scalar(select(Slot).where(Slot.status == SlotStatus.OPEN, Slot.video_id == video_id))

    @staticmethod
    def _review(session: Session, slot_id: int, video_id: str) -> Review:
        return session.scalars(
            select(Review).where(Review.slot_id == slot_id, Review.video_id == video_id)
        ).one()

    def _backend(self, platform: Platform) -> str:
        if platform is Platform.YOUTUBE:
            return "youtube_direct"
        tiktok = self.config.publishers.tiktok
        return tiktok.provider if tiktok.backend == "audited_bridge" else tiktok.backend
