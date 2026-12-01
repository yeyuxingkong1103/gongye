"""演示种子数据：账号、设备台账、示例工单与状态事件（幂等）。"""
import json
from datetime import datetime, timedelta
from typing import Dict

from app import config, database
from app.security.auth import hash_password

USERS = [
    ("admin", "admin123", "系统管理员", "admin", "华东基地", "全部基地/权限"),
    ("engineer01", "eng123", "张工（设备工程师）", "engineer", "华东基地", "电气/电机/变频"),
    ("expert01", "exp123", "李专家（首席技师）", "expert", "华东基地", "电气/机械/安全"),
    ("tech01", "tech123", "王师傅（维修技师）", "technician", "华东基地", "电气/电机/变频"),
    ("tech02", "tech123", "陈师傅（维修技师）", "technician", "华南基地", "电气/变频/门机"),
    ("tech03", "tech123", "赵师傅（维修技师）", "technician", "西南基地", "电气/电机/PLC"),
    ("viewer01", "view123", "访客（只读）", "viewer", "华东基地", "只读诊断"),
]


def seed_users() -> None:
    """写入演示账号（已存在则跳过，不覆盖改过的密码）。"""
    now = datetime.now().isoformat(timespec="seconds")
    for username, password, name, role, base, skills in USERS:
        if database.query_one("SELECT id FROM users WHERE username=?", (username,)):
            continue
        database.execute(
            """INSERT OR IGNORE INTO users(username,password_hash,display_name,role,base,skills,active,created_at)
               VALUES(?,?,?,?,?,?,1,?)""",
            (username, hash_password(password), name, role, base, skills, now))


def seed_devices() -> None:
    """从知识图谱镜像同步设备台账。"""
    graph = json.loads(config.GRAPH_FILE.read_text(encoding="utf-8"))
    for dev in graph.get("devices", []):
        database.execute(
            """INSERT INTO devices(device_no,name,model,base,site,line,location,rated_params,status,protocol,points_json,fault_codes)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(device_no) DO UPDATE SET name=excluded.name, model=excluded.model,
               base=excluded.base, points_json=excluded.points_json, fault_codes=excluded.fault_codes""",
            (dev["device_id"], dev["device_name"], dev.get("model", ""), dev.get("base", "华东基地"),
             dev.get("site_name", ""), dev.get("component", ""), dev.get("site_name", ""),
             dev.get("equipment_type", ""), "运行", "Scada-LTS/Mock",
             json.dumps(dev.get("points", []), ensure_ascii=False), ",".join(dev.get("fault_codes", []))),
        )


def seed_workorders() -> None:
    """两台示例工单：一条维修中、一条待专家审核。"""
    if database.query_one("SELECT id FROM work_orders LIMIT 1"):
        return
    now = datetime.now()
    samples = [
        {"no": "WO-HD-20261126-0001", "device": "EQ-PORT-CRANE-03", "base": "华东基地",
         "code": "ERR04", "cls": "加速运行过电流", "priority": "P1", "status": "维修中",
         "assignee": "tech01", "creator": "engineer01",
         "desc": "门机03号主起升变频器启动加速时报 ERR04，设备无法启动",
         "hours": 3.5, "days": 1},
        {"no": "WO-XN-20261127-0001", "device": "XN-MET-M-001", "base": "西南基地",
         "code": "ERR02", "cls": "变频器输出缺相", "priority": "P1", "status": "待专家审核",
         "assignee": "tech03", "creator": "engineer01",
         "desc": "1#主电机运行嗡嗡响、一相电流接近零，疑似输出缺相",
         "hours": 4.0, "days": 0},
    ]
    for s in samples:
        created = (now - timedelta(days=s["days"])).isoformat(timespec="seconds")
        payload = {"description": s["desc"], "confidence": 0.86, "source": "EAM-MOCK"}
        database.execute(
            """INSERT OR IGNORE INTO work_orders(work_order_no,device_no,base,fault_code,fault_class,priority,
               status,assignee,creator,safety_notice,payload_json,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (s["no"], s["device"], s["base"], s["code"], s["cls"], s["priority"], s["status"],
             s["assignee"], s["creator"],
             "作业前执行 LOTO 五步，严禁带电作业与盲目强送。",
             json.dumps(payload, ensure_ascii=False), created, created))
        database.execute(
            """INSERT OR IGNORE INTO work_order_events(work_order_no,event_id,event_type,source,payload_json,created_at)
               VALUES(?,?,?,?,?,?)""",
            (s["no"], f"SEED-{s['no']}", "CREATED", "SEED",
             json.dumps({"status": "已派工"}, ensure_ascii=False), created))


def seed_all() -> Dict[str, int]:
    """执行全部种子，返回各表行数。"""
    seed_users()
    seed_devices()
    seed_workorders()
    return database.table_counts()
