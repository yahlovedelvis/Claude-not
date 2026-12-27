from __future__ import annotations

import copy
import datetime as dt
from pathlib import Path
from typing import Any

import yaml

from whatif.config import AppConfig, parse_config
from whatif.db.engine import Database
from whatif.db.models import Concept, Script, Video
from whatif.domain import ConceptState, Group, VideoState

ROOT = Path(__file__).parent.parent
RAW: dict[str, Any] = yaml.safe_load((ROOT / "config.yaml").read_text())
HOUR = dt.timedelta(hours=1)
MINUTE = dt.timedelta(minutes=1)
DAY = dt.timedelta(days=1)


def make_config(**changes: Any) -> AppConfig:
    """The shipped config with dotted overrides, e.g. make_config(**{"review.mode": "auto"})."""
    raw = copy.deepcopy(RAW)
    for path, value in changes.items():
        *parents, leaf = path.split(".")
        node = raw
        for key in parents:
            node = node[key]
        node[leaf] = value
    return parse_config(raw)


def add_video(
    db: Database,
    group: Group,
    now: dt.datetime,
    state: VideoState = VideoState.READY,
    name: str | None = None,
) -> str:
    with db.write() as session:
        concept = Concept(group_id=group, hypothetical="x", state=ConceptState.ACCEPTED)
        session.add(concept)
        session.flush()
        script = Script(concept_id=concept.id, attempt=1, storyboard={}, model="m", prompt_version="1")
        session.add(script)
        session.flush()
        video = Video(script_id=script.id, group_id=group, state=state, ready_at=now)
        if name:
            video.id = name
        session.add(video)
        session.flush()
        return video.id
