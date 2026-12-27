"""Vocabulary shared by the config, database and workers."""

from enum import StrEnum


class Group(StrEnum):
    A = "A"
    B = "B"
    C = "C"


class Platform(StrEnum):
    YOUTUBE = "youtube"
    TIKTOK = "tiktok"


class ReviewMode(StrEnum):
    AUTO = "auto"
    VETO_WINDOW = "veto_window"
    MANUAL = "manual"


class ConceptState(StrEnum):
    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    REJECTED = "rejected"  # duplicate or off-brief
    RETIRED = "retired"  # its script failed the critic on every attempt


class VideoState(StrEnum):
    QUEUED = "queued"  # script approved, nothing produced yet
    VOICED = "voiced"
    RENDERED = "rendered"
    READY = "ready"  # passed QA, sitting in the buffer
    RESERVED = "reserved"  # assigned to a slot, possibly under review
    RELEASED = "released"  # handed to the publishers; can no longer be vetoed
    DONE = "done"  # every platform has settled
    VETOED = "vetoed"
    FAILED = "failed"


class SlotStatus(StrEnum):
    OPEN = "open"
    FILLED = "filled"
    MISSED = "missed"


class ReviewDecision(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    VETOED = "vetoed"
    ELAPSED = "elapsed"  # the veto window passed with no objection
    WITHDRAWN = "withdrawn"  # the slot was missed, so the question went away


class PublicationState(StrEnum):
    QUEUED = "queued"
    UPLOADING = "uploading"
    PENDING = "pending"  # accepted by the platform, still processing
    UNKNOWN = "unknown"  # may or may not have been accepted: reconcile, never re-post
    PUBLISHED = "published"
    FAILED = "failed"
