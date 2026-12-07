"""Command-line interface for the data-quality monitor.

Subcommands:

- ``register-source`` — register a dataset from a CSV/JSON file
- ``add-rule``         — add a quality rule to a dataset
- ``list-rules``       — list rules (optionally for one dataset)
- ``scan``             — run a scan over a dataset snapshot
- ``profile``          — profile a dataset snapshot (no rules)
- ``score``            — latest quality score + trend for a dataset
- ``incidents``        — list incidents (``--status`` / ``--dataset``)
- ``acknowledge``      — acknowledge an incident
- ``resolve``          — resolve an incident (``--note`` is required)
- ``alerts``           — list fired alerts (``--channel`` / ``--dataset``)
- ``serve``            — start the HTTP API + admin console
- ``stats``            — store statistics
- ``demo``             — end-to-end demo in a temp dir (fictional data)
- ``eval``             — run the golden eval suite

``--data-dir`` works before the subcommand and after it:
``python -m dataquality --data-dir <dir> scan orders`` and
``python -m dataquality scan orders --data-dir <dir>`` are equivalent.
State lives in ``<data_dir>/state.json`` + ``<data_dir>/audit.jsonl``;
``AI_DATA_QUALITY_DATA_DIR`` (and the other ``AI_DATA_QUALITY_*``
vars) set the same values. Explicit flags win over env vars.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

from . import __version__
from .alerts import AlertManager, default_alert_rules
from .api import serve_api
from .config import Config
from .engine import latest_score, profile_dataset, run_scan
from .errors import DataQualityError, NotFoundError
from .incidents import IncidentManager
from .sources import FakeSourceProvider, _coerce_value
from .store import DataQualityStore
from .types import Dataset, Rule


# -- provider ---------------------------------------------------------------
class _CliProvider:
    """Serves registered datasets: fake Fernwood data for ``fake``
    datasets, the registered file for ``csv``/``json`` datasets."""

    def __init__(self, store: DataQualityStore) -> None:
        self.store = store
        self.fake = FakeSourceProvider()

    def list_datasets(self) -> list[str]:
        return [d.name for d in self.store.list_datasets()]

    def get_rows(self, name: str) -> list[dict]:
        dataset = self.store.get_dataset(name)
        if dataset is None:
            raise NotFoundError(f"dataset not registered: {name}")
        if dataset.source_kind == "csv":
            with open(dataset.source_ref, "r", encoding="utf-8",
                      newline="") as fh:
                reader = csv.DictReader(fh)
                return [{k: _coerce_value(v) for k, v in row.items()}
                        for row in reader]
        if dataset.source_kind == "json":
            with open(dataset.source_ref, "r", encoding="utf-8") as fh:
                payload = json.load(fh)
            rows = payload["rows"] if isinstance(payload, dict) else payload
            return [dict(row) for row in rows]
        return self.fake.get_rows(name)


def _open_store(args) -> DataQualityStore:
    config = Config.from_env(
        overrides={"data_dir": getattr(args, "data_dir", None)})
    return DataQualityStore(config)


def _provider(store: DataQualityStore) -> _CliProvider:
    return _CliProvider(store)


def _print_json(payload) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))


def _load_json_file(path: str):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


# -- subcommands -------------------------------------------------------------
def cmd_register_source(args) -> int:
    store = _open_store(args)
    path = args.file
    if not os.path.exists(path):
        raise NotFoundError(f"file not found: {path}")
    ext = os.path.splitext(path)[1].lower()
    if ext == ".csv":
        kind = "csv"
        with open(path, "r", encoding="utf-8", newline="") as fh:
            columns = next(csv.reader(fh))
    elif ext == ".json":
        kind = "json"
        payload = _load_json_file(path)
        rows = payload["rows"] if isinstance(payload, dict) else payload
        columns = sorted({k for row in rows for k in row})
    else:
        print("error: --file must be a .csv or .json file",
              file=sys.stderr)
        return 1
    dataset = Dataset(name=args.name, description=args.description or "",
                      owner=args.owner or "", source_kind=kind,
                      source_ref=os.path.abspath(path),
                      columns=columns)
    store.register_dataset(dataset, actor=args.actor)
    for alert_rule in default_alert_rules(args.name):
        store.add_alert_rule(alert_rule)
    _print_json(dataset.to_dict())
    return 0


def cmd_add_rule(args) -> int:
    store = _open_store(args)
    params = json.loads(args.params) if args.params else {}
    rule = Rule(dataset=args.dataset, rule_type=args.type,
                severity=args.severity, column=args.column,
                threshold=args.threshold, params=params,
                owner=args.owner or "",
                description=args.description or "")
    store.add_rule(rule, actor=args.actor)
    _print_json(rule.to_dict())
    return 0


def cmd_list_rules(args) -> int:
    store = _open_store(args)
    rules = store.list_rules(dataset=args.dataset,
                             enabled_only=args.enabled_only)
    _print_json([r.to_dict() for r in rules])
    return 0


def cmd_scan(args) -> int:
    store = _open_store(args)
    now = args.now if args.now is not None else None
    run = run_scan(store, _provider(store), args.dataset, now=now,
                   actor=args.actor)
    _print_json(run.to_dict())
    print(f"scan {args.dataset}: score {run.score:.1f} "
          f"({run.status}), {len(run.results)} checks, "
          f"{len(run.failures)} failures, "
          f"{len(run.anomalies)} anomalies")
    return 0 if run.status == "pass" else 0


def cmd_profile(args) -> int:
    store = _open_store(args)
    profile = profile_dataset(store, _provider(store), args.dataset)
    _print_json(profile.to_dict())
    return 0


def cmd_score(args) -> int:
    store = _open_store(args)
    score = latest_score(store, args.dataset)
    if score is None:
        print(f"no runs yet for dataset: {args.dataset}",
              file=sys.stderr)
        return 1
    _print_json(score.to_dict())
    return 0


def cmd_incidents(args) -> int:
    store = _open_store(args)
    manager = IncidentManager(store)
    _print_json([i.to_dict() for i in manager.list_incidents(
        status=args.status, dataset=args.dataset)])
    return 0


def cmd_acknowledge(args) -> int:
    store = _open_store(args)
    manager = IncidentManager(store)
    incident = manager.acknowledge(args.incident_id, actor=args.actor)
    print(f"acknowledged {incident.id} ({incident.status})")
    return 0


def cmd_resolve(args) -> int:
    store = _open_store(args)
    manager = IncidentManager(store)
    incident = manager.resolve(args.incident_id, actor=args.actor,
                               note=args.note)
    print(f"resolved {incident.id}: {incident.resolution_note!r}")
    return 0


def cmd_alerts(args) -> int:
    store = _open_store(args)
    manager = AlertManager(store)
    _print_json([a.to_dict() for a in manager.list_alerts(
        dataset=args.dataset, channel=args.channel)])
    return 0


def cmd_serve(args) -> int:
    store = _open_store(args)
    serve_api(store, _provider(store), host=args.host, port=args.port)
    return 0


def cmd_stats(args) -> int:
    store = _open_store(args)
    _print_json(store.stats())
    return 0


def cmd_demo(args) -> int:
    from .demo import run_demo
    return run_demo()


def cmd_eval(args) -> int:
    eval_path = (Path(__file__).resolve().parents[2]
                 / "eval" / "golden_eval.py")
    spec = importlib.util.spec_from_file_location(
        "ai_data_quality_monitor_golden_eval", eval_path)
    if spec is None or spec.loader is None:
        print(f"error: golden eval not found at {eval_path}",
              file=sys.stderr)
        return 1
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.main()


# -- parser -------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dataquality",
        description="Production data-quality observability (stdlib-only).")
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {__version__}")
    # Top-level --data-dir / --actor. The same options are added to
    # every subparser via ``common`` below with SUPPRESS defaults, so
    # a value given before the subcommand is not clobbered by the
    # subparser's defaults, and a value given after it still works.
    parser.add_argument("--data-dir", default=None,
                        help="directory holding state.json + audit.jsonl")
    parser.add_argument("--actor", default="cli",
                        help="actor name recorded in the audit log")
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data-dir", default=argparse.SUPPRESS,
                        help="directory holding state.json + audit.jsonl")
    common.add_argument("--actor", default=argparse.SUPPRESS,
                        help="actor name recorded in the audit log")

    p = sub.add_parser("register-source",
                       parents=[common],
                       help="register a dataset from a CSV/JSON file")
    p.add_argument("--name", required=True)
    p.add_argument("--file", required=True)
    p.add_argument("--description", default="")
    p.add_argument("--owner", default="")
    p.set_defaults(func=cmd_register_source)

    p = sub.add_parser("add-rule", parents=[common],
                       help="add a quality rule to a dataset")
    p.add_argument("--dataset", required=True)
    p.add_argument("--type", required=True,
                   choices=["completeness", "uniqueness", "validity",
                            "freshness", "volume", "referential_integrity",
                            "consistency"])
    p.add_argument("--column", default=None)
    p.add_argument("--severity", default="warning",
                   choices=["info", "warning", "critical"])
    p.add_argument("--threshold", type=float, default=None)
    p.add_argument("--owner", default="")
    p.add_argument("--description", default="")
    p.add_argument("--params", default="",
                   help='JSON params, e.g. {"expected_min": 50}')
    p.set_defaults(func=cmd_add_rule)

    p = sub.add_parser("list-rules", parents=[common],
                       help="list rules")
    p.add_argument("--dataset", default=None)
    p.add_argument("--enabled-only", action="store_true")
    p.set_defaults(func=cmd_list_rules)

    p = sub.add_parser("scan", parents=[common],
                       help="run a scan over a dataset snapshot")
    p.add_argument("dataset")
    p.add_argument("--now", type=float, default=None,
                   help="epoch seconds to evaluate freshness against")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("profile", parents=[common],
                       help="profile a dataset snapshot (no rules)")
    p.add_argument("dataset")
    p.set_defaults(func=cmd_profile)

    p = sub.add_parser("score", parents=[common],
                       help="latest quality score + trend for a dataset")
    p.add_argument("dataset")
    p.set_defaults(func=cmd_score)

    p = sub.add_parser("incidents", parents=[common],
                       help="list incidents")
    p.add_argument("--status", default=None,
                   choices=["open", "acknowledged", "resolved"])
    p.add_argument("--dataset", default=None)
    p.set_defaults(func=cmd_incidents)

    p = sub.add_parser("acknowledge", parents=[common],
                       help="acknowledge an incident")
    p.add_argument("incident_id")
    p.set_defaults(func=cmd_acknowledge)

    p = sub.add_parser("resolve", parents=[common],
                       help="resolve an incident (note required)")
    p.add_argument("incident_id")
    p.add_argument("--note", required=True)
    p.set_defaults(func=cmd_resolve)

    p = sub.add_parser("alerts", parents=[common],
                       help="list fired alerts")
    p.add_argument("--channel", default=None,
                   choices=["immediate", "digest"])
    p.add_argument("--dataset", default=None)
    p.set_defaults(func=cmd_alerts)

    p = sub.add_parser("serve", parents=[common],
                       help="start the HTTP API + admin console")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8766)
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("stats", parents=[common],
                       help="store statistics")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("demo", parents=[common],
                       help="end-to-end demo in a temp dir")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("eval", parents=[common],
                       help="run the golden eval suite")
    p.set_defaults(func=cmd_eval)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except DataQualityError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as exc:
        print(f"error: invalid JSON: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
