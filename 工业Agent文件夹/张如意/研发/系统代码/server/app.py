"""统一平台：自动扫描 woXX/api.py，挂载 META 与 router，提供 /chat 统一对话。
启动：python server/app.py  （端口 8000）"""
from __future__ import annotations
import asyncio
import functools
import importlib.util
import inspect
import sys
import threading
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

app = FastAPI(title="工业设备故障智能诊断与工单管理 Agent - 统一交付平台")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

MODULES: dict[str, dict] = {}
LOAD_ERRORS: list[dict] = []
# 全局重入锁：工单私有模块通过 sys.modules 裸名导入，必须串行化“激活+执行”，
# 否则并发请求会互相清除模块，出现 KeyError / 500（前端总览页已实际踩坑）。
_MODULE_LOCK = threading.RLock()


def _purge_workorder_modules():
    """清除 sys.modules 中属于任一工单私有 src/ 的裸模块。
    工单 api.py 多用 `from pipeline import ...` 这类裸名，若不清会在
    sys.modules 全局残留并被后续工单命中，导致跨工单覆盖（已实际踩坑）。"""
    src_roots = [p.resolve() for p in ROOT.glob("wo*/src")]
    for k in list(sys.modules):
        m = sys.modules.get(k)
        if m is None:
            continue
        f = getattr(m, "__file__", None)
        if not f:
            if k == "src" or k.startswith("src."):
                del sys.modules[k]
            continue
        try:
            fp = Path(f).resolve()
        except Exception:  # noqa: BLE001
            continue
        if any(fp == r or r in fp.parents for r in src_roots):
            del sys.modules[k]
    # 顶层 src 包也重建
    for k in [k for k in sys.modules if k == "src" or k.startswith("src.")]:
        del sys.modules[k]


def _load_module(d: Path):
    """加载工单 api.py；加载前清空其他工单的私有模块，避免同名覆盖。"""
    _purge_workorder_modules()
    pkg = types.ModuleType("src")
    pkg.__path__ = [str(d / "src")]
    sys.modules["src"] = pkg

    api_file = d / "api.py"
    spec = importlib.util.spec_from_file_location(f"wo_{d.name}", api_file)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def discover():
    MODULES.clear(); LOAD_ERRORS.clear()
    for d in sorted(ROOT.glob("wo*")):
        if not (d / "api.py").exists():
            continue
        try:
            mod = _load_module(d)
            meta = dict(mod.META)
            raw_chat = getattr(mod, "chat_turn", None)
            dirname = d.name

            def _make_wrapped(raw, dn):
                def _wrapped(*a, **kw):
                    if raw is None:
                        return None
                    with _MODULE_LOCK:
                        _activate_workorder(dn)
                        return raw(*a, **kw)
                return _wrapped
            wrapped = _make_wrapped(raw_chat, dirname)

            MODULES[meta["id"]] = {"meta": meta, "router": mod.router,
                                    "chat_turn": wrapped, "raw_chat_turn": raw_chat,
                                    "dir": dirname}
            _wrap_routes(mod.router, dirname)
            app.include_router(mod.router)
        except Exception as e:  # noqa: BLE001
            LOAD_ERRORS.append({"dir": d.name, "error": f"{type(e).__name__}: {e}"})
    # 不在结尾清理：chat_turn 运行期可能仍需 import 本工单私有模块。
    # 每个工单加载前的 _purge_workorder_modules 已保证发现阶段隔离。


def _activate_workorder(dirname: str):
    """chat/GET 前定向激活工单私有模块环境：清除其他工单 src 的裸模块，
    把本工单 src 置于 sys.path[0]。这样运行期延迟 import（如
    acceptance.py 内部 `from pipeline import ...`）能命中本工单文件。

    注意：调用方必须在 _MODULE_LOCK 内执行本函数及后续端点逻辑，
    否则并发请求会互相清除模块（KeyError 'golden' → 500）。"""
    with _MODULE_LOCK:
        target = (ROOT / dirname / "src").resolve()
        others = [p.resolve() for p in ROOT.glob("wo*/src") if p.resolve() != target]
        for k in list(sys.modules):
            m = sys.modules.get(k)
            if m is None:
                continue
            f = getattr(m, "__file__", None)
            if not f:
                continue
            try:
                fp = Path(f).resolve()
            except Exception:  # noqa: BLE001
                continue
            if any(fp == r or r in fp.parents for r in others):
                del sys.modules[k]
        sp = str(target)
        if sp in sys.path:
            sys.path.remove(sp)
        sys.path.insert(0, sp)


def _wrap_routes(router, dirname: str):
    """给工单 router 的每个端点加激活包装，保持原签名。
    chat_turn 之外，各工单 router 的 GET/POST 端点同样会在函数体内做
    延迟 import（如 `from pipeline import ...`），不激活会命中错误工单的
    同名裸模块（已实际踩坑：wo03-0 /acceptance 在服务进程内 500）。"""
    for route in router.routes:
        orig = route.endpoint
        if not callable(orig):
            continue

        @functools.wraps(orig)
        def wrapped(*args, __orig=orig, **kwargs):
            with _MODULE_LOCK:
                _activate_workorder(dirname)
                return __orig(*args, **kwargs)

        try:
            wrapped.__signature__ = inspect.signature(orig)
        except (TypeError, ValueError):
            pass
        route.endpoint = wrapped


class ChatReq(BaseModel):
    query: str
    session_id: str = "default"


# 模块级 discover() 已在本文件末尾完成加载；startup 不再重复执行，
# 否则第二次 purge+reload 会让部分工单的延迟 import 卡住。


@app.get("/api/health")
def health():
    return {"status": "ok", "work_orders": len(MODULES),
            "ids": sorted(MODULES), "load_errors": LOAD_ERRORS,
            "root": str(ROOT)}


@app.get("/api/meta")
def meta():
    return {"modules": [v["meta"] for v in MODULES.values()], "load_errors": LOAD_ERRORS}


@app.post("/api/{module_id}/chat")
def chat(module_id: str, req: ChatReq):
    m = MODULES.get(module_id)
    if not m:
        raise HTTPException(404, f"未找到模块 {module_id}")
    fn = m["chat_turn"]
    if not fn:
        raise HTTPException(501, f"模块 {module_id} 未实现 chat_turn")
    # 处理事件循环冲突：同步管线若内部用了 asyncio.run，丢到无 loop 线程
    def _run():
        return fn(req.query, req.session_id)
    try:
        asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=1) as ex:
            return ex.submit(_run).result()
    except RuntimeError:
        return _run()


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html")


@app.post("/api/reload")
def reload_modules():
    with _MODULE_LOCK:
        discover()
    return {"work_orders": len(MODULES), "load_errors": LOAD_ERRORS}


discover()  # 便于 import 时立即可用

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
