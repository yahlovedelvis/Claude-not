from __future__ import annotations

from typing import Any

import pytest

from helpers import ROOT, make_config
from whatif.config import ConfigError, Secrets, load_config
from whatif.domain import Group, Platform, ReviewMode


def test_shipped_config_matches_what_was_approved() -> None:
    config = load_config(ROOT / "config.yaml")
    assert config.review.mode is ReviewMode.VETO_WINDOW
    assert config.review.veto_hours == 2
    assert config.review.auto_after_days == 14
    assert len(config.schedule.slots) == 2
    assert set(config.rotation.weights.values()) == {1}
    assert config.content.style == "cutout"
    assert config.publishers.tiktok.provider == "upload_post"
    assert config.publishers.tiktok.is_aigc
    assert config.publishers.enabled == (Platform.YOUTUBE, Platform.TIKTOK)
    assert config.publishers.dry_run, "the repo must never ship with live posting on"
    assert config.content.duration.max_seconds == 50


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"schedule.slots": [730, 1150]}, "put quotes around times"),
        ({"schedule.slots": ["19:10", "12:10"]}, "in time order"),
        ({"schedule.slots": ["12:10", "12:10"]}, "unique"),
        ({"schedule.slots": ["25:00"]}, "not a 24-hour"),
        ({"schedule.slots": ["12:00", "15:00"]}, "hours apart"),
        ({"schedule.slots": ["00:30", "23:00"]}, "hours apart"),  # too close across midnight
        ({"schedule.timezone": "New York"}, "unknown timezone"),
        ({"schedule.typo": 1}, "Extra inputs"),
        ({"rotation.order": ["A", "B", "B"]}, "once each"),
        ({"rotation.weights": {"A": 4, "B": 1, "C": 1}}, "minimum is 20%"),
        ({"rotation.weights": {"A": 3, "B": 2, "C": 2}}, "multiple of 7"),
        ({"rotation.weights": {"A": 1, "B": 1}}, "whole number"),
        ({"content.duration_profile": "nope"}, "not defined"),
        ({"alerts.channel": "discord"}, "cannot receive your veto"),
        ({"publishers.tiktok.max_daily_posts": 1}, "more daily slots"),
        ({"publishers.youtube.enabled": False, "publishers.tiktok.enabled": False}, "at least one"),
    ],
)
def test_mistakes_are_explained(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        make_config(**changes)


def test_discord_is_fine_without_a_review_window() -> None:
    assert make_config(**{"alerts.channel": "discord", "review.mode": "auto"})


def test_missing_secrets_follow_the_chosen_backends(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in Secrets.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    secrets = Secrets(_env_file=None)  # type: ignore[call-arg]
    missing = secrets.missing_for(make_config())
    assert {"ANTHROPIC_API_KEY", "ELEVENLABS_API_KEY", "TIKTOK_BRIDGE_API_KEY"} <= set(missing)
    assert "TIKTOK_CLIENT_KEY" not in missing

    changes = {"voice.backend": "kokoro", "publishers.tiktok.backend": "tiktok_drafts"}
    missing = secrets.missing_for(make_config(**changes))
    assert "ELEVENLABS_API_KEY" not in missing
    assert "TIKTOK_BRIDGE_API_KEY" not in missing
    assert "TIKTOK_CLIENT_KEY" in missing


def test_secrets_do_not_leak_when_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-very-secret")
    assert "sk-very-secret" not in repr(Secrets())


def test_every_env_example_name_is_real() -> None:
    lines = (ROOT / ".env.example").read_text().splitlines()
    names = {line.split("=")[0].lower() for line in lines if line and not line.startswith("#")}
    assert names == set(Secrets.model_fields)


def test_groups_are_described() -> None:
    assert set(make_config().groups) == set(Group)
