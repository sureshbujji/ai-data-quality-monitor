# ai-data-quality-monitor

A production data-quality observability platform in **stdlib-only
Python** — no third-party dependencies. It gives a data team one
place to profile datasets, run rule checks on every scan, detect
anomalies in metric history, score dataset quality, open incidents
for critical failures, and alert behind persisted cooldowns — with
every action recorded in an append-only audit log.

## What it does

- **Profiling** — per-column row counts, null rates, distinct counts,
  inferred types, numeric min/max/mean/std, top values for
  categoricals, plus the dataset-level duplicate-row rate.
- **Rule engine** — seven rule types: completeness, uniqueness,
  validity (regex / range / enum), freshness, volume (row-count
  band), referential integrity (FK coverage vs a parent dataset),
  and consistency (cross-column invariants such as
  `total == qty * price`). Every rule has a severity
  (info/warning/critical), a threshold, and an owner. Each check
  reports observed vs threshold plus up to three offending rows as
  evidence.
- **Scan runs** — a run evaluates all enabled rules for a dataset
  against a snapshot, persists the run, and records metric history
  (row counts, per-column null rates) for the next run.
- **Anomaly detection** — rolling z-score plus level-shift detection
  over metric history. Fires on a sudden null-rate spike or volume
  drop, quiet on a stable series. Flat/constant series are guarded
  (std is floored) so they never divide by zero or fire on noise.
- **Scoring** — per-dataset quality score 0–100, starting at 100 and
  deducting per failing rule weighted by severity (critical 25,
  warning 10, info 3), with a trend across runs.
- **Incidents** — a failed critical rule opens an incident with
  remediation suggestions per failure type. Lifecycle
  `open → acknowledged → resolved`; resolution requires an explicit
  note — it is a deliberate human action, recorded in the audit log.
  A repeat failure while an incident is open does not open a
  duplicate.
- **Alerting** — alert rules (immediate vs digest) over
  critical-failure counts, score thresholds, and anomalies, with
  persisted cooldowns so the same signal does not re-fire.
- **Sources** — a `SourceProvider` protocol with a deterministic
  `FakeSourceProvider` serving fictional Fernwood Retail datasets
  (orders, customers, payments, inventory), plus CSV and JSON file
  adapters for real data.
- **HTTP API + admin console** — stdlib `http.server` endpoints for
  datasets, profiles, scans, scores, runs, incidents, alerts, and
  audit, plus a light-theme (white background) admin console at `/`.
- **CLI** — `register-source`, `add-rule`, `list-rules`, `scan`,
  `profile`, `score`, `incidents`, `acknowledge`, `resolve`,
  `alerts`, `serve`, `stats`, `demo`, `eval`. `--data-dir` works
  before and after the subcommand.
- **Persistence** — one atomic JSON document (temp file +
  `os.replace`) plus an append-only JSONL audit log. No `data/`
  directory is left in the project; the demo uses a temp dir.

## Architecture

```
ai-data-quality-monitor/
├── pyproject.toml            # packaging (setuptools, no dependencies)
├── LICENSE                   # MIT, copyright 2026 Suresh Itha
├── README.md
├── src/dataquality/
│   ├── __init__.py           # public surface, __version__
│   ├── errors.py             # DataQualityError / ValidationError /
│   │                         #   NotFoundError / ApprovalError
│   ├── config.py             # Config: file, env (AI_DATA_QUALITY_*),
│   │                         #   explicit kwargs win
│   ├── types.py              # Dataset, ColumnProfile, Rule,
│   │                         #   CheckResult, Run, Incident, Alert,
│   │                         #   QualityScore
│   ├── sources.py            # SourceProvider protocol, fake Fernwood
│   │                         #   provider, CSV/JSON file adapters
│   ├── profiler.py           # per-column profiling
│   ├── rules.py              # rule engine (7 rule types)
│   ├── anomaly.py            # z-score + level-shift detection
│   ├── scoring.py            # 0–100 quality score + trend
│   ├── incidents.py          # incident lifecycle + remediation
│   ├── alerts.py             # alert rules, cooldowns, digest
│   ├── store.py              # atomic JSON store + JSONL audit log
│   ├── engine.py             # scan runs (profile → rules → anomaly
│   │                         #   → score → incidents → alerts)
│   ├── api.py                # HTTP API (stdlib http.server)
│   ├── console.py            # light-theme admin console HTML
│   ├── demo.py               # end-to-end demo (Fernwood Retail)
│   └── cli.py                # argparse CLI (all subcommands)
├── tests/                    # one test file per module (208 tests)
├── eval/
│   └── golden_eval.py        # 10 deterministic golden-eval cases
└── examples/
    └── demo.py               # `python3 examples/demo.py`
```

Design notes:

- **Config first.** Thresholds, cooldowns, and scoring penalties all
  live in `Config` (defaults < file < env < explicit kwargs); the
  data directory is only ever set explicitly.
- **The incident gate is load-bearing.** `resolve` refuses an empty
  or missing note with `ApprovalError`, so a critical failure can
  never be silently closed by automation.
- **Persistence is boring on purpose.** A single JSON document saved
  atomically means a crash mid-save cannot corrupt state; the audit
  log is append-only so incident and alert history is
  reconstructable.
- **Anomalies are relative, not absolute.** Detection runs against
  the dataset's own stored metric history, so a small dataset and a
  huge one are judged by their own baselines.

## How to run

Requires Python 3.10+. No dependencies to install.

```bash
cd ai-data-quality-monitor
export PYTHONPATH=src

# End-to-end demo (fictional Fernwood Retail data, temp dir only)
python3 -m dataquality demo

# Register a dataset from a file, add rules, scan it
python3 -m dataquality --data-dir ./dq-data register-source \
  --name orders --file /path/to/orders.csv
python3 -m dataquality --data-dir ./dq-data add-rule \
  --dataset orders --type uniqueness --column order_id \
  --severity critical --threshold 0
python3 -m dataquality --data-dir ./dq-data add-rule \
  --dataset orders --type freshness --column order_ts \
  --severity critical --threshold 86400
python3 -m dataquality --data-dir ./dq-data scan orders
python3 -m dataquality --data-dir ./dq-data score orders
python3 -m dataquality --data-dir ./dq-data incidents

# Acknowledge + resolve an incident (a note is mandatory)
python3 -m dataquality --data-dir ./dq-data acknowledge <incident-id>
python3 -m dataquality --data-dir ./dq-data resolve <incident-id> \
  --note "Pipeline rerun completed; data refreshed."

# HTTP API + admin console on http://127.0.0.1:8766/
python3 -m dataquality --data-dir ./dq-data serve

# Golden eval (10 deterministic cases)
python3 -m dataquality eval
# or: python3 eval/golden_eval.py
```

State lives in `<data_dir>/state.json` + `<data_dir>/audit.jsonl`;
pass `--data-dir` (or set `AI_DATA_QUALITY_DATA_DIR`) to move it.
`--data-dir` works before the subcommand and after it.

## Configuration

| Setting | Default | Env var |
| --- | --- | --- |
| `data_dir` | `dataquality-data` | `AI_DATA_QUALITY_DATA_DIR` |
| `freshness_max_age_seconds` | `86400` | `AI_DATA_QUALITY_FRESHNESS_MAX_AGE_SECONDS` |
| `anomaly_z_threshold` | `3.0` | `AI_DATA_QUALITY_ANOMALY_Z_THRESHOLD` |
| `anomaly_min_history` | `7` | `AI_DATA_QUALITY_ANOMALY_MIN_HISTORY` |
| `alert_cooldown_seconds` | `3600` | `AI_DATA_QUALITY_ALERT_COOLDOWN_SECONDS` |
| `score_critical_penalty` | `25.0` | `AI_DATA_QUALITY_SCORE_CRITICAL_PENALTY` |
| `score_warning_penalty` | `10.0` | `AI_DATA_QUALITY_SCORE_WARNING_PENALTY` |
| `score_info_penalty` | `3.0` | `AI_DATA_QUALITY_SCORE_INFO_PENALTY` |
| `api_host` / `api_port` | `127.0.0.1` / `8766` | `AI_DATA_QUALITY_API_HOST` / `AI_DATA_QUALITY_API_PORT` |

A JSON config file can be loaded with `Config.from_file(path)`; unknown
keys are rejected.

## Test results

Run: `PYTHONPATH=src python3 -m unittest discover -s tests -t .`
(Python 3.12, 2026-11-19.) **208 tests, all passing.**

| Test file | Module under test | Tests |
| --- | --- | --- |
| `tests/test_config.py` | `config.py` | 11 |
| `tests/test_types.py` | `types.py` | 16 |
| `tests/test_sources.py` | `sources.py` | 21 |
| `tests/test_profiler.py` | `profiler.py` | 13 |
| `tests/test_rules.py` | `rules.py` | 32 |
| `tests/test_anomaly.py` | `anomaly.py` | 17 |
| `tests/test_scoring.py` | `scoring.py` | 11 |
| `tests/test_incidents.py` | `incidents.py` | 16 |
| `tests/test_alerts.py` | `alerts.py` | 12 |
| `tests/test_store.py` | `store.py` | 15 |
| `tests/test_engine.py` | `engine.py` | 13 |
| `tests/test_api.py` | `api.py`, `console.py` | 13 |
| `tests/test_cli.py` | `cli.py` | 14 |
| `tests/test_demo.py` | `demo.py`, package surface | 4 |
| **Total** | | **208** |

## Golden eval

Run: `python3 eval/golden_eval.py` — **10/10 cases passed** (2026-11-19).

| Case | Result |
| --- | --- |
| Freshness fires on stale data | PASS — age 864000s vs max 86400s |
| Freshness passes on fresh data | PASS — score 100 |
| Uniqueness catches duplicate keys | PASS — dup rate 0.0400, 3 evidence rows |
| Validity catches bad enum value | PASS — invalid rate 0.0182 (2 bad rows) |
| Referential integrity catches orphan FKs | PASS — coverage 0.9833 (2 orphans) |
| Consistency catches total != qty*price | PASS — hold rate 0.9917 (1 violation) |
| Anomaly fires on volume drop | PASS — z=-90.01 |
| Anomaly quiet on stable series | PASS — z=-0.10; flat-series guards ok |
| Score math (100 clean, drops with failures) | PASS — clean 100.0, mixed 62.0 |
| Incident gate (note required, recorded in audit) | PASS — empty/None note refused, no duplicate incident |

## Demo output (summary)

`python3 -m dataquality demo` seeds the four Fernwood Retail
datasets with 12 rules, then: a clean `orders` scan (score 100, 6
checks pass); a stale `inventory` scan (freshness fails critical,
score 75, incident opens); an `orders` scan with 5 duplicate order
ids (uniqueness fails critical, score 75, second incident opens);
after 8 baseline scans, a shrunken 12-row `orders` snapshot (volume
rule fails, anomaly fires on the row-count drop with z=-72.33, score
90); the inventory incident is acknowledged and resolved with a
note after a no-note resolve is refused. Final stats: 4 datasets,
12 rules, 12 runs, 2 incidents, 4 alerts fired, 36 audit entries.
Nothing is written outside the temp dir.

## Bugs found and fixed during this build

1. **CheckResult did not record the effective threshold (real bug,
   fixed in `rules.py`).** When a rule relied on a default threshold
   (e.g. completeness 0.05) or a params value (freshness
   `max_age_seconds`), the result's `threshold` stayed `None` even
   though the message quoted the effective value. Every evaluator
   now stamps the effective threshold onto the result.
2. **Incident test helper hardcoded the dataset (test bug).** The
   list-filter test opened two incidents for different datasets but
   the helper always used `dataset="inventory"`, so the second open
   deduped against the first. Fixed the helper to take a dataset.
3. **Completeness test used a 1-in-3 null rate against a 0.05
   threshold (test bug).** The passing case now uses 1 null in 25
   rows (rate 0.04).
4. **Anomaly test asserted z == 0.0 for a value 0.125 below the
   mean (test bug).** The value is close but not equal to the mean
   (z=-0.10); the assertion now checks `|z| < 0.5`.

## License

MIT — see [LICENSE](LICENSE). Copyright 2026 Suresh Itha.
