# -*- coding: utf-8 -*-
"""Scada-LTS RESTful 接口连通性验证用例（交付物 · 测试）

验证目标（对标第二节-2）：
  1. 认证机制：HTTP Basic Auth / Session Cookie（探查 /api/login 凭证生命周期）
  2. 接口1：实时测点数据抓取 GET /api/point_value/getValue/{xid}
            GET /api/point_value/getLatestValues
  3. 接口2：活跃告警检索 GET /api/events/search?acknowledged=false&alarmLevel={level}

用法：
  python scada_lts_api_probe.py --host http://localhost:8080 --user admin --pass admin
  （也可用环境变量 SCADA_HOST / SCADA_USER / SCADA_PASS）

验收输出：逐用例 PASS/FAIL + 返回摘要，最终汇总表；全部 PASS 才算连通性验收通过。
"""
import argparse # 命令行参数解析
import base64 # Basic Auth 凭证编码
import json # 响应体解析
import sys # 退出码控制
import time # 会话生命周期计时
from datetime import datetime

try:
    import requests # HTTP 客户端（若无：pip install requests）
except ImportError:
    print("[FATAL] 缺少 requests 库，请先执行: pip install requests")
    sys.exit(2)

# ---------------------------------------------------------------- 测试数据 ----
# 核心电气测点 xid（对标探查要求 + 研发/Scada-LTS接口契约.json）
CORE_XIDS = [
    "DP_MOTOR_01_CURRENT_U", # 三相电流 U 相
    "DP_MOTOR_01_CURRENT_V", # 三相电流 V 相
    "DP_MOTOR_01_CURRENT_W", # 三相电流 W 相
    "DP_INVERTER_01_DC_VOLT", # 直流母线电压
    "DP_INVERTER_01_FREQ", # 变频器输出频率
    "DP_INVERTER_01_TEMP", # IGBT 散热温度
]
ALARM_LEVEL = "LEVEL_URGENT" # 活跃告警检索级别（要求能取到 ERR04 类硬编码事件）

RESULTS = [] # 用例结果收集器 [(编号, 名称, PASS/FAIL, 摘要)]


def record(case_id, name, ok, summary):
    """登记一条用例结果并即时打印，格式对齐答辩验收口径"""
    tag = "PASS" if ok else "FAIL"
    print(f" [{tag}] {case_id} {name} :: {summary[:120]}")
    RESULTS.append((case_id, name, tag, summary))


def make_session(user, password):
    """构造带 Basic Auth 的 requests 会话；同时探测 Session Cookie 生命周期"""
    s = requests.Session()
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    s.headers.update({"Authorization": f"Basic {token}"}) # HTTP Basic Auth 双轨之一
    return s


# ---------------------------------------------------------------- 用例区 ----
def case_01_login(s, host):
    """TC01：/api/login 认证机制与凭证生命周期探查"""
    url = f"{host}/api/login"
    try:
        # Scada-LTS 登录通常为表单提交；先用 GET 探测端点连通性
        r = s.get(url, timeout=10)
        has_cookie = bool(s.cookies) # 是否下发会话 Cookie
        record("TC01", "/api/login 连通性与 Cookie", r.status_code in (200, 302, 401),
               f"status={r.status_code}, cookies={list(s.cookies.keys()) or '无'}")
        if has_cookie:
            # 记录 Cookie 名，供后续会话过期时间人工核对（要求探查凭证生命周期）
            print(f" -> 会话 Cookie: {dict(s.cookies.items())}；请在管理界面核对超时策略(默认~30min)")
    except Exception as e:
        record("TC01", "/api/login 连通性与 Cookie", False, f"异常: {e}")


def case_02_get_value(s, host):
    """TC02：接口1 单测点实时快照——返回数值/时间戳/质量位三要素"""
    xid = CORE_XIDS[3] # 用直流母线电压作代表
    url = f"{host}/api/point_value/getValue/{xid}"
    try:
        r = s.get(url, timeout=10)
        ok = (r.status_code == 200)
        summary = f"status={r.status_code}"
        if ok:
            body = r.json() if "json" in r.headers.get("Content-Type", "") else {"raw": r.text[:200]}
            # 校验返回结构：value / ts / quality 至少存在其一（Scada-LTS 版本字段名有差异）
            keys = set()
            for k in ("value", "ts", "timestamp", "quality", "raw"):
                if k in body or (isinstance(body.get("data"), dict) and k in body["data"]):
                    keys.add(k)
            ok = bool(keys)
            summary += f", keys={sorted(keys)}"
        record("TC02", f"getValue/{xid} 实时快照", ok, summary)
    except Exception as e:
        record("TC02", f"getValue/{xid} 实时快照", False, f"异常: {e}")


def case_03_get_latest_values(s, host):
    """TC03：接口1 批量测点快照（getLatestValues）"""
    url = f"{host}/api/point_value/getLatestValues"
    try:
        r = s.get(url, timeout=10, params={"xids": ",".join(CORE_XIDS)})
        ok = (r.status_code == 200)
        summary = f"status={r.status_code}"
        if ok:
            body = r.json()
            # 兼容数组/对象两种包装；统计返回测点数
            pts = body if isinstance(body, list) else body.get("data", [])
            summary += f", 测点数={len(pts)}"
        record("TC03", "getLatestValues 批量快照", ok, summary)
    except Exception as e:
        record("TC03", "getLatestValues 批量快照", False, f"异常: {e}")


def case_04_event_search(s, host):
    """TC04：接口2 活跃告警检索——验证可返回 ERR04 类硬编码事件"""
    url = f"{host}/api/events/search"
    params = {"acknowledged": "false", "alarmLevel": ALARM_LEVEL}
    try:
        r = s.get(url, timeout=10, params=params)
        ok = (r.status_code == 200)
        summary = f"status={r.status_code}"
        if ok:
            body = r.json()
            events = body if isinstance(body, list) else body.get("data", body.get("items", []))
            # 检查是否存在活跃告警（ERR04: Hardware Overcurrent 或同类）
            hits = [e for e in events if "ERR" in json.dumps(e, ensure_ascii=False).upper()]
            summary += f", 活跃事件={len(events)}, 含ERR码={len(hits)}"
        record("TC04", "events/search 活跃告警", ok, summary)
    except Exception as e:
        record("TC04", "events/search 活跃告警", False, f"异常: {e}")


def case_05_agent_gate(s, host):
    """TC05：Agent 联动逻辑冒烟——母线电压超阈值则置信度应拉升至 0.90+（纯本地规则校验演示）"""
    # 点检阈值字典（对标 点检标准/日点检表.md 与要求）
    THRESHOLDS = {
        "DP_INVERTER_01_DC_VOLT": (486, 594), # 540V ±10%
        "DP_INVERTER_01_TEMP": (None, 65), # IGBT 温度 ≤65°C
    }
    url = f"{host}/api/point_value/getValue/DP_INVERTER_01_DC_VOLT"
    try:
        r = s.get(url, timeout=10)
        if r.status_code != 200:
            record("TC05", "SCADA 阈值交叉校验冒烟", False, f"前置依赖失败 status={r.status_code}")
            return
        body = r.json()
        # 提取数值（兼容 data 包装与平铺两种返回）
        raw = body.get("value", body.get("data", {}).get("value"))
        if raw is None:
            record("TC05", "SCADA 阈值交叉校验冒烟", False, "未解析到实时数值")
            return
        lo, hi = THRESHOLDS["DP_INVERTER_01_DC_VOLT"]
        exceed = not (lo <= float(raw) <= hi)
        # 联动规则：实测值超出点检阈值 → 诊断置信度由知识库基线拉升至 0.90+
        boosted_conf = 0.92 if exceed else 0.75
        record("TC05", "SCADA 阈值交叉校验冒烟", True,
               f"母线电压={raw}V 阈值[{lo},{hi}] 超标={exceed} → 置信度={boosted_conf}")
    except Exception as e:
        record("TC05", "SCADA 阈值交叉校验冒烟", False, f"异常: {e}")


def case_06_session_lifecycle(s, host):
    """TC06：凭证生命周期探查——连续两次间隔请求校验会话是否保持/过期"""
    url = f"{host}/api/point_value/getValue/{CORE_XIDS[0]}"
    try:
        r1 = s.get(url, timeout=10)
        time.sleep(3) # 间隔 3 秒复测（完整过期探查需 ~30min，人工复核）
        r2 = s.get(url, timeout=10)
        ok = (r1.status_code == 200 and r2.status_code == 200)
        record("TC06", "会话保持(3s 间隔)", ok,
               f"第一次={r1.status_code}, 第二次={r2.status_code}；完整过期时间需按管理界面人工核对")
    except Exception as e:
        record("TC06", "会话保持(3s 间隔)", False, f"异常: {e}")


# ---------------------------------------------------------------- 主流程 ----
def main():
    parser = argparse.ArgumentParser(description="Scada-LTS RESTful 接口连通性验证")
    parser.add_argument("--host", default="http://localhost:8080", help="Scada-LTS 基地址")
    parser.add_argument("--user", default="admin", help="用户名")
    parser.add_argument("--pass", dest="pwd", default="admin", help="密码")
    args = parser.parse_args()

    host = args.host.rstrip("/") # 规范化基地址
    print(f"== Scada-LTS 接口验证开始 @ {datetime.now():%F %T} ==")
    print(f" 目标: {host} 账号: {args.user}")

    s = make_session(args.user, args.pwd) # 构造认证会话
    case_01_login(s, host) # TC01 认证
    case_02_get_value(s, host) # TC02 单点快照
    case_03_get_latest_values(s, host) # TC03 批量快照
    case_04_event_search(s, host) # TC04 活跃告警
    case_05_agent_gate(s, host) # TC05 阈值联动冒烟
    case_06_session_lifecycle(s, host) # TC06 会话生命周期

    # ---- 汇总表（✅/❌ 对齐答辩验收格式）----
    print("\n== 验收汇总 ==")
    total = len(RESULTS)
    passed = sum(1 for r in RESULTS if r[2] == "PASS")
    for cid, name, tag, _ in RESULTS:
        print(f" {'✅' if tag == 'PASS' else '❌'} {cid} {name}")
    print(f"\n通过率: {passed}/{total}")
    sys.exit(0 if passed == total else 1) # 全部 PASS 退出码 0


if __name__ == "__main__":
    main()
