"""Tables. Times are always timezone-aware UTC in Python."""

from __future__ import annotations

import datetime as dt
import uuid
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Dialect,
    Enum,
    ForeignKey,
    Index,
    LargeBinary,
    MetaData,
    Text,
    TypeDecorator,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from whatif.domain import (
    ConceptState,
    Group,
    Platform,
    PublicationState,
    ReviewDecision,
    SlotStatus,
    VideoState,
)


class UtcDateTime(TypeDecorator[dt.datetime]):
    """Rejects naive times on the way in and restores UTC on the way out (SQLite drops it)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: dt.datetime | None, dialect: Dialect) -> dt.datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime: attach a timezone before saving")
        return value.astimezone(dt.UTC)

    def process_result_value(self, value: dt.datetime | None, dialect: Dialect) -> dt.datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=dt.UTC) if value.tzinfo is None else value.astimezone(dt.UTC)


def enum_column(cls: type[StrEnum], name: str) -> Enum:
    """Stored as readable text with a CHECK constraint, so a typo cannot reach the database."""
    return Enum(
        cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=16,
        values_callable=lambda members: [member.value for member in members],
    )


def new_id() -> str:
    return uuid.uuid4().hex


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {dt.datetime: UtcDateTime, str: Text, dict[str, Any]: JSON}  # noqa: RUF012


class Concept(Base):
    __tablename__ = "concepts"

    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    group_id: Mapped[Group] = mapped_column(enum_column(Group, "group"))
    hypothetical: Mapped[str]
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary)
    embedding_model: Mapped[str | None]
    state: Mapped[ConceptState] = mapped_column(
        enum_column(ConceptState, "state"), default=ConceptState.PROPOSED
    )
    reject_reason: Mapped[str | None]
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)


class Script(Base):
    __tablename__ = "scripts"
    __table_args__ = (UniqueConstraint("concept_id", "attempt"),)

    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    concept_id: Mapped[str] = mapped_column(ForeignKey("concepts.id"))
    attempt: Mapped[int]
    storyboard: Mapped[dict[str, Any]]
    critic: Mapped[dict[str, Any] | None]
    overall_score: Mapped[float | None]
    passed: Mapped[bool] = mapped_column(default=False)
    model: Mapped[str]
    prompt_version: Mapped[str]
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[float] = mapped_column(default=0.0)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)

    concept: Mapped[Concept] = relationship()


class Video(Base):
    __tablename__ = "videos"
    __table_args__ = (Index("ix_videos_buffer", "state", "group_id", "ready_at"),)

    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    script_id: Mapped[str] = mapped_column(ForeignKey("scripts.id"), unique=True)
    group_id: Mapped[Group] = mapped_column(enum_column(Group, "group"))
    state: Mapped[VideoState] = mapped_column(enum_column(VideoState, "state"), default=VideoState.QUEUED)
    file_path: Mapped[str | None]
    sha256: Mapped[str | None]
    duration_s: Mapped[float | None]
    style_version: Mapped[str | None]
    engine_version: Mapped[str | None]
    seed: Mapped[int | None]
    render_seconds: Mapped[float | None]
    qa: Mapped[dict[str, Any] | None]
    last_error: Mapped[str | None]
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    ready_at: Mapped[dt.datetime | None]

    script: Mapped[Script] = relationship()


class RotationEpoch(Base):
    """A stretch of posting under one fixed set of rules. Changing the rules starts a new one."""

    __tablename__ = "rotation_epochs"

    id: Mapped[int] = mapped_column(primary_key=True)
    rules: Mapped[dict[str, Any]]
    started_at: Mapped[dt.datetime]


class Slot(Base):
    """The rotation ledger: one row per posting time."""

    __tablename__ = "slots"
    __table_args__ = (
        # A missed slot leaves its rotation position to be used by the next slot.
        Index(
            "uq_slots_position_unless_missed",
            "epoch_id",
            "position",
            unique=True,
            sqlite_where=text("status <> 'missed'"),
            postgresql_where=text("status <> 'missed'"),
        ),
        # Only one slot can be in play at a time, whichever process opens it.
        Index(
            "uq_slots_one_open",
            "status",
            unique=True,
            sqlite_where=text("status = 'open'"),
            postgresql_where=text("status = 'open'"),
        ),
        CheckConstraint("status <> 'filled' OR video_id IS NOT NULL", name="filled_has_video"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    scheduled_at: Mapped[dt.datetime] = mapped_column(unique=True)
    epoch_id: Mapped[int] = mapped_column(ForeignKey("rotation_epochs.id"))
    position: Mapped[int]
    group_id: Mapped[Group] = mapped_column(enum_column(Group, "group"))
    status: Mapped[SlotStatus] = mapped_column(enum_column(SlotStatus, "status"), default=SlotStatus.OPEN)
    miss_reason: Mapped[str | None]
    video_id: Mapped[str | None] = mapped_column(ForeignKey("videos.id"), unique=True)
    released_at: Mapped[dt.datetime | None]

    video: Mapped[Video | None] = relationship()
    epoch: Mapped[RotationEpoch] = relationship()


class Review(Base):
    """One preview sent to the owner, and what came of it."""

    __tablename__ = "reviews"
    __table_args__ = (UniqueConstraint("slot_id", "video_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("slots.id"))
    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id"))
    decision: Mapped[ReviewDecision] = mapped_column(
        enum_column(ReviewDecision, "decision"), default=ReviewDecision.PENDING
    )
    preview_sent_at: Mapped[dt.datetime | None]
    deadline: Mapped[dt.datetime | None]
    decided_at: Mapped[dt.datetime | None]
    note: Mapped[str | None]


class Publication(Base):
    __tablename__ = "publications"
    __table_args__ = (
        UniqueConstraint("video_id", "platform"),  # the database itself blocks double-posting
        Index("ix_publications_due", "state", "next_attempt_at"),
        CheckConstraint("state <> 'published' OR published_at IS NOT NULL", name="published_has_time"),
    )

    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    video_id: Mapped[str] = mapped_column(ForeignKey("videos.id"))
    platform: Mapped[Platform] = mapped_column(enum_column(Platform, "platform"))
    backend: Mapped[str]
    dry_run: Mapped[bool]
    idempotency_key: Mapped[str] = mapped_column(unique=True)
    state: Mapped[PublicationState] = mapped_column(
        enum_column(PublicationState, "state"), default=PublicationState.QUEUED
    )
    upload_session_uri: Mapped[str | None]
    platform_post_id: Mapped[str | None]
    post_url: Mapped[str | None]
    published_at: Mapped[dt.datetime | None]
    attempts: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[dt.datetime | None]
    last_error: Mapped[str | None]
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)

    video: Mapped[Video] = relationship()


class MetricSnapshot(Base):
    __tablename__ = "metric_snapshots"
    __table_args__ = (CheckConstraint("checkpoint IN ('24h', '72h', '7d')", name="checkpoint"),)

    publication_id: Mapped[str] = mapped_column(ForeignKey("publications.id"), primary_key=True)
    checkpoint: Mapped[str] = mapped_column(primary_key=True)
    captured_at: Mapped[dt.datetime]
    views: Mapped[int | None]
    engaged_views: Mapped[int | None]
    likes: Mapped[int | None]
    comments: Mapped[int | None]
    shares: Mapped[int | None]
    avg_view_pct: Mapped[float | None]
    raw: Mapped[dict[str, Any] | None]


class QuotaUsage(Base):
    """API units spent per Pacific Time date, which is when YouTube resets."""

    __tablename__ = "quota_usage"

    pt_date: Mapped[dt.date] = mapped_column(primary_key=True)
    bucket: Mapped[str] = mapped_column(primary_key=True)
    units: Mapped[int] = mapped_column(default=0)


class WeeklyReport(Base):
    __tablename__ = "weekly_reports"

    week_start: Mapped[dt.date] = mapped_column(primary_key=True)
    scores: Mapped[dict[str, Any]]
    p_best: Mapped[dict[str, Any] | None]
    recommendation: Mapped[str]
    applied: Mapped[bool] = mapped_column(default=False)


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    dedupe_key: Mapped[str] = mapped_column(index=True)
    severity: Mapped[str]
    message: Mapped[str]
    opened_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    resolved_at: Mapped[dt.datetime | None]


class JobRun(Base):
    __tablename__ = "job_runs"
    __table_args__ = (Index("ix_job_runs_job_started_at", "job", "started_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job: Mapped[str]
    started_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[dt.datetime | None]
    status: Mapped[str]
    error: Mapped[str | None]
