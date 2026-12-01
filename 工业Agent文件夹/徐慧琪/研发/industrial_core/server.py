"""同源静态站点与 REST API 服务；包含请求边界、统一错误和真实指标。"""
from __future__ import annotations

import json
import logging
import mimetypes
import os
import re
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .agent import DiagnosisAgent
from .knowledge import KnowledgeBase
from .metrics import RuntimeMetrics
from .repository import StateConflict, WorkOrderRepository
from .security import Principal, SafetyGuard, SecurityViolation

ROOT = Path(__file__).resolve().parents[2]
WEB_ROOT = ROOT / "研发" / "web"
KNOWLEDGE_ROOT = ROOT / "Electrical-Equipment-Maintenance-System-main" / "Electrical-Equipment-Maintenance-System-main"


class PayloadTooLarge(ValueError):
    """请求体超限独立异常，确保接口按文档返回 413 而不是普通参数错误。"""


class Application:
    """组合知识库、SQLite、Agent 和指标，整个进程只初始化一次。"""

    def __init__(self) -> None:
        self.started_monotonic = time.monotonic()
        self.mode = os.getenv("IND_MODE", "MOCK").upper()
        if self.mode not in {"MOCK", "LIVE"}:
            raise ValueError("IND_MODE仅支持MOCK或LIVE")
        database = Path(os.getenv("IND_DATABASE", str(ROOT / "研发" / "runtime" / "industrial.db")))
        self.knowledge = KnowledgeBase(KNOWLEDGE_ROOT)
        self.repository = WorkOrderRepository(database)
        self.agent = DiagnosisAgent(self.knowledge, self.repository)
        self.metrics = RuntimeMetrics()

    def health(self) -> dict:
        """健康结果只表示本地进程和知识索引，不把外部系统标为已连接。"""
        return {
            "status": "UP",
            "version": "1.0.0",
            "mode": self.mode,
            "knowledge": {"cases": len(self.knowledge.cases), "version": self.knowledge.version},
            "uptime_seconds": round(time.monotonic() - self.started_monotonic, 3),
            "integrations": {"SCADA": "NOT_RUN", "ERP": "NOT_RUN", "EAM": "NOT_RUN"},
        }


class IndustrialHTTPServer(ThreadingHTTPServer):
    """携带共享 Application 的线程服务器，请求结束时线程资源自动回收。"""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], application: Application) -> None:
        self.application = application
        super().__init__(address, IndustrialRequestHandler)


class IndustrialRequestHandler(BaseHTTPRequestHandler):
    """API 与静态资源统一入口，所有响应带安全头和请求追踪号。"""

    server: IndustrialHTTPServer
    protocol_version = "HTTP/1.1"
    MAX_BODY = 1024 * 1024

    def log_message(self, fmt: str, *args) -> None:
        """访问日志只记录路径和状态，不记录认证头与请求体。"""
        logging.info(json.dumps({"client": self.client_address[0], "message": fmt % args}, ensure_ascii=False))

    def do_GET(self) -> None:
        """处理健康、案例、工单、指标和静态页面读取。"""
        self._dispatch("GET")

    def do_POST(self) -> None:
        """处理检索、诊断、建单和状态迁移写入。"""
        self._dispatch("POST")

    def _dispatch(self, method: str) -> None:
        """统一计时和异常映射，避免业务异常泄露服务器堆栈。"""
        started = time.perf_counter()
        path = urlsplit(self.path).path
        operation = "static"
        if path.startswith("/api/"):
            operation = path.removeprefix("/api/").replace("/", "_")
        trace_id = self.headers.get("X-Request-Id", f"http_{uuid.uuid4().hex[:20]}")[:64]
        error = False
        try:
            self._route(method, trace_id)
        except SecurityViolation as exc:
            error = True
            self._send_json(422, {"error": {"code": "SECURITY_BLOCKED", "message": str(exc), "trace_id": trace_id}}, trace_id)
        except PermissionError as exc:
            error = True
            self._send_json(403, {"error": {"code": "FORBIDDEN", "message": str(exc), "trace_id": trace_id}}, trace_id)
        except StateConflict as exc:
            error = True
            code = "VERSION_CONFLICT" if "VERSION_CONFLICT" in str(exc) else ("SAFETY_GATE_BLOCKED" if "COMPLETED" in str(exc) else "INVALID_STATE")
            self._send_json(409, {"error": {"code": code, "message": str(exc), "trace_id": trace_id}}, trace_id)
        except KeyError as exc:
            error = True
            self._send_json(404, {"error": {"code": "NOT_FOUND", "message": f"资源不存在：{exc.args[0]}", "trace_id": trace_id}}, trace_id)
        except PayloadTooLarge as exc:
            error = True
            self._send_json(413, {"error": {"code": "PAYLOAD_TOO_LARGE", "message": str(exc), "trace_id": trace_id}}, trace_id)
        except ValueError as exc:
            error = True
            self._send_json(400, {"error": {"code": "INVALID_ARGUMENT", "message": str(exc), "trace_id": trace_id}}, trace_id)
        except Exception:
            error = True
            logging.error("未处理异常 trace_id=%s\n%s", trace_id, traceback.format_exc())
            self._send_json(500, {"error": {"code": "INTERNAL_ERROR", "message": "服务内部错误，请根据trace_id排查", "trace_id": trace_id}}, trace_id)
        finally:
            self.server.application.metrics.record(operation, (time.perf_counter() - started) * 1000, error)

    def _route(self, method: str, trace_id: str) -> None:
        """显式路由表避免动态执行路径；未匹配的 API 一律返回 404。"""
        parsed = urlsplit(self.path)
        path = parsed.path
        principal = Principal.from_headers(self.headers)
        app = self.server.application
        if method == "GET" and path == "/api/health":
            self._send_json(200, app.health(), trace_id)
            return
        if method == "GET" and path == "/api/v1/metrics":
            SafetyGuard.authorize(principal.role, "read")
            self._send_json(200, app.metrics.snapshot(), trace_id)
            return
        if method == "GET" and path == "/api/v1/cases":
            SafetyGuard.authorize(principal.role, "read")
            params = parse_qs(parsed.query)
            query = params.get("query", [""])[0]
            if query:
                SafetyGuard.validate_query(query)
            try:
                limit = int(params.get("limit", ["10"])[0])
            except ValueError as exc:
                raise ValueError("limit必须为整数") from exc
            if not 1 <= limit <= 50:
                raise ValueError("limit必须为1～50")
            items = app.knowledge.list_cases(query, limit)
            self._send_json(200, {"items": items, "total": len(items), "knowledge_version": app.knowledge.version}, trace_id)
            return
        if method == "GET" and path == "/api/v1/workorders":
            SafetyGuard.authorize(principal.role, "read")
            self._send_json(200, {"items": app.repository.list_work_orders(), "mode": "MOCK", "external_eam_status": "NOT_RUN"}, trace_id)
            return
        order_match = re.fullmatch(r"/api/v1/workorders/([A-Za-z0-9-]+)", path)
        if method == "GET" and order_match:
            SafetyGuard.authorize(principal.role, "read")
            order = app.repository.get_work_order(order_match.group(1))
            if not order:
                raise KeyError(order_match.group(1))
            SafetyGuard.authorize_base(order["base_id"], list(principal.base_ids))
            self._send_json(200, order, trace_id)
            return
        diagnosis_match = re.fullmatch(r"/api/v1/diagnoses/([A-Za-z0-9-]+)", path)
        if method == "GET" and diagnosis_match:
            SafetyGuard.authorize(principal.role, "read")
            diagnosis = app.repository.get_diagnosis(diagnosis_match.group(1))
            if not diagnosis:
                raise KeyError(diagnosis_match.group(1))
            SafetyGuard.authorize_base(diagnosis["base_id"], list(principal.base_ids))
            self._send_json(200, diagnosis, trace_id)
            return
        if method == "POST" and path == "/api/v1/retrieve":
            SafetyGuard.authorize(principal.role, "read")
            body = self._read_json()
            result = app.agent.retrieve(str(body.get("query", "")), int(body.get("top_k", 3)), bool(body.get("simulate_failure", False)))
            self._send_json(200, result, trace_id)
            return
        if method == "POST" and path == "/api/v1/diagnose":
            SafetyGuard.authorize(principal.role, "diagnose")
            body = self._read_json()
            SafetyGuard.authorize_base(str(body.get("base_id", "BASE-A")), list(principal.base_ids))
            self._send_json(200, app.agent.diagnose(body), trace_id)
            return
        if method == "POST" and path == "/api/v1/workorders":
            SafetyGuard.authorize(principal.role, "workorder:create")
            body = self._read_json()
            title = str(body.get("title", "")).strip()
            idempotency_key = str(body.get("idempotency_key", "")).strip()
            if not 2 <= len(title) <= 160:
                raise ValueError("title长度必须为2～160个字符")
            if not 8 <= len(idempotency_key) <= 128:
                raise ValueError("idempotency_key长度必须为8～128个字符")
            diagnosis = app.repository.get_diagnosis(str(body.get("diagnosis_id", "")))
            if not diagnosis:
                raise KeyError(body.get("diagnosis_id", ""))
            SafetyGuard.authorize_base(diagnosis["base_id"], list(principal.base_ids))
            order, replay = app.repository.create_work_order(
                diagnosis, title, str(body.get("assignee", "")).strip()[:64],
                [str(item)[:100] for item in body.get("required_parts", [])], idempotency_key, principal.user_id,
            )
            order["idempotent_replay"] = replay
            self._send_json(200 if replay else 201, order, trace_id)
            return
        transition_match = re.fullmatch(r"/api/v1/workorders/([A-Za-z0-9-]+)/transitions", path)
        if method == "POST" and transition_match:
            body = self._read_json()
            target = str(body.get("target", ""))
            permission = "workorder:approve" if target in {"APPROVED", "COMPLETED"} else "workorder:assign" if target == "ASSIGNED" else "workorder:execute" if target in {"IN_PROGRESS", "PENDING_REVIEW"} else "workorder:create"
            SafetyGuard.authorize(principal.role, permission)
            reason = str(body.get("reason", "")).strip()
            if not 2 <= len(reason) <= 500:
                raise ValueError("reason长度必须为2～500个字符")
            order = app.repository.transition(transition_match.group(1), target, int(body.get("expected_version", 0)), principal.user_id, reason)
            self._send_json(200, order, trace_id)
            return
        if path.startswith("/api/"):
            self._send_json(404, {"error": {"code": "NOT_FOUND", "message": "接口不存在", "trace_id": trace_id}}, trace_id)
            return
        if method == "GET":
            self._serve_static(path, trace_id)
            return
        self._send_json(404, {"error": {"code": "NOT_FOUND", "message": "资源不存在", "trace_id": trace_id}}, trace_id)

    def _read_json(self) -> dict:
        """限制请求体并解析 JSON 对象，防止无限读取和数组绕过字段校验。"""
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("Content-Length必须为整数") from exc
        if length < 0 or length > self.MAX_BODY:
            raise PayloadTooLarge("请求体不能超过1MiB")
        raw = self.rfile.read(length)
        if not raw:
            raise ValueError("请求体不能为空")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("请求体必须为UTF-8 JSON") from exc
        if not isinstance(data, dict):
            raise ValueError("JSON根节点必须为对象")
        return data

    def _serve_static(self, path: str, trace_id: str) -> None:
        """将路径限制在 Web 根目录，阻止 ../ 和绝对路径穿越。"""
        relative = "index.html" if path in {"", "/"} else path.lstrip("/")
        target = (WEB_ROOT / relative).resolve()
        try:
            target.relative_to(WEB_ROOT.resolve())
        except ValueError as exc:
            raise PermissionError("禁止访问Web根目录之外的文件") from exc
        if not target.is_file():
            raise KeyError(path)
        content = target.read_bytes()
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix in {".html", ".js", ".css"}:
            content_type += "; charset=utf-8"
        self.send_response(200)
        self._common_headers(trace_id, content_type, len(content))
        self.end_headers()
        self.wfile.write(content)

    def _send_json(self, status: int, payload: dict, trace_id: str) -> None:
        """统一 JSON 编码和 Content-Length，确保 HTTP/1.1 连接可复用。"""
        content = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self._common_headers(trace_id, "application/json; charset=utf-8", len(content))
        self.end_headers()
        self.wfile.write(content)

    def _common_headers(self, trace_id: str, content_type: str, length: int) -> None:
        """设置基础安全响应头；前端使用内联样式但不允许内联脚本。"""
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Request-Id", trace_id)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'")


def create_server(host: str = "127.0.0.1", port: int = 8000, application: Application | None = None) -> IndustrialHTTPServer:
    """工厂函数便于测试注入临时数据库，生产入口无需了解内部装配。"""
    return IndustrialHTTPServer((host, port), application or Application())
