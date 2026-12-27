"""Which state may follow which, and a safe way to move between them."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Any

from sqlalchemy import CursorResult, inspect, update
from sqlalchemy.orm import Session

from whatif.db.models import Concept, Publication, Slot, Video
from whatif.domain import ConceptState, PublicationState, SlotStatus, VideoState

C, V, S, P = ConceptState, VideoState, SlotStatus, PublicationState

TRANSITIONS: Mapping[type, tuple[str, Mapping[StrEnum, set[StrEnum]]]] = {
    Concept: (
        "state",
        {
            C.PROPOSED: {C.ACCEPTED, C.REJECTED},
            C.ACCEPTED: {C.RETIRED},
            C.REJECTED: set(),
            C.RETIRED: set(),
        },
    ),
    Video: (
        "state",
        {
            V.QUEUED: {V.VOICED, V.FAILED},
            V.VOICED: {V.RENDERED, V.FAILED},
            V.RENDERED: {V.READY, V.VOICED, V.FAILED},  # back to VOICED = render again after QA
            V.READY: {V.RESERVED, V.VETOED, V.FAILED},
            V.RESERVED: {V.RELEASED, V.READY, V.VETOED},  # back to READY = its slot was missed
            V.RELEASED: {V.DONE},
            V.DONE: set(),
            V.VETOED: set(),
            V.FAILED: set(),
        },
    ),
    Slot: ("status", {S.OPEN: {S.FILLED, S.MISSED}, S.FILLED: set(), S.MISSED: set()}),
    Publication: (
        "state",
        {
            P.QUEUED: {P.UPLOADING, P.FAILED},
            # Back to QUEUED only on proof the platform did not accept it. Any doubt is UNKNOWN.
            P.UPLOADING: {P.PENDING, P.PUBLISHED, P.UNKNOWN, P.QUEUED, P.FAILED},
            P.PENDING: {P.PUBLISHED, P.UNKNOWN, P.FAILED},
            P.UNKNOWN: {P.PENDING, P.PUBLISHED, P.QUEUED, P.FAILED},
            P.PUBLISHED: set(),
            P.FAILED: set(),
        },
    ),
}


class IllegalTransition(Exception):
    """The code asked for a move the state machine does not allow."""


class StaleState(Exception):
    """Another worker moved this row first."""


def transition(session: Session, row: Any, to: StrEnum, **fields: Any) -> None:
    """Move `row` to state `to`, setting `fields` in the same statement.

    The UPDATE only matches if the row is still in the state we last read, so two workers can
    never both win the same move.
    """
    model = type(row)
    column, allowed = TRANSITIONS[model]
    current = getattr(row, column)
    if to not in allowed[current]:
        raise IllegalTransition(f"{model.__name__} {row.id}: {current} -> {to}")
    session.flush()
    primary_key = inspect(model).primary_key[0]
    result = session.execute(
        update(model)
        .where(primary_key == row.id, getattr(model, column) == current)
        .values({column: to, **fields})
        .execution_options(synchronize_session=False)
    )
    assert isinstance(result, CursorResult)
    if result.rowcount != 1:
        raise StaleState(f"{model.__name__} {row.id} is no longer {current}")
    session.refresh(row)
