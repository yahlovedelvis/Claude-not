from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, StatementError

from helpers import add_video
from whatif.db import Database, IllegalTransition, StaleState, transition
from whatif.db.models import Base, Concept, Publication, Video
from whatif.db.states import TRANSITIONS
from whatif.domain import Group, Platform, PublicationState, VideoState

NOW = dt.datetime(2027, 1, 4, 12, tzinfo=dt.UTC)


def publication(video_id: str, key: str) -> Publication:
    return Publication(
        video_id=video_id, platform=Platform.YOUTUBE, backend="x", dry_run=True, idempotency_key=key
    )


def test_migrations_match_the_models(db: Database) -> None:
    with db.engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        assert compare_metadata(context, Base.metadata) == []


def test_upgrade_can_run_twice(db: Database) -> None:
    db.upgrade()


def test_sqlite_is_set_up_for_several_processes(db: Database) -> None:
    with db.read() as session:
        assert session.scalar(text("PRAGMA journal_mode")) == "wal"
        assert session.scalar(text("PRAGMA foreign_keys")) == 1


def test_in_memory_databases_are_refused() -> None:
    with pytest.raises(ValueError, match="use a file"):
        Database("sqlite:///:memory:")


def test_the_same_video_cannot_be_published_twice_on_a_platform(db: Database) -> None:
    video_id = add_video(db, Group.A, NOW)
    with db.write() as session:
        session.add(publication(video_id, "one"))
    with pytest.raises(IntegrityError), db.write() as session:
        session.add(publication(video_id, "two"))


def test_times_keep_their_timezone_and_naive_times_are_refused(db: Database) -> None:
    eastern = dt.timezone(dt.timedelta(hours=-5))
    video_id = add_video(db, Group.A, NOW.astimezone(eastern))
    with db.read() as session:
        ready_at = session.get_one(Video, video_id).ready_at
    assert ready_at == NOW and ready_at is not None and ready_at.utcoffset() == dt.timedelta(0)
    with pytest.raises(StatementError, match="naive datetime"):
        add_video(db, Group.A, NOW.replace(tzinfo=None))


def test_a_failed_transaction_leaves_nothing_behind(db: Database) -> None:
    with pytest.raises(RuntimeError), db.write() as session:
        session.add(Concept(group_id=Group.A, hypothetical="x"))
        session.flush()
        raise RuntimeError
    with db.read() as session:
        assert session.query(Concept).count() == 0


def test_illegal_moves_are_refused(db: Database) -> None:
    video_id = add_video(db, Group.A, NOW)
    with pytest.raises(IllegalTransition), db.write() as session:
        transition(session, session.get_one(Video, video_id), VideoState.RELEASED)


def test_a_worker_acting_on_old_information_loses(db: Database) -> None:
    video_id = add_video(db, Group.A, NOW)
    with db.read() as reader:
        stale = reader.get_one(Video, video_id)
        reader.expunge(stale)
    with db.write() as session:
        transition(session, session.get_one(Video, video_id), VideoState.RESERVED)
    with pytest.raises(StaleState), db.write() as session:
        transition(session, stale, VideoState.RESERVED)


def test_every_state_has_rules_and_uncertain_uploads_cannot_be_resent_directly() -> None:
    for model, (column, moves) in TRANSITIONS.items():
        enum = Base.metadata.tables[model.__tablename__].c[column].type.enum_class  # type: ignore[attr-defined]
        assert set(moves) == set(enum)
    publication_moves = TRANSITIONS[Publication][1]
    assert PublicationState.UPLOADING not in publication_moves[PublicationState.UNKNOWN]


def test_data_folder_is_created(tmp_path: Path) -> None:
    database = Database(f"sqlite:///{tmp_path / 'new' / 'folder' / 'x.db'}")
    database.upgrade()
    database.dispose()
