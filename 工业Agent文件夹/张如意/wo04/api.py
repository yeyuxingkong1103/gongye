"""工单04 API：私有化部署、推理加速、多端交付与上线验收。"""
import sys
from pathlib import Path

_DELIVERY = Path(__file__).resolve().parent.parent
_WO04_SRC = Path(__file__).resolve().parent / "src"
sys.path.insert(0, str(_DELIVERY))
sys.path.insert(0, str(_WO04_SRC))

from fastapi import APIRouter, Request

try:
    from wo04.src.analysis import build_all
except ImportError:  # 平台把 wo04/src 作为顶层 src 包加载时的兜底
    from src.analysis import build_all  # type: ignore

META = {
    "id": "wo04",
    "track": "deployment",
    "title": "工单04 · 工业设备故障智能诊断Agent私有化部署、推理加速与多端交付",
    "work_order": "工单04：【部署真实上线型】工业设备故障智能诊断Agent私有化部署、推理加速与多端交付.pdf",
    "opening": "模型选型矩阵+中心边缘路由+FP16/FP8/INT4方案、8服务Docker Compose静态校验、三区网络拓扑、多端单文件前端、本地实测压测框架与CI/CD灰度回滚",
    "samples": [
        {"q": "72B/DeepSeek/GLM怎么选？为什么不上外部API？", "expect": "四维打分矩阵+中心72B/边缘9B结论+数据不出内网红线"},
        {"q": "Docker编排了哪些服务？容器真的起来了吗？", "expect": "8服务+三网络；daemon未启动，配置已生成但未实测起容器"},
        {"q": "并发提升3.2倍达标了吗？", "expect": "未验证；本机无72B/vLLM基线，只给本地模拟实测数字并标口径"},
    ],
    "acceptance": [
        {"item": "模型选型四维矩阵与中心-边缘分配、FP16/FP8/INT4方案对比（标注未实测）", "method": "GET /api/wo04/matrix"},
        {"item": "8服务Docker Compose与各服务Dockerfile、一键脚本、静态校验产物", "method": "GET /api/wo04/docker"},
        {"item": "三区网络拓扑、SCADA白名单、HTTPS/Token、超时重试熔断、Webhook幂等、日志脱敏", "method": "GET /api/wo04/network"},
        {"item": "多端前端+压测实测数字+CI/CD灰度回滚（含Git章节）", "method": "GET /api/wo04/multiterminal、/loadtest、/cicd"},
    ],
}

router = APIRouter(prefix="/api/wo04", tags=["wo04"])
_CACHE: dict = {}


def _data() -> dict:
    if not _CACHE:
        _CACHE.update(build_all())
    return _CACHE


@router.get("/matrix")
def matrix():
    return _data()["model_selection"]


@router.get("/docker")
def docker():
    return _data()["docker"]


@router.get("/network")
def network():
    return _data()["network"]


@router.get("/multiterminal")
def multiterminal():
    return _data()["multiterminal"]


@router.get("/loadtest")
def loadtest():
    return _data()["loadtest"]


@router.get("/cicd")
def cicd():
    return _data()["cicd"]


@router.post("/webhook/eam")
async def eam_webhook(request: Request):
    """EAM 工单状态变更 Webhook：HMAC 验签 + event_id 幂等去重。"""
    raw = (await request.body()).decode("utf-8")
    headers = {k.lower(): v for k, v in request.headers.items()}
    try:
        from wo04.src.webhook import handle_eam_event
    except ImportError:  # 平台以 src 为顶层包加载时的兜底
        from src.webhook import handle_eam_event
    res = handle_eam_event(headers, raw)
    return res


@router.get("/webhook/demo")
def webhook_demo():
    """返回最近一次 Webhook 幂等演练结果（首次/重复/篡改签名/缺 event_id）。"""
    from wo04.src import webhook
    return webhook.demo()


@router.get("/analysis")
def analysis():
    return _data()


def chat_turn(query: str, session_id: str = "default") -> dict:
    d = _data()
    q = query.strip().lower()
    if any(k in q for k in ("选型", "72b", "deepseek", "glm", "模型", "边缘")):
        m = d["model_selection"]["model_selection_matrix"]
        answer = (f"{m['conclusion']} 注：所有评分为设计评估值/未实测；"
                  "DeepSeek 官方 API 属外部服务，生产数据禁止外发。")
        data = {"matrix": m["rows"], "routing": d["model_selection"]["center_edge_routing"]}
    elif any(k in q for k in ("量化", "fp8", "int4", "fp16", "显存")):
        quant = d["model_selection"]["quantization"]
        answer = ("FP16/FP8/INT4 三方案对比已交付：" + quant["recommendation"]
                  + "。所有显存/Token速度/TTFT 均为设计值/未实测；本机 RTX4060 8GB 无法加载 72B，"
                    "量化后 ERR04/ERR02/KM1/QF2 与 LOTO 红线保真校验未实测，不得认定通过。")
        data = quant
    elif any(k in q for k in ("docker", "容器", "compose", "服务", "脚本")):
        c = d["docker"]["docker_check"]
        answer = (f"Compose 编排 {c['validation']['service_count']} 个服务（FastAPI/LangGraph/chromadb/neo4j/"
                  f"redis/mysql/nginx/vLLM），三区网络+持久化卷+健康检查已配置。{c['status']}。"
                  "一键启停/健康检查/备份恢复脚本已交付，未实测起容器。")
        data = c
    elif any(k in q for k in ("网络", "scada", "白名单", "脱敏", "token", "熔断", "webhook")):
        n = d["network"]
        answer = ("三区网络（Agent服务区/数据库区/业务系统接入区）+ SCADA 白名单 + HTTPS/TLS + "
                  "Token 签发/轮换/吊销 + 超时重试熔断 + Webhook 事件ID幂等 + 日志脱敏已配置；"
                  "红线：数据不出内网，未授权不调外部 API。无真实 SCADA/ERP/EAM 环境，全部标 MOCK/未实测。")
        data = {"zones": n["zones"], "masking_demo": n["masking_demo"]}
    elif any(k in q for k in ("多端", "前端", "手机", "pad", "离线", "弱网", "语音", "拍照")):
        mt = d["multiterminal"]
        answer = ("wo04/web/index.html 单文件响应式前端：PC/PAD/手机三档布局，含故障提报（语音/拍照按钮占位）、"
                  "工单追踪、备件查询、LOTO 安全警告、专家审核入口、权限隔离提示和 localStorage 弱网缓存；"
                  "引用主平台 /api/health 与 /api/meta。语音/拍照未接设备能力，未实测。")
        data = mt
    elif any(k in q for k in ("压测", "并发", "延迟", "3.2", "token速度", "耗时")):
        lt = d["loadtest"]
        r = lt["results"][0]
        answer = (f"本地小样本真实测量（100请求/并发10）：平均 {r['avg_latency_ms']}ms、p95 "
                  f"{r['p95_latency_ms']}ms、吞吐 {r['throughput_rps']} req/s、Token 速度 "
                  f"{r['token_speed_tok_s']} tok/s（模拟生成口径）。并发提升 3.2 倍："
                  f"{lt['target_3_2x']['status']}，{lt['target_3_2x']['reason']}。")
        data = {"results": lt["results"], "measurement_scope": lt["measurement_scope"]}
    elif any(k in q for k in ("ci", "cd", "灰度", "回滚", "git", "tag", "commit", "上线")):
        ci = d["cicd"]
        answer = ("分支映射 develop→测试 / release/*→预发 / main Tag→生产；镜像 Tag 绑定 Commit 前7位，"
                  "禁用 latest；灰度 5%→50%→100% 记录表、一键回滚演练模板、CHANGELOG 模板已交付。"
                  "CI 未真实执行、灰度指标未实测。")
        data = ci
    else:
        answer = ("我是工单04私有化部署助手，可回答：模型选型矩阵与中心-边缘路由、FP16/FP8/INT4量化方案、"
                  "8服务Docker编排与静态校验、三区网络与安全红线、多端前端、本地压测数字、CI/CD灰度回滚。"
                  "红线：数据不出内网，未授权不调外部 API；未实测项均已标注。")
        data = {"acceptance": META["acceptance"]}
    return {
        "answer": answer,
        "trace": {"module": "wo04", "source": "local_config_and_simulated_measurement", "session_id": session_id},
        "data": data,
    }
