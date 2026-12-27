from __future__ import annotations

import datetime as dt
import multiprocessing as mp
import random
from collections import Counter
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from helpers import DAY, HOUR, MINUTE, add_video, make_config
from whatif.db import Database
from whatif.db.models import Publication, Review, Slot, Video
from whatif.domain import Group, PublicationState, SlotStatus, VideoState
from whatif.experiment.slots import (
    BufferEmpty,
    MissReason,
    PreviewDue,
    SlotEvent,
    SlotMissed,
    SlotOpened,
    SlotReleased,
    SlotService,
    TooLate,
)

NY = ZoneInfo("America/New_York")
MONDAY = dt.datetime(2027, 1, 4, tzinfo=NY)
FIRST = MONDAY + 12 * HOUR + 10 * MINUTE  # the 12:10 slot
OPENS = FIRST - 2 * HOUR - 10 * MINUTE


def service(db: Database, start: dt.datetime = MONDAY, **changes: Any) -> SlotService:
    slots = SlotService(db, make_config(**changes))
    assert slots.tick(start) == []  # records when this schedule began
    return slots


def stock(db: Database, each: int = 1) -> dict[Group, list[str]]:
    return {
        group: [add_video(db, group, MONDAY + i * MINUTE, name=f"{group}{i}") for i in range(each)]
        for group in Group
    }


def of(events: list[SlotEvent], kind: type) -> list[Any]:
    return [event for event in events if isinstance(event, kind)]


def rows(db: Database, model: Any) -> list[Any]:
    with db.read() as session:
        return list(session.scalars(select(model)))


def state(db: Database, video_id: str) -> VideoState:
    with db.read() as session:
        return session.get_one(Video, video_id).state


def open_and_preview(slots: SlotService, at: dt.datetime = OPENS) -> PreviewDue:
    [due] = of(slots.tick(at), PreviewDue)
    slots.preview_delivered(due.slot_id, due.video_id, at)
    return due


# --- the veto window ----------------------------------------------------------------------------


def test_nothing_happens_before_the_slot_opens(db: Database) -> None:
    slots = service(db)
    stock(db)
    assert slots.tick(OPENS - MINUTE) == []
    [opened, due] = slots.tick(OPENS)
    assert isinstance(opened, SlotOpened) and opened.group is Group.A and opened.scheduled_at == FIRST
    assert isinstance(due, PreviewDue) and due.video_id == "A0"


def test_an_unvetoed_video_goes_out_on_time_to_both_platforms(db: Database) -> None:
    slots = service(db)
    stock(db)
    open_and_preview(slots)
    assert slots.tick(FIRST - MINUTE) == []
    [released] = slots.tick(FIRST)
    assert isinstance(released, SlotReleased) and released.late_by == dt.timedelta()
    publications = rows(db, Publication)
    assert {p.platform for p in publications} == {"youtube", "tiktok"}
    assert all(p.state is PublicationState.QUEUED and p.dry_run for p in publications)


def test_the_window_is_two_hours_from_delivery_not_from_sending(db: Database) -> None:
    slots = service(db)
    stock(db)
    [due] = of(slots.tick(OPENS), PreviewDue)
    delivered = OPENS + 40 * MINUTE
    deadline = slots.preview_delivered(due.slot_id, due.video_id, delivered)
    assert deadline == delivered + 2 * HOUR and deadline > FIRST
    assert slots.tick(deadline - MINUTE) == []
    [released] = slots.tick(deadline)
    assert released.late_by == 30 * MINUTE


def test_a_second_delivery_report_does_not_restart_the_clock(db: Database) -> None:
    slots = service(db)
    stock(db)
    due = open_and_preview(slots)
    assert slots.preview_delivered(due.slot_id, due.video_id, OPENS + HOUR) == OPENS + 2 * HOUR


def test_a_video_you_never_saw_is_never_posted(db: Database) -> None:
    slots = service(db)
    stock(db)
    at = OPENS
    while at <= FIRST + 90 * MINUTE:
        assert of(slots.tick(at), SlotReleased) == []
        at += 10 * MINUTE
    [missed] = of(slots.tick(at), SlotMissed)
    assert missed.reason is MissReason.NOT_DELIVERED
    assert state(db, "A0") is VideoState.READY and rows(db, Publication) == []


def test_a_veto_brings_a_replacement_with_its_own_full_window(db: Database) -> None:
    slots = service(db)
    stock(db, each=2)
    open_and_preview(slots)
    vetoed_at = OPENS + 30 * MINUTE
    [due] = slots.veto("A0", vetoed_at, note="wrong caption")
    assert isinstance(due, PreviewDue) and due.video_id == "A1"
    deadline = slots.preview_delivered(due.slot_id, due.video_id, vetoed_at)
    assert deadline is not None and slots.tick(deadline - MINUTE) == []
    [released] = slots.tick(deadline)
    assert released.video_id == "A1"
    assert state(db, "A0") is VideoState.VETOED
    assert {p.video_id for p in rows(db, Publication)} == {"A1"}


def test_a_late_veto_skips_the_slot_and_keeps_group_a_next(db: Database) -> None:
    slots = service(db)
    stock(db, each=2)
    open_and_preview(slots)
    [missed] = slots.veto("A0", FIRST - 5 * MINUTE)
    assert missed.reason is MissReason.VETOED and state(db, "A1") is VideoState.READY
    [opened] = of(slots.tick(FIRST + 5 * HOUR), SlotOpened)
    assert opened.group is Group.A


def test_approving_early_removes_the_wait(db: Database) -> None:
    slots = service(db)
    stock(db, each=2)
    open_and_preview(slots)
    [due] = slots.veto("A0", OPENS + HOUR)
    slots.preview_delivered(due.slot_id, due.video_id, OPENS + HOUR)
    slots.approve("A1", OPENS + HOUR + MINUTE)
    [released] = slots.tick(FIRST)
    assert released.video_id == "A1" and released.late_by == dt.timedelta()


def test_you_can_veto_a_buffered_video_early_but_not_a_released_one(db: Database) -> None:
    slots = service(db)
    stock(db)
    assert slots.veto("B0", OPENS) == [] and state(db, "B0") is VideoState.VETOED
    assert slots.veto("B0", OPENS) == []
    open_and_preview(slots)
    slots.tick(FIRST)
    with pytest.raises(TooLate):
        slots.veto("A0", FIRST + MINUTE)
    with pytest.raises(TooLate):
        slots.approve("A0", FIRST + MINUTE)


def test_manual_mode_waits_for_a_yes(db: Database) -> None:
    slots = service(db, **{"review.mode": "manual"})
    stock(db)
    open_and_preview(slots)
    assert slots.tick(FIRST + 80 * MINUTE) == []
    [missed] = slots.tick(FIRST + 91 * MINUTE)
    assert missed.reason is MissReason.NOT_APPROVED


# --- switching to automatic after two weeks -----------------------------------------------------


def test_review_turns_off_two_weeks_after_the_first_live_post(db: Database) -> None:
    slots = service(db, **{"publishers.dry_run": False})
    stock(db, each=2)
    open_and_preview(slots)
    slots.tick(FIRST)
    with db.write() as session:
        for post in session.scalars(select(Publication)):
            post.state, post.published_at = PublicationState.PUBLISHED, FIRST

    last_reviewed = FIRST + 13 * DAY
    slots.tick(last_reviewed - 3 * HOUR)
    events = slots.tick(last_reviewed - 2 * HOUR)
    assert of(events, PreviewDue)
    slots.veto(of(events, PreviewDue)[0].video_id, last_reviewed)

    first_auto = FIRST + 15 * DAY
    slots.tick(first_auto - 3 * HOUR)
    assert of(slots.tick(first_auto - 2 * HOUR), SlotOpened) == []
    events = slots.tick(first_auto - 5 * MINUTE)
    assert of(events, SlotOpened) and not of(events, PreviewDue)
    assert of(slots.tick(first_auto), SlotReleased)


def test_dry_run_posts_do_not_start_the_two_week_clock(db: Database) -> None:
    slots = service(db)
    stock(db, each=2)
    open_and_preview(slots)
    slots.tick(FIRST)
    with db.write() as session:
        for post in session.scalars(select(Publication)):
            post.state, post.published_at = PublicationState.PUBLISHED, FIRST
    later = FIRST + 30 * DAY
    slots.tick(later - 3 * HOUR)
    assert of(slots.tick(later - 2 * HOUR), PreviewDue)


# --- misses, outages and the calendar -----------------------------------------------------------


def test_an_empty_buffer_misses_the_slot_and_never_borrows_another_group(db: Database) -> None:
    slots = service(db)
    add_video(db, Group.B, MONDAY)
    assert of(slots.tick(OPENS), BufferEmpty)
    [missed] = of(slots.tick(FIRST), SlotMissed)
    assert missed.group is Group.A and missed.reason is MissReason.NO_VIDEO
    assert rows(db, Publication) == []


def test_a_video_finished_just_in_time_still_makes_the_slot(db: Database) -> None:
    slots = service(db)
    slots.tick(OPENS)
    add_video(db, Group.A, OPENS, name="A0")
    due = open_and_preview(slots, OPENS + 30 * MINUTE)
    [released] = slots.tick(OPENS + 150 * MINUTE)
    assert released.video_id == due.video_id


def test_after_an_outage_old_slots_are_missed_not_posted_in_a_burst(db: Database) -> None:
    slots = service(db)
    stock(db, each=3)
    open_and_preview(slots)
    back = FIRST + 3 * DAY + 4 * HOUR
    events = slots.tick(back)  # settles the slot that was open when the host died
    events += slots.tick(back)
    assert of(events, SlotReleased) == [] and rows(db, Publication) == []
    assert len(of(events, SlotMissed)) == 7
    assert all(e.reason is MissReason.OFFLINE for e in of(events, SlotMissed))
    assert slots.tick(back) == []
    [opened] = of(slots.tick(FIRST + 3 * DAY + 5 * HOUR), SlotOpened)
    assert opened.group is Group.A


def test_changing_the_schedule_does_not_invent_past_misses(db: Database) -> None:
    slots = service(db)
    stock(db, each=2)
    open_and_preview(slots)
    slots.tick(FIRST)
    changed = SlotService(db, make_config(**{"schedule.slots": ["09:00", "19:10"]}))
    assert changed.tick(FIRST + DAY - HOUR) == []
    assert all(slot.status is not SlotStatus.MISSED for slot in rows(db, Slot))


def test_posting_time_follows_the_local_clock_through_dst(db: Database) -> None:
    start = dt.datetime(2027, 3, 13, 20, tzinfo=NY)  # US clocks go forward on 14 March 2027
    slots = service(db, start, **{"schedule.slots": ["12:10"]})
    stock(db)
    [opened] = of(slots.tick(dt.datetime(2027, 3, 14, 10, tzinfo=NY)), SlotOpened)
    assert opened.scheduled_at == dt.datetime(2027, 3, 14, 16, 10, tzinfo=dt.UTC)  # 12:10 at UTC-4


def test_only_one_slot_can_be_open(db: Database) -> None:
    slots = service(db)
    slots.tick(OPENS)
    with pytest.raises(IntegrityError), db.write() as session:
        slot = session.scalars(select(Slot)).one()
        session.add(
            Slot(
                scheduled_at=FIRST + DAY,
                epoch_id=slot.epoch_id,
                position=9,
                group_id="A",
                status=SlotStatus.OPEN,
            )
        )


# --- the whole thing over time ------------------------------------------------------------------


def test_21_quiet_days_give_a_perfectly_balanced_experiment(db: Database) -> None:
    slots = service(db)
    stock(db, each=14)
    at = MONDAY
    while at < MONDAY + 21 * DAY:
        for due in of(slots.tick(at), PreviewDue):
            slots.preview_delivered(due.slot_id, due.video_id, at)
        at += 10 * MINUTE
    filled = rows(db, Slot)
    assert len(filled) == 42 and all(slot.status is SlotStatus.FILLED for slot in filled)
    cells = Counter((s.group_id, s.scheduled_at.astimezone(NY).hour) for s in filled)
    assert set(cells.values()) == {7}
    weekdays = Counter((s.group_id, s.scheduled_at.astimezone(NY).weekday()) for s in filled)
    assert len(weekdays) == 21 and set(weekdays.values()) == {2}


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("per_day", [2, 3])
def test_guarantees_hold_under_random_trouble(db: Database, seed: int, per_day: int) -> None:
    """Random vetoes, lost previews, empty buffers and outages for three weeks."""
    rng = random.Random(seed)
    times = {2: ["12:10", "19:10"], 3: ["08:00", "13:30", "19:10"]}[per_day]
    slots = service(db, **{"schedule.slots": times})
    delivered: dict[tuple[int, str], dt.datetime] = {}
    vetoed: set[str] = set()
    released: list[SlotReleased] = []
    at, serial = MONDAY, 0
    while at < MONDAY + 21 * DAY:
        if rng.random() < 0.004:
            at += rng.random() * 2 * DAY  # about eight outages in three weeks
        if rng.random() < 0.03:
            serial += 1
            add_video(db, rng.choice(list(Group)), at, name=f"v{serial:03}")
        events = slots.tick(at)
        for due in of(events, PreviewDue):
            if rng.random() < 0.5:
                slots.preview_delivered(due.slot_id, due.video_id, at)
                delivered[due.slot_id, due.video_id] = at
            elif rng.random() < 0.4:
                slots.veto(due.video_id, at)
                vetoed.add(due.video_id)
        for event in of(events, SlotReleased):
            released.append(event)
            assert at - delivered[event.slot_id, event.video_id] >= 2 * HOUR
            assert event.late_by <= 90 * MINUTE
        at += 15 * MINUTE

    assert len(released) > 5 and vetoed and any(s.status is SlotStatus.MISSED for s in rows(db, Slot))
    ids = [event.video_id for event in released]
    assert len(ids) == len(set(ids)) and not vetoed & set(ids)
    filled = sorted(
        (s for s in rows(db, Slot) if s.status is SlotStatus.FILLED), key=lambda s: s.scheduled_at
    )
    plan = slots.plan()
    assert [s.group_id for s in filled] == [plan.group_at(i) for i in range(len(filled))]
    assert len(rows(db, Publication)) == 2 * len(released)


def _race(url: str, action: str, barrier: Any, results: Any) -> None:
    db = Database(url)
    slots = SlotService(db, make_config())
    barrier.wait()
    try:
        events = slots.tick(FIRST) if action == "release" else slots.veto("A0", FIRST)
        won = bool(of(events, SlotReleased)) if action == "release" else True
    except TooLate:
        won = False
    results.put((action, won))
    db.dispose()


@pytest.mark.parametrize("attempt", range(4))
def test_a_veto_and_a_release_in_two_processes_never_both_win(db: Database, attempt: int) -> None:
    slots = service(db)
    stock(db)
    open_and_preview(slots)
    context = mp.get_context("spawn")
    barrier, results = context.Barrier(4), context.Queue()
    url = db.engine.url.render_as_string()
    actions = ["release", "veto", "release", "veto"]
    workers = [context.Process(target=_race, args=(url, a, barrier, results)) for a in actions]
    for worker in workers:
        worker.start()
    outcome = [results.get(timeout=50) for _ in workers]
    for worker in workers:
        worker.join()
    releases = outcome.count(("release", True))
    if state(db, "A0") is VideoState.VETOED:
        assert releases == 0 and rows(db, Publication) == []
    else:
        assert releases == 1 and ("veto", True) not in outcome and len(rows(db, Publication)) == 2
    assert len(rows(db, Review)) == 1
