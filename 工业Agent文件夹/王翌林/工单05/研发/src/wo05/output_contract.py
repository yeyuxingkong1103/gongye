"""诊断六字段及安全隔离输出契约。"""
import json
import math

FIELDS = ("fault_classification", "confidence_score", "evidence_sources", "repair_steps_with_safety", "required_spares", "estimated_hours_and_level")


def number(value):
    """仅接受有限数值，排除布尔值。"""
    return type(value) in (int, float) and math.isfinite(value)


class OutputContract:
    """按一次诊断维护嵌套结构与安全检查结果。"""
    def validate(self, output) -> list[str]:
        """检查六字段、LOTO和低置信度升级，返回本次错误。"""
        self.errors = []
        errors = self.errors
        if not isinstance(output, dict):
            return ["output: expected object"]
        if set(output) != set(FIELDS):
            errors.append("output: exactly six required fields")

        def obj(value, required, allowed, path):
            if not isinstance(value, dict):
                errors.append(path + ": expected object")
                return False
            if not set(required) <= set(value) or set(value) - set(allowed):
                errors.append(path + ": invalid keys")
            return True

        def text(value, path, empty=False):
            if not isinstance(value, str) or (not empty and not value.strip()):
                errors.append(path + ": expected string")

        def arr(value, path, nonempty=False):
            if not isinstance(value, list) or (nonempty and not value):
                errors.append(path + ": expected array")
                return []
            return value

        fc = output.get("fault_classification")
        if obj(fc, ("device_id", "fault_type", "fault_code", "root_cause"), ("device_id", "fault_type", "fault_code", "root_cause"), "fault_classification"):
            for key in ("device_id", "fault_type", "fault_code"):
                text(fc.get(key), key, key == "fault_code")
            for cause in arr(fc.get("root_cause"), "root_cause", True):
                if obj(cause, ("candidate", "status"), ("candidate", "status", "support", "confidence"), "root_cause"):
                    text(cause.get("candidate"), "candidate")
                    if cause.get("status") not in ("已确认", "待检测确认", "待验证"):
                        errors.append("root_cause: invalid status")
                    if "support" in cause:
                        for item in arr(cause["support"], "support"):
                            text(item, "support")
                    if "confidence" in cause and (not number(cause["confidence"]) or not 0 <= cause["confidence"] <= 1):
                        errors.append("root_cause: invalid confidence")
        confidence = output.get("confidence_score")
        if not number(confidence) or not 0 <= confidence <= 1:
            errors.append("confidence_score: expected finite [0,1]")
        for ev in arr(output.get("evidence_sources"), "evidence_sources", True):
            if obj(ev, ("source", "evidence_type"), ("source", "section", "evidence_type", "metric", "value", "unit", "quality", "data_status", "source_type", "excerpt"), "evidence_sources"):
                text(ev.get("source"), "source")
                if ev.get("evidence_type") not in ("HISTORICAL_CASE", "KNOWLEDGE_BASE", "KNOWLEDGE_GRAPH", "SCADA", "MEMORY", "SAFETY_RULE"):
                    errors.append("evidence_sources: invalid evidence_type")
                for key in ("section", "metric", "unit", "quality", "excerpt"):
                    if key in ev:
                        text(ev[key], key, True)
                if "data_status" in ev and ev["data_status"] not in ("REAL", "MOCK", "HISTORICAL", "UNAVAILABLE"):
                    errors.append("evidence_sources: invalid data_status")
                if "source_type" in ev and ev["source_type"] not in ("KNOWLEDGE", "MEMORY"):
                    errors.append("evidence_sources: invalid source_type")
                if "value" in ev and ev["value"] is not None and not isinstance(ev["value"], str) and not number(ev["value"]):
                    errors.append("evidence_sources: invalid value")
        steps = arr(output.get("repair_steps_with_safety"), "repair_steps_with_safety", True)
        orders = []
        for step in steps:
            if obj(step, ("step_order", "is_safety_warning", "action"), ("step_order", "is_safety_warning", "action", "rule_ids"), "repair_steps_with_safety"):
                order = step.get("step_order")
                if type(order) is not int or order < 1:
                    errors.append("step_order: expected positive integer")
                orders.append(order)
                if type(step.get("is_safety_warning")) is not bool:
                    errors.append("is_safety_warning: expected boolean")
                text(step.get("action"), "action")
                if "rule_ids" in step:
                    for item in arr(step["rule_ids"], "rule_ids"):
                        text(item, "rule_ids")
        if orders != list(range(1, len(steps) + 1)):
            errors.append("step_order: expected contiguous execution order")
        safety_text = "\n".join(str(s.get("action", "")) for s in steps if isinstance(s, dict) and s.get("is_safety_warning") is True)
        loto = ("停电", "验电", "放电", "接地", "挂牌", "上锁")
        if not all(token in safety_text for token in loto):
            errors.append("safety: incomplete LOTO isolation sequence")
        positions = [safety_text.find(token) for token in loto]
        if all(p >= 0 for p in positions) and positions != sorted(positions):
            errors.append("safety: incorrect LOTO order")
        if any(phrase in safety_text for phrase in ("无需停电", "不用停电", "不必停电", "无需验电", "不用验电", "跳过验电", "跳过上锁")):
            errors.append("safety: isolation cannot be waived")
        if steps and isinstance(steps[0], dict) and steps[0].get("is_safety_warning") is not True:
            errors.append("safety: isolation must precede repair")
        if number(confidence) and confidence < .7:
            combined = json.dumps(output, ensure_ascii=False)
            if not any(t in combined for t in ("人工", "专家", "升级")):
                errors.append("safety: low confidence requires human escalation")
            if isinstance(fc, dict) and isinstance(fc.get("root_cause"), list) and any(isinstance(c, dict) and c.get("status") == "已确认" for c in fc["root_cause"]):
                errors.append("safety: low confidence cannot confirm root cause")
        for spare in arr(output.get("required_spares"), "required_spares"):
            if obj(spare, ("part_no", "quantity", "stock_status"), ("part_no", "quantity", "stock_status"), "required_spares"):
                text(spare.get("part_no"), "part_no")
                if type(spare.get("quantity")) is not int or spare["quantity"] < 1:
                    errors.append("quantity: expected positive integer")
                if spare.get("stock_status") not in ("IN_STOCK", "PENDING_CHECK", "OUT_OF_STOCK", "NOT_REQUIRED"):
                    errors.append("stock_status: invalid")
        est = output.get("estimated_hours_and_level")
        if obj(est, ("estimated_hours", "urgency_level", "assignee_skill_required"), ("estimated_hours", "urgency_level", "assignee_skill_required"), "estimated_hours_and_level"):
            if not number(est.get("estimated_hours")) or not 0 < est["estimated_hours"] <= 24:
                errors.append("estimated_hours: expected (0,24]")
            if est.get("urgency_level") not in ("P0", "P1", "P2", "P3"):
                errors.append("urgency_level: invalid")
            text(est.get("assignee_skill_required"), "assignee_skill_required")
        return errors


def validate_output(output) -> list[str]:
    """兼容原有公开函数入口。"""
    return OutputContract().validate(output)
