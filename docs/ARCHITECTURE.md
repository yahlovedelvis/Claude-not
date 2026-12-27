# "What would happen if…?" Shorts pipeline: architecture proposal

Status: **approved 2026-12-27** with a 2-hour veto window. Progress is in [section 10](#10-build-order). Facts checked 2026-12-26; how each was checked is in [section 9](#9-what-was-verified-and-how).

## 1. What changes from the brief

| # | Brief | Finding | Design response |
|---|---|---|---|
| 1 | Strict A→B→C gives equal time-slot exposure at 1–3 posts/day | False at 3/day: A is always in slot 1, B in slot 2, C in slot 3. Balanced at 1/day and 2/day (every group/slot/weekday cell equal over 21 days). | Default **2 posts/day**. If set to 3/day, the order shifts by one each day (ABC, BCA, CAB). Config validation rejects unbalanced schedules. |
| 2 | 30–60 s videos, built to monetize | TikTok Creator Rewards only pays for videos of **at least 1 minute**, and only those posted after joining the program. | `duration_profile: growth` (35–50 s) now; `tiktok_rewards` (61–75 s) once the account qualifies. |
| 3 | Monetization with minimal input | From **1 Feb 2027**, new YouTube partners need 1,000 subscribers plus 20M qualified Shorts views in 90 days (or 8,000 watch hours in 365 days). At 2 posts/day, 20M is about 111,000 qualified views per video. The early tier (500 subscribers, 3M Shorts views in 90 days, about 16,700 per video) unlocks fan funding and Shopping. | Treat the early tier as the first goal. Keep scenes resolution-independent so 16:9 long-form stays possible. |
| 4 | Fully automated, repeatable format | YouTube's "inauthentic content" rule makes template-driven, mass-produced channels ineligible, judged **channel-wide**. This is the biggest risk to the project. | New props drawn per video, a structure-similarity check, a consistent point of view, 2/day rather than more, and a 2-hour veto window for the first two weeks. |
| 5 | Track views | YouTube `viewCount` now counts a view the moment playback begins, autoplay included. | Score on `engagedViews` and average percentage viewed (Analytics API). `viewCount` is used only for the 24 h checkpoint, because Analytics data lags 48–72 h. |
| 6 | Weekly report names the winner | With about 5 videos per group per week, noise dominates. If all three groups were identical, the leader would still show at least 1.5x the runner-up's median views 54% of the time (simulation, log-sd 1.2 assumed). | Report "not enough data" until 14 mature videos per group. Recommend a shift only at P(best) ≥ 0.90. |
| 7 | Silent unless something breaks | If the server itself dies, it cannot send an alert, so silence is ambiguous. | External dead-man's-switch ping (e.g. healthchecks.io) that alerts when the pings stop. |
| 8 | Central 4:5 is a safe zone | It clears most top and bottom UI, but not TikTok's right-hand button rail. | Tighter caption box inside 4:5, calibrated from screenshots of your phone. |

One item in your favour: since **2 Nov 2026** YouTube no longer locks uploads from unverified API projects to private, so direct upload works without an audit.

## 2. Visual engine

![Three test frames, one per group, in one art style](style-spike.jpg)

*Throwaway test frames, drawn entirely by code. Rough on purpose: the headline covers art and the faces are crude.*

| | **1. "Cutout" paper diorama** (recommended) | 2. Blender (Python) | 3. Locked generative images + parallax |
|---|---|---|---|
| How | Three.js in headless Chromium, stepped frame by frame, piped to FFmpeg | Procedural 3D scenes, Cycles or EEVEE | Image API with fixed style references, 2.5D camera moves |
| Hardware | 4 vCPU, no GPU | GPU needed in practice | None (API) |
| Render time, 45 s video | **about 9.5 min** (measured: 0.42 s/frame) | **about 12 h on CPU** (measured: 32 s/frame, Cycles 32 samples, comparable but not identical scene). GPU not measured. | Minutes |
| Visual cost per video | $0 beyond Claude tokens | GPU rental | about $0.40–1.80 for 10–14 images at listed prices, before rejects |
| Style consistency | Exact: palette, light and paper grain are code | Exact | Drifts between images and as providers update models |
| Range | Anything that reads as a silhouette | Widest, but model-written 3D geometry fails more often | Widest |
| Main weakness | Flat look; expressive faces need careful kit work | Cost and speed | Looks like other AI channels |

**Why option 1 wins:** in a cut-paper style, any object is a stack of flat outlines at different depths. Claude can therefore invent a new prop as **pure JSON** (paths, layer depth, palette token) that is validated and never executed as code. That gives new artwork in each video without a template look.

**Style lock** (`styles/cutout.yaml`): 12 named palette colours, one key light with soft shadows, procedural paper grain, light cut edges, a fixed typeface, paper-strip captions with the active word in coral.

**Layout rules learned from the test frames:** the headline covered speech bubbles and the captions covered an animal's legs. The scene compiler must reserve the headline and caption areas and check projected object bounds against them.

**Audio:** narration from one fixed voice (ElevenLabs by default, about $0.07 per video at list price; Kokoro-82M is a free local alternative). Ambience and SFX are synthesized in code, so no third-party audio can trigger a copyright claim. The voice never switches automatically, because that would contaminate the experiment. Loudness target: -14 LUFS.

### Estimated running cost at 2 posts/day (60 videos/month)

| Item | Per video | Per month |
|---|---|---|
| Claude (`claude-opus-5-6`): ideas, script, critic, scenes, visual QA | about $1.00 (token estimate, not measured) | about $60 |
| Narration | $0–0.07 | $0–6 |
| TikTok bridge (Upload-Post Basic) | n/a | $24, or $16 billed yearly |
| 4 vCPU / 8 GB server | n/a | about $10–25 (estimate) |
| **Total** | | **about $85–115** |

Claude Opus 5.6 requires 30-day data retention on the API account. The model is a config value.

## 3. Experiment design

**Test the topic angle, not the art style.** Three art styles would break the single-brand rule and split the audience.

| Group | Angle | Hypothesis | Example concepts |
|---|---|---|---|
| **A: Physics Break** | One law or constant changes; seconds to hours | Spectacle wins the first two seconds | Earth stopped spinning; gravity doubled for one second; sound travelled at walking pace |
| **B: Everyday Chaos** | One rule of human life changes; one ordinary day | Relatability drives comments and shares | Nobody could lie for a day; money expired every midnight; everyone woke up in a stranger's house |
| **C: Civilization Scale** | One global system changes; years to centuries | A timeline drives completion | Humans vanished tonight; the internet went dark for a year; the oceans turned fresh |

**Held constant:** art style, voice, palette, caption style, duration band, scene count (6–8), headline format, posting slots, disclosure settings, hashtag count.

**Schedule:** 2/day in strict A→B→C order. A full balanced block is 21 days: 42 videos, 14 per group. A missed slot does not advance the rotation, and another group is never substituted.

**Score**, computed per platform on 7-day data, as z-scores on log scale against the trailing 60 days:

| Component | Weight | YouTube source | TikTok source (Upload-Post) |
|---|---|---|---|
| Reach | 0.40 | `engagedViews` | views |
| Retention | 0.35 | `averageViewPercentage` | watch-time figures |
| Engagement per view | 0.15 | likes, comments, shares | likes, comments, shares |
| 24 h velocity | 0.10 | `viewCount` at 24 h | views at 24 h |

**What the data can show** (80% power, log-sd 1.2 assumed; replaced by your real variance once available):

| Videos per group | Days at 2/day | Smallest detectable difference in views |
|---|---|---|
| 5 | about 8 | 8.4x |
| 14 | 21 | 3.6x |
| 28 | 42 | 2.5x |
| 42 | 63 | 2.1x |

Retention varies less than views, so it should separate the groups sooner.

**Explore/exploit:** once there are at least 14 mature videos per group and P(best) ≥ 0.90, the report recommends 50/25/25, with a 20% floor per group. Weighted schedules stay deterministic. `rotation.auto_apply` is `false` by default.

## 4. System architecture

```mermaid
flowchart LR
  subgraph gen[worker-generate]
    I[Ideate] --> D{Duplicate?} --> S[Script + storyboard JSON] --> K{Critic >= 8?}
    K -- no, up to 3 retries --> S
    K -- yes --> V[Voice + word timings] --> R[Render] --> Q{Media + visual QA}
  end
  Q -- pass --> B[(Ready buffer: 2 per group)]
  subgraph pub[worker-publish]
    P[Slot scheduler + rotation] --> Y[YouTube adapter]
    P --> T[TikTok adapter]
  end
  B --> P
  subgraph ops[worker-ops]
    M[Metrics 24h/72h/7d] --> W[Weekly report]
    H[Daily health check]
  end
  gen & pub & ops <--> DB[(SQLite, WAL)]
  ops --> N[Telegram / Discord]
  gen & pub & ops --> X[External heartbeat]
```

**Stack:** Python 3.13, APScheduler, SQLAlchemy + Alembic on SQLite (WAL), Pydantic, the `anthropic` SDK with structured outputs, Playwright + Chromium + Three.js, FFmpeg, a local embedding model (`fastembed`), Docker Compose.

**Why not Celery or Postgres:** one host and a few jobs per day. All job state lives in the database, not the scheduler, so a restart resumes work. The schema avoids SQLite-only features so Postgres stays possible, but that is untested.

### Repository layout

```
config.yaml   .env.example   docker-compose.yml   Dockerfile
src/whatif/
  config.py  domain.py  cli.py
  db/          engine.py  models.py  states.py  migrations/
  llm/         client.py  ideate.py  script.py  critic.py  factcheck.py  visual_qa.py  prompts/  schemas.py
  dedupe/      embed.py  similarity.py
  audio/       base.py  elevenlabs.py  kokoro.py  sfx.py  mix.py
  render/      compiler.py  layout.py  browser.py  encode.py  media_qa.py
  publishers/  base.py  youtube.py  registry.py
               tiktok/  bridge.py  upload_post.py  blotato.py  outstand.py  socialync.py  drafts.py  direct.py  guardrails.py
  experiment/  rotation.py  slots.py  scoring.py  bandit.py  report.py
  ops/         health.py  quota.py  alerts.py  heartbeat.py  reconcile.py  retention.py
  workers/     generate.py  publish.py  ops.py
web/           stage.html  engine/  kit/       # Three.js paper engine and reusable props
styles/        cutout.yaml
scripts/       auth_youtube.py  auth_tiktok.py
tests/         unit/  contract/  golden_frames/
```

### Publisher interface

```python
class BasePublisher(ABC):
    platform: Platform

    def authenticate(self) -> None: ...
    def health_check(self) -> HealthReport: ...  # status plus exact remediation text
    def publish(
        self, job: PublishJob
    ) -> PublishResult: ...  # PUBLISHED | PENDING | UNKNOWN | FAILED(retryable)
    def reconcile(self, job: PublishJob) -> PublishResult: ...  # added: settles UNKNOWN without re-posting
    def fetch_metrics(self, posts: list[PostRef]) -> list[MetricSnapshot]: ...
```

`reconcile()` is an addition to the brief. Without it, a timeout after the platform accepted a video leads to either a double post or a lost one.

### Quality gates

1. **Duplicate check:** embedding similarity against every past concept. Close matches go to Claude for a same-idea judgement.
2. **Critic:** a separate call that sees only the script and an anchored rubric, not the writer's reasoning. Passes at an overall score ≥ 8 with no dimension below 7. After 3 failed retries the concept is retired.
3. **Fact check:** physical and historical claims are listed and verified with web search. A wrong number in a science video damages trust and draws corrections.
4. **Structure check:** compares hook pattern, scene order and phrasing with the last 30 videos to avoid a template look.
5. **Media QA:** resolution, fps, codec, loudness, duration, black or frozen frames, caption timing, object bounds against reserved areas, loop match between last and first frame.
6. **Visual QA:** Claude reviews 8 rendered frames for legibility and whether the scene matches the narration.

### TikTok adapter comparison

| | **Upload-Post** (recommended) | Blotato | Outstand | Socialync |
|---|---|---|---|---|
| Price with TikTok | $24/mo ($16 yearly) | $29/mo | about $19/mo (third-party source) | Free tier of 3–5 posts/mo; from $20/mo |
| Public direct post | Documented | Documented | Documented | TikTok video is scheduled, not immediate |
| AI label field | `is_aigc`, documented | `isAiGenerated`, documented | **Not found in docs** | Not found |
| Per-post TikTok analytics | Documented: views, watch time, retention curve, traffic sources | Advertised; endpoint docs not found | Available for direct posts | Not found |
| Draft mode | Yes | Yes | Yes | Not found |

Upload-Post is the only one whose public docs cover both the disclosure label and the retention data the experiment needs. Audit status is each vendor's own claim, so the first live post is a manual test.

**`tiktok_drafts` caveats:** TikTok still has to approve your app for the `video.upload` scope, at most 5 unposted drafts are allowed per 24 hours, and hand-posting breaks the experiment's timing. Treat it as an emergency mode.

**Disclosure defaults:** TikTok `is_aigc: true`, as you asked. YouTube `containsSyntheticMedia: false`, because that flag covers *realistic* altered content and cut paper is not realistic. Both are config toggles.

## 5. Database schema

Defined in [`src/whatif/db/models.py`](../src/whatif/db/models.py); allowed state changes are in [`states.py`](../src/whatif/db/states.py).

| Table | Holds | Rule enforced by the database |
|---|---|---|
| `concepts`, `scripts` | Ideas, embeddings, storyboards, critic scores, token cost | One row per concept and attempt |
| `videos` | Render details, QA result, buffer state | One video per script |
| `rotation_epochs` | Each stretch of unchanged posting rules | |
| `slots` | The rotation ledger | One open slot at a time; no rotation position is used twice |
| `reviews` | Each preview, when it reached you, and your decision | One per slot and video |
| `publications` | Upload session, platform post ID, retries | **One per video and platform**, so double-posting is impossible |
| `metric_snapshots` | 24 h, 72 h and 7 d numbers | One per checkpoint |
| `quota_usage`, `weekly_reports`, `alerts`, `job_runs` | Operations | |

### How the 2-hour veto works

1. A slot opens 2 h 10 min before its posting time and takes the longest-waiting video of the group whose turn it is.
2. The preview goes to Telegram with **Veto** and **Approve** buttons. The 2 hours start when delivery is confirmed. If the preview never arrives, the video is not posted.
3. No answer means it posts. **Approve** skips the wait. **Veto** discards the video and lines up another from the same group, which gets its own full 2 hours.
4. A slot can post up to 90 minutes late. Past that it is missed, and the same group takes the next slot.
5. Fourteen days after the first live post, review switches off by itself (`review.auto_after_days`).

Telegram replaces Discord as the default because a Discord webhook can only send. It cannot receive a veto.

## 6. Configuration

[`config.yaml`](../config.yaml) controls everything and secrets stay in `.env`. `whatif check` validates both. It rejects, among others: slots too close together for the review window, a group below a 20% share, weights that would lock a group to certain weekdays, and unquoted times (YAML reads `12:10` as the number 730).

## 7. Docker

One image, three services (`worker-generate`, `worker-publish`, `worker-ops`), each with `restart: unless-stopped` and a container health check. A named volume holds the database, media and tokens. The render worker is capped at 3 of 4 CPUs so publishing is never starved. The container runs as a non-root user, and the render page has no network access. The database is backed up nightly. Media is deleted 14 days after both platforms confirm publication.

## 8. Failure recovery

| Failure | Behaviour |
|---|---|
| Claude, voice or render error | Exponential backoff. The buffer covers about 3 days of posts. Alert when a group has nothing ready. |
| YouTube upload interrupted | Resume from the byte offset in the `308` response, using the saved session URI. |
| Crash after upload, before the ID is saved | Query the saved session URI, which returns the finished video; otherwise match against the channel's uploads. Never re-upload blindly. |
| TikTok fails, YouTube succeeds | Independent `publications` rows. Only TikTok retries. After the retry window, alert and mark it missed. |
| Bridge times out after accepting | State becomes `unknown`; `reconcile()` polls the provider before any retry. |
| YouTube token revoked | Daily `channels.list?mine=true` check catches it. Alert includes the exact command to re-authorize. YouTube posts pause; TikTok continues. |
| Quota nearly spent | Counters keyed to the Pacific Time date. Metrics reads stop first; uploads are protected. |
| Host down | External heartbeat alerts you. On restart, slots missed by more than 90 minutes are marked `missed`, not posted in a burst. |
| Disk filling | Media retention runs early; generation pauses below 5 GB; alert. |

**YouTube setup order matters:** set the OAuth consent screen to **In production** *before* creating the token. Tokens issued in Testing expire after 7 days, even if you switch later.

## 9. What was verified, and how

| Claim | Basis |
|---|---|
| No private lock for unverified projects; 100 uploads/day bucket; `viewCount` definition; `containsSyntheticMedia`; Shorts thumbnails only after processing | Read directly from Google's API discovery document, revision 20261222 |
| 2 Nov 2026 date; 7-day Testing tokens; Analytics lag; `engagedViews`; YPP changes; inauthentic-content wording | Search excerpts of official Google and YouTube pages. The pages themselves were blocked by this session's network policy. |
| TikTok 1-minute rule; 5-draft cap; 6 requests/min; unaudited apps limited to private | Search excerpts of official TikTok pages |
| Bridge features and prices | Vendors' own pages, except where marked. Confirm at sign-up. |
| Creator Rewards entry bar (10,000 followers, 100,000 views in 30 days) | Third-party sources only |
| Render times | Measured on a 4-vCPU container without a GPU |

Sources: [YouTube API discovery document](https://www.googleapis.com/discovery/v1/apis/youtube/v3/rest) · [API revision history](https://developers.google.com/youtube/data/revision_history) · [YPP changes](https://support.google.com/youtube/answer/12843009?hl=en) · [YouTube monetization policies](https://support.google.com/youtube/answer/1311392?hl=en) · [Analytics metrics](https://developers.google.com/youtube/analytics/metrics) · [Analytics data model](https://developers.google.com/youtube/analytics/data_model) · [Google OAuth 2.0](https://developers.google.com/identity/protocols/oauth2) · [Creator Rewards](https://support.tiktok.com/en/business-and-creator/creator-rewards-program/creator-rewards-program) · [TikTok drafts](https://developers.tiktok.com/docs/en/content-posting-api-get-started-upload-content) · [TikTok sharing guidelines](https://developers.tiktok.com/docs/en/content-sharing-guidelines) · [Upload-Post analytics](https://docs.upload-post.com/api/get-analytics/) · [Upload-Post pricing](https://www.upload-post.com/pricing/) · [Blotato publishing](https://help.blotato.com/api/publish-post) · [Outstand TikTok](https://www.outstand.so/docs/configurations/tiktok) · [Socialync](https://www.socialync.io/help) · [ElevenLabs API pricing](https://elevenlabs.io/pricing/api)

## 10. Build order

1. Config, database, state machine, rotation, veto window: **done**
2. Paper engine, prop kit, layout rules, encoder
3. Claude ideation, script, critic, fact check
4. Voice, captions, SFX, mix
5. YouTube and TikTok adapters, reconciliation
6. Workers, health checks, alerts, heartbeat
7. Metrics, scoring, weekly report
8. Docker, setup guide, end-to-end dry run

Each module ships with tests. Publishing runs in dry-run mode until you approve the first live post.
