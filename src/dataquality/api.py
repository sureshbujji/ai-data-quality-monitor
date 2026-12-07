"""HTTP API (stdlib ``http.server``) + admin console.

Endpoints:

- ``GET /`` — light-theme admin console (see ``console.py``)
- ``GET /api/datasets`` — registered datasets
- ``GET /api/datasets/<name>`` — one dataset + latest profile
- ``GET /api/datasets/<name>/profile`` — column profile
- ``POST /api/datasets/<name>/scan`` — run a scan, return the Run
- ``GET /api/scores`` — latest score per dataset (with run status)
- ``GET /api/runs?dataset=<name>`` — run history
- ``GET /api/incidents`` — incidents (``?status=`` / ``?dataset=``)
- ``POST /api/incidents/<id>/acknowledge`` — acknowledge
- ``POST /api/incidents/<id>/resolve`` — resolve (JSON ``{"note": ...}``)
- ``GET /api/alerts`` — fired alerts (``?channel=`` / ``?dataset=``)
- ``GET /api/audit`` — recent audit entries
- ``GET /api/stats`` — store statistics
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .console import render_console
from .engine import latest_score, profile_dataset, run_scan
from .errors import DataQualityError
from .incidents import IncidentManager


def _json_body(handler: BaseHTTPRequestHandler) -> dict:
    length = int(handler.headers.get("Content-Length") or 0)
    if length <= 0:
        return {}
    raw = handler.rfile.read(length)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


class DataQualityHandler(BaseHTTPRequestHandler):
    store = None  # set by serve_api
    provider = None  # set by serve_api

    def log_message(self, *args):  # keep the console quiet
        pass

    def _send_json(self, payload, status: int = 200) -> None:
        body = json.dumps(payload, indent=2, sort_keys=True,
                          default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html: str) -> None:
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 - http.server naming
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)
        store, provider = self.store, self.provider
        try:
            if path == "/":
                self._send_html(render_console())
                return
            if path == "/api/datasets":
                self._send_json([d.to_dict()
                                 for d in store.list_datasets()])
                return
            if path == "/api/scores":
                scores = []
                for dataset in store.list_datasets():
                    score = latest_score(store, dataset.name)
                    if score is None:
                        continue
                    runs = store.list_runs(dataset=dataset.name)
                    scores.append({
                        "dataset": dataset.name,
                        "score": score.score,
                        "run_id": score.run_id,
                        "status": runs[-1].status if runs else "pass",
                        "trend": score.trend,
                    })
                self._send_json(scores)
                return
            if path == "/api/runs":
                dataset = query.get("dataset", [None])[0]
                self._send_json([r.to_dict()
                                 for r in store.list_runs(dataset=dataset)])
                return
            if path == "/api/incidents":
                self._send_json([i.to_dict() for i in store.list_incidents(
                    status=query.get("status", [None])[0],
                    dataset=query.get("dataset", [None])[0])])
                return
            if path == "/api/alerts":
                from .alerts import AlertManager
                manager = AlertManager(store)
                self._send_json([a.to_dict() for a in manager.list_alerts(
                    dataset=query.get("dataset", [None])[0],
                    channel=query.get("channel", [None])[0])])
                return
            if path == "/api/audit":
                self._send_json(store.read_audit(limit=200))
                return
            if path == "/api/stats":
                self._send_json(store.stats())
                return
            parts = [p for p in path.split("/") if p]
            if len(parts) == 3 and parts[0] == "api" \
                    and parts[1] == "datasets" and parts[2]:
                name = parts[2]
                dataset = store.get_dataset(name)
                if dataset is None:
                    self._send_json({"error": f"unknown dataset: {name}"},
                                    status=404)
                    return
                self._send_json(dataset.to_dict())
                return
            if len(parts) == 4 and parts[0] == "api" \
                    and parts[1] == "datasets" and parts[3] == "profile":
                name = parts[2]
                if store.get_dataset(name) is None:
                    self._send_json({"error": f"unknown dataset: {name}"},
                                    status=404)
                    return
                profile = profile_dataset(store, provider, name)
                self._send_json(profile.to_dict())
                return
            self._send_json({"error": f"unknown route: {path}"}, status=404)
        except DataQualityError as exc:
            self._send_json({"error": str(exc)}, status=400)
        except Exception as exc:  # pragma: no cover - defensive
            self._send_json({"error": str(exc)}, status=500)

    def do_POST(self) -> None:  # noqa: N802 - http.server naming
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        store, provider = self.store, self.provider
        try:
            parts = [p for p in path.split("/") if p]
            if len(parts) == 4 and parts[0] == "api" \
                    and parts[1] == "datasets" and parts[3] == "scan":
                name = parts[2]
                run = run_scan(store, provider, name, actor="api")
                self._send_json(run.to_dict())
                return
            if len(parts) == 4 and parts[0] == "api" \
                    and parts[1] == "incidents" \
                    and parts[3] == "acknowledge":
                manager = IncidentManager(store)
                incident = manager.acknowledge(parts[2], actor="api")
                self._send_json(incident.to_dict())
                return
            if len(parts) == 4 and parts[0] == "api" \
                    and parts[1] == "incidents" and parts[3] == "resolve":
                body = _json_body(self)
                manager = IncidentManager(store)
                incident = manager.resolve(parts[2], actor="api",
                                           note=body.get("note"))
                self._send_json(incident.to_dict())
                return
            self._send_json({"error": f"unknown route: {path}"}, status=404)
        except DataQualityError as exc:
            self._send_json({"error": str(exc)}, status=400)
        except Exception as exc:  # pragma: no cover - defensive
            self._send_json({"error": str(exc)}, status=500)


def serve_api(store, provider, host: str = "127.0.0.1",
              port: int = 8766) -> None:
    """Start the HTTP API + admin console (blocks until interrupted)."""
    handler = type("BoundHandler", (DataQualityHandler,), {
        "store": store, "provider": provider})
    server = ThreadingHTTPServer((host, port), handler)
    print(f"data-quality API + console at http://{host}:{port}/ "
          f"(Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopping API server")
    finally:
        server.server_close()
