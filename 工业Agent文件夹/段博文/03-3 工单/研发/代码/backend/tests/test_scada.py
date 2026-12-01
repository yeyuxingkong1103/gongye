"""03-3 SCADA 工具测试：正常 MOCK、故障降级、关闭采集。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.tools.scada import get_scada


def test_mock_snapshot_marked():
    snapshot = get_scada().fetch_snapshot_sync("EQ-PORT-CRANE-03", "normal")
    assert snapshot["data_status"] == "MOCK"
    assert snapshot["points"]
    assert any(alarm["code"] == "ERR04" for alarm in snapshot["alarms"])
    assert all(point["data_status"] == "MOCK" for point in snapshot["points"])


def test_fault_mode_fallback():
    snapshot = get_scada().fetch_snapshot_sync("EQ-PORT-CRANE-03", "fault")
    assert snapshot["data_status"] == "FALLBACK"
    assert snapshot["degraded"] is True
    assert snapshot["timed_out"] is True
    assert all(point["quality"] == "STALE" for point in snapshot["points"])


def test_off_mode_unavailable():
    snapshot = get_scada().fetch_snapshot_sync("EQ-PORT-CRANE-03", "off")
    assert snapshot["data_status"] == "UNAVAILABLE"
    assert snapshot["points"] == []
    assert snapshot["degraded"] is True


def test_threshold_flags():
    result = run_diagnosis = None  # noqa: F841  提示：阈值标注在节点中完成
    points = get_scada().fetch_snapshot_sync("EQ-PORT-CRANE-03", "normal")["points"]
    temp = next(p for p in points if p["xid"] == "DP_INVERTER_01_TEMP")
    assert temp["value"] == 82.0
    assert temp["warning_threshold"] == 75.0
