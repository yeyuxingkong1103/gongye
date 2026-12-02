"""工单04 部署交付测试：全部为真实断言，禁止 skip/xfail。

覆盖：META/路由契约、选型矩阵、量化方案、Docker 配置结构、网络拓扑、
多端前端、本地真实压测数字、CI/CD 文件、产物 JSON、chat_turn。
"""
import json
import sys
from pathlib import Path

ROOT_WO04 = Path(__file__).resolve().parents[1]
DELIVERY = ROOT_WO04.parent
sys.path.insert(0, str(DELIVERY))

from wo04 import api  # noqa: E402
from wo04.src import cicd, docker_config, loadtest, model_matrix, network  # noqa: E402
from wo04.src.analysis import build_all, multiterminal  # noqa: E402

DATA = build_all()


def test_meta_and_router_contract():
    m = api.META
    assert m["id"] == "wo04" and m["track"] == "deployment"
    assert len(m["samples"]) == 3 and len(m["acceptance"]) == 4
    assert api.router.prefix == "/api/wo04"
    paths = {r.path for r in api.router.routes}
    assert {"/api/wo04" + p for p in
            ("/matrix", "/docker", "/network", "/multiterminal", "/loadtest", "/cicd", "/analysis")} <= paths
    joined = " ".join(sys.path)
    assert str(DELIVERY) in joined and str(ROOT_WO04 / "src") in joined


def test_model_selection_matrix_four_dimensions():
    r = model_matrix.model_selection_matrix()
    assert {row["name"] for row in r["rows"]} == {
        "Qwen2.5-72B-Instruct", "DeepSeek-V3 (671B MoE 本地权重)", "GLM-4-9B"}
    for row in r["rows"]:
        assert set(row["scores"]) == {"accuracy", "latency", "token_cost", "privacy"}
        assert 0 < row["score_center_weighted"] <= 5
        assert row["data_status"] == "DESIGN_ONLY_NOT_MEASURED"
    assert "Qwen2.5-72B-Instruct" in r["conclusion"]
    assert "GLM-4-9B" in r["conclusion"]
    assert "外部" in r["conclusion"]


def test_quantization_and_center_edge_routing():
    q = model_matrix.quantization_schemes()
    assert [s["name"] for s in q["schemes"]] == ["FP16", "FP8", "INT4 (AWQ/GPTQ)"]
    assert all(s["measurement_status"] == "DESIGN_ONLY_NOT_MEASURED" for s in q["schemes"])
    assert q["schemes"][0]["vram_72b_gb_design"] > q["schemes"][2]["vram_72b_gb_design"]
    assert set(q["fidelity_gate"]["short_codes"]) == {"ERR04", "ERR02", "KM1", "QF2"}
    assert q["fidelity_gate"]["status"] == "未实测"
    r = model_matrix.center_edge_routing()
    assert any(t["route"] == "center" and "LOTO" in t["task"] for t in r["center_tasks"])
    assert any(t["route"] == "edge" for t in r["edge_tasks"])
    assert "0.75" in " ".join(t["task"] for t in r["center_tasks"])


def test_docker_compose_structure_and_honest_status():
    docker_config.generate_files()
    v = docker_config.validate_compose()
    expected = {"fastapi", "langgraph", "chromadb", "neo4j", "redis", "mysql", "nginx", "vllm"}
    assert v["service_count"] == 8 and set(v["services"]) == expected
    assert v["all_healthcheck"] is True
    assert v["network_count"] == 3 and set(v["networks"]) == {"agent-net", "db-net", "biz-net"}
    assert v["db_net_internal"] is True and v["volume_count"] >= 5
    assert v["no_latest_tag"] is True and v["secrets_not_inline"] is True
    assert v["yaml_valid"] is True
    check = docker_config.docker_check()
    assert check["containers_started"] is False
    if check["daemon_probe"]["running"]:
        assert "静态校验" in check["status"] and "未执行 compose up" in check["status"]
    else:
        assert "daemon未启动" in check["status"] and "未实测起容器" in check["status"]
    artifact = ROOT_WO04 / "data" / "artifacts" / "wo04_docker_check.json"
    assert json.loads(artifact.read_text(encoding="utf-8"))["status"] == check["status"]


def test_dockerfiles_scripts_and_nginx_exist():
    d = ROOT_WO04 / "docker"
    for name in ("Dockerfile.fastapi", "Dockerfile.langgraph", "Dockerfile.vllm",
                 "Dockerfile.frontend", "docker-compose.yml", "requirements.lock", ".env.example"):
        assert (d / name).is_file() and (d / name).stat().st_size > 0
    for name in ("healthcheck.sh", "start.sh", "stop.sh", "backup.sh", "restore.sh"):
        assert (d / "scripts" / name).is_file()
    conf = (d / "nginx" / "nginx.conf").read_text(encoding="utf-8")
    assert "proxy_pass http://agent_backend" in conf and "TLSv1.3" in conf


def test_network_topology_whitelist_and_masking():
    n = network.build_all()
    assert [z["name"] for z in n["zones"]] == ["Agent服务区", "数据库区", "业务系统接入区"]
    assert network.SCADA_WHITELIST["method_whitelist"] == ["GET"]
    assert n["scada_whitelist"]["data_status"] == "MOCK"
    assert n["resilience"]["SCADA"]["timeout_s"] == 5 and n["resilience"]["SCADA"]["retry"] == 2
    assert "SETNX" in n["webhook"]["dedup_key"] or "SETNX" in n["webhook"]["mechanism"]
    masked = network.mask_log("Bearer abcdefghijklmnop token=sk-123456 phone=13800138000")
    assert "abcdefghijklmnop" not in masked and "13800138000" not in masked
    assert "MASKED" in masked
    assert any("数据不出内网" in r for r in n["red_lines"])


def test_multiterminal_single_file_frontend():
    mt = multiterminal()
    p = Path(mt["file"])
    assert mt["exists"] and p.is_file()
    html = p.read_text(encoding="utf-8")
    for token in ("viewport", "@media(max-width:767px)", "/api/health", "/api/meta",
                  "localStorage", "LOTO", "语音输入", "拍照上传", "专家审核", "权限隔离"):
        assert token in html, token
    assert mt["responsive_breakpoints"][0]["device"] == "PC"
    assert "未实测" in mt["measurement_status"]


def test_loadtest_real_numbers_and_no_fabricated_speedup():
    r = loadtest.run_loadtest(concurrency=10, n=30)
    assert r["requests"] == 30 and r["concurrency"] == 10
    assert r["wall_seconds"] > 0 and r["throughput_rps"] > 0
    assert r["p50_latency_ms"] <= r["p95_latency_ms"] <= r["max_latency_ms"]
    assert r["output_tokens_total"] == 30 * 32 and r["token_speed_tok_s"] > 0
    payload = DATA["loadtest"]
    assert [x["concurrency"] for x in payload["results"]] == [10, 50, 100]
    assert "模拟" in payload["measurement_scope"]
    assert payload["target_3_2x"]["status"] == "未验证"
    assert "缺优化前基线" in payload["target_3_2x"]["reason"]


def test_cicd_workflow_canary_and_rollback_files():
    p = ROOT_WO04 / "ci" / "ci.yml"
    assert p.is_file()
    yml = p.read_text(encoding="utf-8")
    assert "${GITHUB_SHA::7}" in yml and "image_tag=${GITHUB_REF_NAME}-g" in yml
    assert "pytest delivery/wo04/tests" in yml and "needs: static-and-test" in yml
    c = cicd.build_all()
    assert "v1.0.0-g<commit前7位>" in c["image_tagging"]["pattern"]
    assert c["branch_env_mapping"]["develop"] == "测试环境"
    assert "main 上的 Tag v*" in c["branch_env_mapping"]
    assert [s["stage"] for s in c["canary_stages"]] == ["5%", "50%", "100%"]
    assert all("未实测" in s["status"] for s in c["canary_stages"])
    assert (ROOT_WO04 / "ci" / "rollback-drill.md").is_file()
    assert (ROOT_WO04 / "ci" / "CHANGELOG.template.md").is_file()


def test_artifacts_are_valid_json_and_chat_turn_honest():
    for name in ("wo04_analysis.json", "wo04_docker_check.json", "wo04_loadtest.json", "wo04_cicd.json"):
        p = ROOT_WO04 / "data" / "artifacts" / name
        assert p.is_file() and isinstance(json.loads(p.read_text(encoding="utf-8")), dict)
    a = api.chat_turn("并发提升3.2倍达标了吗？")
    assert "未验证" in a["answer"] and a["trace"]["module"] == "wo04"
    b = api.chat_turn("模型怎么选？")
    assert "Qwen2.5-72B" in b["answer"] and "未实测" in b["answer"]
    c = api.chat_turn("Docker服务起来了吗？")
    assert "未实测起容器" in c["answer"]
