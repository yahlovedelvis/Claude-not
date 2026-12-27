"""Loads and validates config.yaml and .env. Every rule here fails loudly at startup, not at post time."""

from __future__ import annotations

import datetime as dt
from math import gcd
from pathlib import Path
from typing import Annotated, Any, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from whatif.domain import Group, Platform, ReviewMode

MIN_GROUP_SHARE = 0.20
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class ConfigError(Exception):
    """A problem in config.yaml or .env, worded for the person who has to fix it."""


def _clock_time(value: Any) -> Any:
    if isinstance(value, int | float) and not isinstance(value, bool):
        raise ValueError('put quotes around times, like "12:10" (YAML misreads them otherwise)')
    if isinstance(value, str):
        try:
            return dt.datetime.strptime(value, "%H:%M").time()  # noqa: DTZ007 - wall-clock time only
        except ValueError:
            raise ValueError(f'"{value}" is not a 24-hour HH:MM time') from None
    return value


ClockTime = Annotated[dt.time, BeforeValidator(_clock_time)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ScheduleConfig(Strict):
    timezone: str
    slots: tuple[ClockTime, ...] = Field(min_length=1, max_length=4)
    buffer_per_group: int = Field(default=2, ge=1, le=4)
    grace_minutes: int = Field(default=90, ge=5, le=360)

    @model_validator(mode="after")
    def _check(self) -> Self:
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f'unknown timezone "{self.timezone}" (use a name like Europe/London)') from None
        if list(self.slots) != sorted(set(self.slots)):
            raise ValueError("slots must be unique and in time order")
        return self

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def grace(self) -> dt.timedelta:
        return dt.timedelta(minutes=self.grace_minutes)


class ReviewConfig(Strict):
    mode: ReviewMode = ReviewMode.VETO_WINDOW
    veto_hours: float = Field(default=2, gt=0, le=48)
    auto_after_days: int | None = Field(default=14, ge=1)
    preview_lead_minutes: int = Field(default=10, ge=1, le=120)

    @property
    def window(self) -> dt.timedelta:
        return dt.timedelta(hours=self.veto_hours)

    @property
    def lead(self) -> dt.timedelta:
        """How long before its scheduled time a slot opens."""
        head_start = dt.timedelta(minutes=self.preview_lead_minutes)
        return head_start if self.mode is ReviewMode.AUTO else head_start + self.window


class RotationConfig(Strict):
    order: tuple[Group, ...] = tuple(Group)
    weights: dict[Group, int] = Field(default_factory=lambda: dict.fromkeys(Group, 1))
    auto_apply: bool = False

    @model_validator(mode="after")
    def _check(self) -> Self:
        if sorted(self.order) != sorted(Group):
            raise ValueError("order must list A, B and C once each")
        if set(self.weights) != set(Group) or min(self.weights.values()) < 1:
            raise ValueError("weights must give A, B and C a whole number of at least 1")
        total = sum(self.weights.values())
        for group, weight in self.weights.items():
            if weight / total < MIN_GROUP_SHARE:
                raise ValueError(f"group {group} would get {weight / total:.0%} of posts; the minimum is 20%")
        if total // gcd(*self.weights.values()) % 7 == 0:
            raise ValueError(
                "weights must not add up to a multiple of 7: each group would lock to fixed weekdays"
            )
        return self


class GroupConfig(Strict):
    name: str = Field(min_length=1)
    angle: str = Field(min_length=1)


class DurationProfile(Strict):
    min_seconds: int = Field(ge=15)
    max_seconds: int = Field(le=180)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.min_seconds >= self.max_seconds:
            raise ValueError("min_seconds must be below max_seconds")
        return self


class ContentConfig(Strict):
    style: str = "cutout"
    duration_profile: str = "growth"
    duration_profiles: dict[str, DurationProfile]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.duration_profile not in self.duration_profiles:
            raise ValueError(
                f'duration_profile "{self.duration_profile}" is not defined in duration_profiles'
            )
        return self

    @property
    def duration(self) -> DurationProfile:
        return self.duration_profiles[self.duration_profile]


class LlmConfig(Strict):
    model: str = "claude-opus-5-6"
    critic_min_overall: float = Field(default=8, ge=1, le=10)
    critic_min_dimension: float = Field(default=7, ge=1, le=10)
    max_retries: int = Field(default=3, ge=0, le=5)


class VoiceConfig(Strict):
    backend: Literal["elevenlabs", "kokoro"] = "elevenlabs"


class YouTubeConfig(Strict):
    enabled: bool = True
    privacy: Literal["public", "unlisted", "private"] = "public"
    notify_subscribers: bool = False
    contains_synthetic_media: bool = False


class TikTokConfig(Strict):
    enabled: bool = True
    backend: Literal["audited_bridge", "tiktok_drafts", "tiktok_direct"] = "audited_bridge"
    provider: Literal["upload_post", "blotato", "outstand", "socialync"] = "upload_post"
    is_aigc: bool = True
    max_daily_posts: int = Field(default=4, ge=1, le=10)  # TikTok's own cap is about 15 a day
    max_inits_per_minute: int = Field(default=5, ge=1, le=5)  # TikTok allows 6


class PublishersConfig(Strict):
    dry_run: bool = True
    youtube: YouTubeConfig = YouTubeConfig()
    tiktok: TikTokConfig = TikTokConfig()

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not self.enabled:
            raise ValueError("enable at least one of youtube and tiktok")
        return self

    @property
    def enabled(self) -> tuple[Platform, ...]:
        flags = {Platform.YOUTUBE: self.youtube.enabled, Platform.TIKTOK: self.tiktok.enabled}
        return tuple(platform for platform, on in flags.items() if on)


class WeeklyReportConfig(Strict):
    weekday: Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"] = "mon"
    time: ClockTime = dt.time(8, 40)


class AlertsConfig(Strict):
    channel: Literal["telegram", "discord"] = "telegram"
    weekly_report: WeeklyReportConfig = WeeklyReportConfig()


class PathsConfig(Strict):
    data_dir: Path = Path("./data")


class AppConfig(Strict):
    schedule: ScheduleConfig
    review: ReviewConfig = ReviewConfig()
    rotation: RotationConfig = RotationConfig()
    groups: dict[Group, GroupConfig]
    content: ContentConfig
    llm: LlmConfig = LlmConfig()
    voice: VoiceConfig = VoiceConfig()
    publishers: PublishersConfig = PublishersConfig()
    alerts: AlertsConfig = AlertsConfig()
    paths: PathsConfig = PathsConfig()

    @model_validator(mode="after")
    def _check(self) -> Self:
        if set(self.groups) != set(Group):
            raise ValueError("groups must describe A, B and C")
        if self.review.mode is not ReviewMode.AUTO and self.alerts.channel != "telegram":
            raise ValueError(
                f'review.mode "{self.review.mode}" needs alerts.channel "telegram": '
                "a Discord webhook can send you a preview but cannot receive your veto"
            )
        if (
            self.publishers.tiktok.enabled
            and len(self.schedule.slots) > self.publishers.tiktok.max_daily_posts
        ):
            raise ValueError("there are more daily slots than tiktok.max_daily_posts allows")
        self._check_slot_spacing()
        return self

    def _check_slot_spacing(self) -> None:
        # A slot must be settled before the next one opens, otherwise a late miss would leave a
        # hole in the A -> B -> C order. Clock changes can shorten a gap by an hour.
        needed = self.review.lead + self.schedule.grace
        minutes = [t.hour * 60 + t.minute for t in self.schedule.slots]
        following = [*minutes[1:], minutes[0] + 24 * 60]
        gap = dt.timedelta(minutes=min(b - a for a, b in zip(minutes, following, strict=True)))
        if gap - dt.timedelta(hours=1) < needed:
            hours = (needed + dt.timedelta(hours=1)) / dt.timedelta(hours=1)
            raise ValueError(
                f"slots must be at least {hours:.1f} hours apart to fit the review window, "
                "the late-posting allowance and clock changes"
            )


class Secrets(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    anthropic_api_key: SecretStr | None = None
    elevenlabs_api_key: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None
    discord_webhook_url: SecretStr | None = None
    heartbeat_url: SecretStr | None = None
    youtube_client_secret_file: Path = Path("secrets/client_secret.json")
    youtube_token_file: Path = Path("secrets/youtube_token.json")
    tiktok_bridge_api_key: SecretStr | None = None
    tiktok_bridge_account_id: str | None = None
    tiktok_client_key: str | None = None
    tiktok_client_secret: SecretStr | None = None
    database_url: str | None = None

    def missing_for(self, config: AppConfig) -> list[str]:
        """Names of the settings this config needs that are not filled in."""
        needed = ["anthropic_api_key", "heartbeat_url"]
        if config.voice.backend == "elevenlabs":
            needed.append("elevenlabs_api_key")
        if config.alerts.channel == "telegram":
            needed += ["telegram_bot_token", "telegram_chat_id"]
        else:
            needed.append("discord_webhook_url")
        tiktok = config.publishers.tiktok
        if tiktok.enabled:
            bridge = ["tiktok_bridge_api_key", "tiktok_bridge_account_id"]
            own_app = ["tiktok_client_key", "tiktok_client_secret"]
            needed += bridge if tiktok.backend == "audited_bridge" else own_app
        missing = [name.upper() for name in needed if getattr(self, name) is None]
        if config.publishers.youtube.enabled:
            for name in ("youtube_client_secret_file", "youtube_token_file"):
                path: Path = getattr(self, name)
                if not path.is_file():
                    missing.append(f"{name.upper()} (no file at {path})")
        return missing

    def database_url_for(self, config: AppConfig) -> str:
        return self.database_url or f"sqlite:///{config.paths.data_dir / 'whatif.db'}"


def parse_config(raw: Any) -> AppConfig:
    if not isinstance(raw, dict):
        raise ConfigError("the config file is empty or is not a set of named sections")
    try:
        return AppConfig.model_validate(raw)
    except ValidationError as exc:
        lines = []
        for error in exc.errors():
            where = ".".join(str(part) for part in error["loc"]) or "config"
            lines.append(f"  {where}: {error['msg'].removeprefix('Value error, ')}")
        raise ConfigError("invalid config:\n" + "\n".join(lines)) from None


def load_config(path: Path | str = "config.yaml") -> AppConfig:
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"no config file at {path}") from None
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path} is not valid YAML: {exc}") from None
    return parse_config(raw)
