"""Command line: `whatif check`, `whatif db-upgrade`, `whatif plan`."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from whatif.config import WEEKDAYS, AppConfig, ConfigError, Secrets, load_config
from whatif.db.engine import Database
from whatif.domain import Group, ReviewMode
from whatif.experiment.rotation import RotationPlan


def check(config: AppConfig, secrets: Secrets) -> int:
    schedule, review, publishers = config.schedule, config.review, config.publishers
    print("Config is valid.")
    print(f"  Slots       {', '.join(t.strftime('%H:%M') for t in schedule.slots)} ({schedule.timezone})")
    if review.mode is ReviewMode.VETO_WINDOW:
        after = f", automatic {review.auto_after_days} days after the first live post"
        print(
            f"  Review      {review.veto_hours:g}-hour veto window{after if review.auto_after_days else ''}"
        )
    else:
        print(f"  Review      {review.mode}")
    dry_run = " (dry run: nothing is posted)" if publishers.dry_run else ""
    print(f"  Publishing  {', '.join(publishers.enabled)}{dry_run}")
    missing = secrets.missing_for(config)
    if missing:
        print("\nStill needed in .env before going live:")
        for name in missing:
            print(f"  {name}")
        return 0 if publishers.dry_run else 1
    print("  Secrets     all present")
    return 0


def plan(config: AppConfig, days: int) -> int:
    slots = config.schedule.slots
    rotation = RotationPlan.build(config.rotation.order, config.rotation.weights, len(slots))
    print("day  " + "  ".join(t.strftime("%H:%M") for t in slots))
    for day in range(days):
        groups = [rotation.group_at(day * len(slots) + i) for i in range(len(slots))]
        print(f"{day + 1:>3}  " + "  ".join(f"{group:^5}" for group in groups))
    print(f"\nPosts per group and slot over the full {rotation.balance_days}-day balanced block:")
    exposure = rotation.exposure(rotation.balance_days)
    for group in Group:
        counts = [sum(exposure[group, i, w] for w in range(len(WEEKDAYS))) for i in range(len(slots))]
        print(f"  {group}: " + "  ".join(f"{n:>5}" for n in counts))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="whatif", description=__doc__)
    parser.add_argument("--config", default="config.yaml")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="validate config.yaml and list missing secrets")
    commands.add_parser("db-upgrade", help="create or update the database")
    plan_parser = commands.add_parser("plan", help="show the upcoming A/B/C order")
    plan_parser.add_argument("--days", type=int, default=9)
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.command == "check":
        return check(config, Secrets())
    if args.command == "plan":
        return plan(config, args.days)
    db = Database(Secrets().database_url_for(config))
    try:
        db.upgrade()
    finally:
        db.dispose()
    print("Database is up to date.")
    return 0
