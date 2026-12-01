# -*- coding: utf-8 -*-
"""运行环境常量与工单04/03 复用桥。

为什么复用而不是重写
--------------------
工单05 的要求是「把已上线系统接入可观测体系、发现 Badcase、建立评测与门禁」，
不是重写 Agent。因此：

* **工单04**（生产部署版）作为运行时底座：`Orchestrator.diagnose()` 提供真实的
  检索→图谱→SCADA→LLM→安全→工单 链路与 `trace_id`；`runtime.observability`
  提供 OTel GenAI 语义的 span 存储；`runtime.audit` 提供脱敏。
* **工单03** 的模块通过 04 的 `env.load_ticket03()` 以逻辑名 `_ticket03` 只读加载
  （检索、知识图谱、安全规则、缺陷检测函数），本工单不改 03/04 任何一行代码。
* 04 的产物（`runtime/observability.sqlite`、`deploy/configs/*.json`）以**只读**
  方式引用；05 自己的产物写入 `output/`、`data/`、`runtime/`（05 独立目录）。

口径
----
* `GRADE_SIM` / `GRADE_RULE`：本机无 GPU、无外部 LLM，生成与判定用「等价实现+可复核规则」，
  报告中一律显式标注，不冒充真实模型推理结果；
* `RUN_ID` 写入全部产物，便于「一次请求 → 最终响应」追溯。
"""
from __future__ import annotations

import os
import shutil
import sys
import uuid
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# 1. 路径
# ---------------------------------------------------------------------------
SRC_DIR = os.path.dirname(os.path.abspath(__file__))          # .../deliverables/src/runtime
PACKAGE_ROOT = os.path.dirname(SRC_DIR)                       # .../deliverables/src
PROJECT_ROOT = os.path.dirname(PACKAGE_ROOT)                  # .../deliverables
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "output")
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
CONFIG_DIR = os.path.join(PROJECT_ROOT, "configs")
DOCS_DIR = os.path.join(PROJECT_ROOT, "docs")
CI_DIR = os.path.join(PROJECT_ROOT, "ci")
DASHBOARD_DIR = os.path.join(PROJECT_ROOT, "dashboard")
RUNTIME_DIR = os.environ.get("AGENT05_RUNTIME_DIR") or os.path.join(PROJECT_ROOT, "runtime")

WORKSPACE = os.path.normpath(os.path.join(PROJECT_ROOT, "..", ".."))   # .../工单
TICKET01_ROOT = os.path.join(WORKSPACE, "工单01", "deliverables")
TICKET02_ROOT = os.path.join(WORKSPACE, "工单02", "deliverables")
TICKET03_ROOT = os.path.join(WORKSPACE, "工单03", "deliverables")
TICKET03_IMPL = os.path.join(TICKET03_ROOT, "06_工单03_智能化实现")
TICKET03_SRC = os.path.join(TICKET03_IMPL, "src")
TICKET04_ROOT = os.path.join(WORKSPACE, "工单04", "deliverables")
TICKET04_RUNTIME = os.path.join(TICKET04_ROOT, "runtime")

# 工单02 原始 Golden Test Set（100 条，本工单在其上复用并扩充）
GOLDEN_02 = os.path.join(TICKET02_ROOT, "05_MVP最小闭环", "golden_test_set.jsonl")
# 工单03 知识图谱（只读，校验检索结果与图谱根因是否一致）
KG_GRAPH_JSON = os.path.join(TICKET03_IMPL, "output", "03_1_knowledge", "kg", "graph.json")
# 工单03 缺陷检测/安全规则实现（只读复用）
T03_SAFETY_MODULE = os.path.join(TICKET03_SRC, "agent_03", "safety.py")

# ---------------------------------------------------------------------------
# 2. 运行参数
# ---------------------------------------------------------------------------
RUN_ID = os.environ.get("RUN_ID") or ("run05-" + uuid.uuid4().hex[:10])
GRADE_SIM = "SIM"
GRADE_RULE = "RULE"

DATA_STATUS_LIVE = "LIVE"
DATA_STATUS_MOCK = "MOCK"
DATA_STATUS_UNAVAILABLE = "UNAVAILABLE"


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds")


def ensure_dirs(*extra: str) -> None:
    for d in [OUTPUT_DIR, DATA_DIR, RUNTIME_DIR] + list(extra):
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)


def out_dir(name: str) -> str:
    """产物目录：output/05_1_monitor 等（自动创建）。"""
    d = os.path.join(OUTPUT_DIR, name)
    ensure_dirs(d)
    return d


def workspace_available() -> dict:
    """工单02/03/04 是否可用（缺任何一项都如实上报，不伪造结果）。"""
    return {
        "ticket02_golden": os.path.exists(GOLDEN_02),
        "ticket03_src": os.path.isdir(TICKET03_SRC),
        "ticket03_kg": os.path.exists(KG_GRAPH_JSON),
        "ticket04_src": os.path.isdir(os.path.join(TICKET04_ROOT, "src")),
        "ticket04_runtime": os.path.isdir(TICKET04_RUNTIME),
    }


# ---------------------------------------------------------------------------
# 3. 工单04 运行时接入（只读复用 04 的 Orchestrator / OTel 存储）
# ---------------------------------------------------------------------------
# 命名冲突的工程处理（必须说清楚）
# ---------------------------------
# 04 与本工单的顶层包都叫 `src`。若把 04 目录 append 到 sys.path，`import src.runtime`
# 会解析到 05 自己，04 内部 `from ..runtime import env` 就会拿到 05 的 env → 行为错乱。
# 因此这里用「顶层包别名」：把 04 的 `src` 目录注册为顶层包 `t04`，并把它下面所有
# 子包（api/inference/integration/pipeline/runtime/verify）同样注册为 `t04.xxx`，
# 相对导入因此可以正常解析，而**不改 04 一行代码**。
_T04_ALIAS = "t04"
_T04_SUBS = ("api", "inference", "integration", "pipeline", "runtime", "verify", "tests")
_CACHE = {"ready": False, "modules": {}, "fingerprint": {}}


def _register_t04() -> None:
    import types
    if _T04_ALIAS in sys.modules:
        return
    pkg_src = os.path.join(TICKET04_ROOT, "src")
    pkg = types.ModuleType(_T04_ALIAS)
    pkg.__path__ = [pkg_src]
    pkg.__package__ = _T04_ALIAS
    pkg.__file__ = os.path.join(pkg_src, "__init__.py")
    sys.modules[_T04_ALIAS] = pkg
    for sub in _T04_SUBS:
        sub_dir = os.path.join(pkg_src, sub)
        if not os.path.isdir(sub_dir):
            continue
        m = types.ModuleType("%s.%s" % (_T04_ALIAS, sub))
        m.__path__ = [sub_dir]
        m.__package__ = "%s.%s" % (_T04_ALIAS, sub)
        m.__file__ = os.path.join(sub_dir, "__init__.py")
        sys.modules[m.__name__] = m


def load_ticket04() -> dict:
    """加载 04 的编排器（真实诊断链路）与可观测层（OTel span 存储）。"""
    if _CACHE["ready"]:
        return _CACHE["fingerprint"]
    if not os.path.isdir(os.path.join(TICKET04_ROOT, "src")):
        raise RuntimeError("工单04 源码不可用：%s" % TICKET04_ROOT)
    sys.setrecursionlimit(20000)   # 05 自身只用标准递归，留足余量（不改 04/03 任何代码）
    _register_t04()
    import importlib
    mods = {}
    for name in ("runtime.env", "runtime.observability", "pipeline.service"):
        mod = importlib.import_module("%s.%s" % (_T04_ALIAS, name))
        mods[name] = getattr(mod, "__file__", "")
    _CACHE["modules"] = {k: sys.modules["%s.%s" % (_T04_ALIAS, k)] for k in mods}
    _CACHE["fingerprint"] = mods
    _CACHE["ready"] = True
    return _CACHE["fingerprint"]


def t04(name: str):
    """取 04 的模块对象：t04('pipeline.service') / t04('runtime.observability')。"""
    load_ticket04()
    return sys.modules["%s.%s" % (_T04_ALIAS, name)]


def load_ticket03():
    """通过 04 的 env 以只读方式加载 03 的模块（逻辑名 `_ticket03`）。"""
    return t04("runtime.env").load_ticket03()


def ticket03():
    load_ticket03()
    return sys.modules["_ticket03"]
