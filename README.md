# What would happen if…?

An autonomous pipeline that writes, renders, tests and posts "What would happen if…?" videos to YouTube Shorts and TikTok.

**Status:** module 1 of 8 is built (config, database, rotation, veto window). It cannot make or post videos yet. The design and build order are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Setup

Needs Python 3.12 or newer.

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env      # fill in as later modules need it
whatif check              # validates config.yaml and lists missing secrets
whatif db-upgrade         # creates data/whatif.db
whatif plan --days 21     # shows the A/B/C order
```

Set `schedule.timezone` in `config.yaml` first. Nothing is posted while `publishers.dry_run` is `true`.

## Tests

```sh
pytest -n auto && ruff check . && mypy
```
