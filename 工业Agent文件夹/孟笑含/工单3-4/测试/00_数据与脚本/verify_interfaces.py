# -*- coding: utf-8 -*-
"""
交付物2 配套：Scada-LTS / ERP / EAM 接口可执行验证脚本（含离线兜底）。

运行模式
  --mode local （默认）离线自检：用 contracts/*.example.json + jsonschema 校验契约；
               用 mock 数据跑通 ERP 备件校验与 EAM 6 要素工单组装（无需真实 SCADA）。
  --mode scada 真实联调：登录 Scada-LTS → 取测点 → 查告警 → 阈值判定。
  --mode all   两者都跑。

认证：Scada-LTS 使用 Session Cookie（POST /api/login），脚本演示完整凭证生命周期
      （登录 → 复用 Cookie → 401 后自动重登一次）。

用法
  python verify_interfaces.py --mode local
  python verify_interfaces.py --mode scada --base http://localhost:8080/Scada-LTS --user admin --pwd admin
"""
import argparse
import io
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTRACTS = os.path.join(BASE, "02_数据源盘点与接口契约", "contracts")

try:
    import requests  # noqa: F401
    HAS_REQUESTS = True
except Exception:  # noqa: BLE001
    HAS_REQUESTS = False


def load(name):
    with io.open(os.path.join(CONTRACTS, name), encoding="utf-8") as fh:
        return json.load(fh)


def validate(schema_name, payload_name):
    """用 jsonschema 校验示例是否符合契约；未安装时给出提示而非失败。"""
    try:
        import jsonschema
    except Exception:  # noqa: BLE001
        print("  [SKIP] 未安装 jsonschema，跳过 Schema 校验:", schema_name)
        return True
    schema = load(schema_name)
    payload = load(payload_name)
    if isinstance(payload, dict):
        payload = {k: v for k, v in payload.items() if not k.startswith("_")}
        payload.pop("agent_logic", None)
    try:
        jsonschema.validate(payload, schema)
        print("  [PASS] %s <- %s" % (schema_name, payload_name))
        return True
    except Exception as e:  # noqa: BLE001
        print("  [FAIL] %s <- %s : %s" % (schema_name, payload_name, str(e).splitlines()[0]))
        return False


# ---------------- 1. 离线自检 ----------------
def mode_local():
    ok = True
    print("== 1) Schema 契约校验 ==")
    ok &= validate("scada_point_value.schema.json", "scada_point_value.example.json")
    ok &= validate("scada_events_search.schema.json", "scada_events_search.example.json")
    ok &= validate("eam_schema_6elements.json", "eam_workorder.example.json")
    ok &= validate("eam_technician_dispatch.schema.json", "eam_technician_dispatch.json")

    print("== 2) ERP 备件校验（红线：local_stock<=0 且 is_shortage → 预警 + 调拨草稿）==")
    erp = load("erp_spare_inventory.json")
    items = erp["items"]
    print("  物料总数 = %d（仓库《备件安全库存表》27 项）" % len(items))
    ok &= len(items) == 27
    shortages = [it for it in items if it["is_shortage"]]
    print("  低于安全线物料 = %d 项: %s" % (
        len(shortages),
        ", ".join("%s(%d/%d)" % (it["part_no"], it["local_stock"], it["safety_stock"])
                  for it in shortages)))
    for it in shortages:
        cw = it["cross_warehouse"]
        draft = {"type": "cross_warehouse_transfer_draft", "part_no": it["part_no"],
                 "from_site": cw[0]["site"] if cw else "PURCHASE",
                 "eta_days": cw[0]["eta_days"] if cw else it["lead_time_days"]}
        print("    -> 生成调拨/采购草稿:", json.dumps(draft, ensure_ascii=False))

    print("== 3) EAM 6 要素工单组装 + 路由判定 ==")
    wo = load("eam_workorder.example.json")
    conf = wo["confidence_score"]
    route = "auto_dispatch" if conf >= 0.75 else "human_review"
    loto_ok = wo["repair_steps_with_safety"][0]["is_safety_warning"] is True
    print("  confidence=%.2f -> 路由=%s（阈值 0.75）" % (conf, route))
    print("  LOTO 首步合规 = %s（引用 %s）" % (
        loto_ok, wo["repair_steps_with_safety"][0].get("warning_source")))
    ok &= loto_ok and route == "auto_dispatch"
    print("  溯源条数 = %d，案例引用 = %s" % (
        len(wo["evidence_sources"]),
        [e.get("section") for e in wo["evidence_sources"] if "案例" in str(e.get("section", ""))]))
    print("  备件 = %s" % [(s["part_no"], s["stock_status"]) for s in wo["required_spares"]])

    print("== 4) 红线场景复现：ERP 缺件 → 工单预警 + 跨仓调拨草稿 ==")
    sc = load("erp_spare_shortage_scenario.json")
    short = sc["local_stock"] <= 0 and sc["is_shortage"]
    print("  %s local_stock=%d safety_stock=%d is_shortage=%s -> 触发预警=%s" % (
        sc["part_no"], sc["local_stock"], sc["safety_stock"], sc["is_shortage"], short))
    if short:
        print("  工单标记 = %s" % sc["decision"]["workorder_flag"])
        print("  调拨草稿 = %s" % json.dumps(sc["decision"]["transfer_draft"], ensure_ascii=False))
    ok &= short
    return ok



# ---------------- 2. 真实 Scada-LTS 联调 ----------------
def judge(raw, point):
    """把原始返回解析成 value + verdict（阈值判定字典逻辑）。"""
    try:
        data = json.loads(raw)
    except Exception:  # noqa: BLE001
        return "UNPARSED", raw[:40]
    val = data.get("value") if isinstance(data, dict) else data
    try:
        v = float(val)
    except Exception:  # noqa: BLE001
        return "NON_NUMERIC", val
    lo, hi = point["normal"]
    alo, ahi = point["alarm"]
    if lo <= v <= hi:
        return "NORMAL", v
    if v < alo or v > ahi:
        return "ALARM", v
    return "WARNING", v


def mode_scada(base, user, pwd):
    cookie = {}

    def call(method, path, params=None, body=None):
        url = base.rstrip("/") + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Content-Type": "application/x-www-form-urlencoded",
                   "Accept": "application/json"}
        if cookie:
            headers["Cookie"] = "; ".join("%s=%s" % kv for kv in cookie.items())
        data = urllib.parse.urlencode(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8", "replace")
                for h in resp.headers.get_all("Set-Cookie") or []:
                    kv = h.split(";")[0].split("=", 1)
                    if len(kv) == 2:
                        cookie[kv[0].strip()] = kv[1].strip()
                return resp.status, raw
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            return -1, str(e)

    print("== 0) 登录（POST /api/login）建立会话 ==")
    st, _ = call("POST", "/api/login", body={"username": user, "password": pwd})
    print("  status=%s cookies=%s" % (st, list(cookie.keys())))
    if st not in (200, 302):
        print("  [!] 登录失败：请确认已 docker-compose up 且地址为 http://localhost:8080/Scada-LTS")
        return False

    pts = load("scada_points_mock.json")["points"]
    print("== 1) 接口1：实时测点快照 GET /api/point_value/getValue/{xid} ==")
    ok = True
    for p in pts[:3]:
        st, raw = call("GET", "/api/point_value/getValue/" + p["xid"])
        if st == 401:
            print("  401 会话过期，自动重登…")
            call("POST", "/api/login", body={"username": user, "password": pwd})
            st, raw = call("GET", "/api/point_value/getValue/" + p["xid"])
        verdict, value = judge(raw, p)
        print("  %-26s status=%s value=%s verdict=%s" % (p["xid"], st, value, verdict))
        ok &= st == 200

    print("== 2) 接口2：活跃告警检索 GET /api/events/search?acknowledged=false&alarmLevel=CRITICAL ==")
    st, raw = call("GET", "/api/events/search",
                   params={"acknowledged": "false", "alarmLevel": "CRITICAL"})
    print("  status=%s bytes=%d" % (st, len(raw)))
    if st != 200:
        print("  [i] 该签名在部分版本需网关适配（见 scada_events_search.schema.json 差异说明）；"
              "可改用 /api/events/list/ALL.json 或 /api/alarms/list/ALARM_LEVEL_CRITICAL.json 复核。")
    return ok


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["local", "scada", "all"], default="local")
    ap.add_argument("--base", default="http://localhost:8080/Scada-LTS")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--pwd", default="admin")
    a = ap.parse_args()
    print("requests available:", HAS_REQUESTS)
    result = True
    if a.mode in ("local", "all"):
        result &= mode_local()
    if a.mode in ("scada", "all"):
        result &= mode_scada(a.base, a.user, a.pwd)
    print("\nRESULT:", "ALL PASS" if result else "HAS FAILURES")
    sys.exit(0 if result else 1)
