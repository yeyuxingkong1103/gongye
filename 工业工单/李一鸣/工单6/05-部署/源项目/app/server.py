from __future__ import annotations

import asyncio
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import (
    auth,
    core,  # noqa: E402
    feedback,
)


class Handler(BaseHTTPRequestHandler):
    server_version = "IndustrialAgentLocal/0.1"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: object) -> None:
        line = "%s - %s" % (self.address_string(), fmt % args)
        core.append_jsonl(core.RUNTIME / "http_access.jsonl", {"line": line, "at": core.utc_now()})

    def respond(
        self, status: int, body: object, content_type: str = "application/json; charset=utf-8"
    ) -> None:
        if content_type.startswith("application/json"):
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            payload = body.encode("utf-8")
        else:
            payload = body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)

    def body_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length > 1_000_000:
            raise ValueError("request body too large")
        return json.loads(self.rfile.read(length).decode("utf-8")) if length else {}

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/" or path == "/index.html":
            asset = ROOT / "app" / "static" / "index.html"
            self.respond(200, asset.read_text(encoding="utf-8"), "text/html; charset=utf-8")
            return
        if path == "/api/health":
            chunks = core.get_chunks()
            assets = (
                json.loads((core.DERIVED / "manifest.json").read_text(encoding="utf-8"))
                if (core.DERIVED / "manifest.json").exists()
                else {"source_count": 0}
            )
            self.respond(
                200,
                {
                    "status": "ok",
                    "environment": "local-mock",
                    "chunk_count": len(chunks),
                    "asset_count": assets.get("source_count", 0),
                    "live_integrations": {"scada": False, "erp": False, "eam": False, "llm": False},
                    "at": core.utc_now(),
                },
            )
            return
        if path == "/api/assets":
            manifest = core.DERIVED / "manifest.json"
            self.respond(
                200,
                json.loads(manifest.read_text(encoding="utf-8"))
                if manifest.exists()
                else {"source_count": 0, "source_assets": []},
            )
            return
        if path == "/api/workorders":
            self.respond(200, core.read_jsonl(core.RUNTIME / "workorders.jsonl"))
            return
        if path == "/api/traces":
            query = parse_qs(parsed.query)
            trace_id = (query.get("trace_id") or [None])[0]
            traces = core.read_jsonl(core.RUNTIME / "traces.jsonl")
            if trace_id:
                traces = [row for row in traces if row.get("trace_id") == trace_id]
            self.respond(200, traces[-300:])
            return
        if path == "/api/badcases":
            self.respond(200, core.read_jsonl(core.RUNTIME / "badcases_pool.jsonl")[-300:])
            return
        if path == "/api/metrics":
            traces = core.read_jsonl(core.RUNTIME / "traces.jsonl")
            badcases = core.read_jsonl(core.RUNTIME / "badcases_pool.jsonl")
            workorders = core.read_jsonl(core.RUNTIME / "workorders.jsonl")
            gate_path = ROOT / "reports" / "quality_gate_latest.json"
            gate = json.loads(gate_path.read_text(encoding="utf-8")) if gate_path.exists() else None
            self.respond(
                200,
                {
                    "trace_count": len({row.get("trace_id") for row in traces}),
                    "span_count": len(traces),
                    "badcase_open": sum(row.get("status") == "OPEN" for row in badcases),
                    "workorder_count": len(workorders),
                    "gate": gate,
                },
            )
            return
        self.respond(404, {"error": "not found"})

    def do_POST(self) -> None:
        try:
            body = self.body_json()
            path = urlparse(self.path).path
            if path == "/api/login":
                self.respond(200, auth.login(str(body.get("username", "")), str(body.get("password", ""))))
            elif path == "/api/search":
                result = asyncio.run(
                    core.search(
                        str(body.get("query", "")),
                        str(body.get("mode", "hybrid")),
                        bool(body.get("use_cache", True)),
                    )
                )
                self.respond(200, result)
            elif path == "/api/diagnose":
                if not str(body.get("query", "")).strip():
                    raise ValueError("query is required")
                result = asyncio.run(
                    core.diagnose(
                        str(body["query"]),
                        body.get("device_id"),
                        str(body.get("site_id", "East_China")),
                        str(body.get("mode", "hybrid")),
                    )
                )
                self.respond(200, result)
            elif path == "/api/inventory":
                self.respond(
                    200, core.inventory(str(body.get("part_no", "")), str(body.get("site_id", "East_China")))
                )
            elif path == "/api/workorders":
                profile = auth.authenticate(self.headers.get("Authorization"))
                if profile["role"] not in {"technician", "maintenance_supervisor"}:
                    raise PermissionError("当前角色不能创建工单")
                if str(body.get("site_id", "East_China")) != profile["site_id"]:
                    raise PermissionError("禁止跨基地操作")
                if not isinstance(body.get("diagnosis"), dict):
                    raise ValueError("diagnosis object is required")
                self.respond(
                    201, core.create_workorder(body["diagnosis"], str(body.get("site_id", "East_China")))
                )
            elif path.startswith("/api/workorders/") and path.endswith("/approve"):
                workorder_id = path.split("/")[-2]
                profile = auth.authenticate(self.headers.get("Authorization"))
                row = core.approve_workorder(
                    workorder_id,
                    profile["username"],
                    profile["role"],
                    str(body.get("decision", "")),
                    str(body.get("note", "")),
                    profile["site_id"],
                )
                self.respond(200, row)
            elif path.startswith("/api/workorders/") and path.split("/")[-1] in {
                "start",
                "feedback",
                "review",
                "cancel",
                "edit",
            }:
                profile = auth.authenticate(self.headers.get("Authorization"))
                segments = path.split("/")
                self.respond(200, feedback.transition(segments[-2], segments[-1], profile, body))
            elif path == "/api/badcases":
                self.respond(201, core.record_badcase(body))
            elif path == "/api/quality-gate":
                self.respond(200, core.quality_gate())
            else:
                self.respond(404, {"error": "not found"})
        except PermissionError as exc:
            self.respond(403, {"error": str(exc)})
        except KeyError as exc:
            self.respond(404, {"error": str(exc)})
        except (ValueError, json.JSONDecodeError) as exc:
            self.respond(400, {"error": str(exc)})
        except Exception as exc:
            self.respond(500, {"error": type(exc).__name__, "message": str(exc)})


def main() -> None:
    if not (core.DERIVED / "chunks.jsonl").exists():
        print("Knowledge assets are not built. Run: python scripts/build_assets.py", flush=True)
        raise SystemExit(2)
    host = os.environ.get("AGENT_BIND_HOST", "127.0.0.1")
    auth.bootstrap()
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Industrial Agent local-mock UI: http://{host}:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
