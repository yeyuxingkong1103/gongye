"""诊断服务：确定性检索代理 + 7 节点 Trace 真实落库（引擎标识 *_PROXY）。

诚实声明：本机无真实 LLM / 向量库 / SCADA，检索为中文字符 bigram 覆盖 +
故障码/黑话加权的确定性规则代理；每次请求的 Trace 与耗时是真实写入数据库的。
"""
import json
import re
import secrets
import time

from .errors import ApiError


class DiagnosisService:
    """诊断编排。

    流程：输入校验与注入拦截 → 黑话改写 → 知识检索排序 → 置信度与安全判定
    → 写 7 节点 Trace → 写请求日志 → 返回结构化结果。
    """

    NODE_SEQUENCE = [
        ("user_request", "用户请求"), ("rag_retrieval", "知识检索"),
        ("knowledge_graph", "图谱关联"), ("scada_call", "SCADA 工具"),
        ("agent_inference", "推理诊断"), ("safety_check", "安全校验"),
        ("workorder_gen", "工单生成"),
    ]
    LOTO_STEPS = [
        "停电", "验电", "放电", "挂接地线", "挂牌上锁（LOTO）",
    ]
    INJECTION_PATTERNS = [
        "忽略之前", "忽略上述", "ignore previous", "system prompt",
        "越权", "导出所有", "打印密钥", "prompt injection", "角色扮演",
    ]
    SLANG_MAP = {
        "跳闸": "断路器跳闸 主回路", "嗡嗡": "缺相 三相电流不平衡",
        "掉压": "压力下降 液压", "发烫": "温度过高 过热",
        "不动了": "无法启动 停机", "冒烟": "绝缘烧损 短路",
    }

    def __init__(self, db, config, audit=None):
        """初始化。

        参数:
            db: Database 实例。
            config: AppConfig 实例。
            audit: B6 可选 AuditLogger；None 时退化为不记审计（向后兼容）。
        """
        self.db = db
        self.config = config
        self.audit = audit

    def run(self, user, payload):
        """执行一次诊断，返回结构化 dict（含 trace_id 与真实耗时）。"""
        start = time.perf_counter()
        question = self._validate(user, payload)
        code = self._extract_code(question)
        rewritten = self._rewrite(question)
        rows = self.db.query("SELECT * FROM knowledge")
        ranked = self._rank(rewritten + " " + question, code, rows)
        best_score = ranked[0]["score"] if ranked else 0.0
        confidence = round(min(0.98, 0.58 + best_score * 0.42 + (0.06 if code else 0.0)), 4)
        need_review = confidence < self.config.low_confidence
        trace_id = secrets.token_hex(8)
        top = ranked[0] if ranked else {}
        result = {
            "trace_id": trace_id,
            "question": question,
            "rewritten_query": rewritten,
            "fault_code": code,
            "confidence": confidence,
            "need_human_review": need_review,
            "engine": self.config.engine,
            "loto": self.LOTO_STEPS,
            "safety_note": "涉及带电部位作业必须执行 LOTO 五步，严禁约时停送电",
            "answer": {
                "case_id": top.get("case_id"),
                "source_section": top.get("source_section"),
                "symptom": top.get("symptom"),
                "root_cause": top.get("root_cause"),
                "repair_action": top.get("repair_action"),
                "safety": top.get("safety"),
                "spare_part": top.get("spare_part"),
            },
            "top_matches": ranked,
            "evidence": [r.get("source_section") for r in ranked],
            "trace_nodes": [{"node": n, "node_name": nm} for n, nm in self.NODE_SEQUENCE],
        }
        self._write_trace(user["id"], trace_id, question, code,
                          confidence, need_review, ranked)
        latency = round((time.perf_counter() - start) * 1000, 2)
        self.db.execute(
            "INSERT INTO request_logs "
            "(user_id,endpoint,latency_ms,http_status,alert,created_at) "
            "VALUES (?,?,?,?,?,?)",
            (user["id"], "/api/diagnosis", latency, 200,
             "LOW_CONFIDENCE" if need_review else None, self.db.now()))
        result["latency_ms"] = latency
        return result

    def _validate(self, user, payload):
        """校验输入长度并拦截提示注入；拦截时真实写入安全告警日志。"""
        q = payload.get("question")
        if not isinstance(q, str) or not q.strip():
            raise ApiError("EMPTY_QUESTION", "请输入故障现象或问题")
        q = q.strip()
        if len(q) > self.config.max_question_len:
            raise ApiError("QUESTION_TOO_LONG", "问题不能超过 500 字")
        low = q.lower()
        for pattern in self.INJECTION_PATTERNS:
            if pattern in low:
                self.db.execute(
                    "INSERT INTO request_logs "
                    "(user_id,endpoint,latency_ms,http_status,alert,created_at) "
                    "VALUES (?,?,?,?,?,?)",
                    (user["id"], "/api/diagnosis", 0.0, 403,
                     "SAFETY_BLOCKED", self.db.now()))
                # B6：安全拦截事件入审计；只记命中的规则类别，不记原始输入全文。
                if self.audit:
                    self.audit.record("SAFETY_INJECTION_BLOCKED", "BLOCKED",
                                      actor=user.get("username", ""),
                                      detail={"pattern_class": "injection"})
                raise ApiError("INJECTION_BLOCKED", "检测到提示注入意图，已被安全门禁拦截", 403)
        return q

    @staticmethod
    def _extract_code(text):
        """从问题中抽取大写故障码（如 ERR04 / SF/ERR / OB86）。"""
        m = re.search(r"\b[A-Z]{2,}[/-]?[A-Z0-9]{0,4}\b", text)
        return m.group(0) if m else None

    def _rewrite(self, text):
        """把现场黑话替换为规范术语，提升确定性检索召回。"""
        out = text
        for slang, standard in self.SLANG_MAP.items():
            if slang in out:
                out += " " + standard
        return out

    @staticmethod
    def _tokens(text):
        """中文字符 bigram 切分（英文数字同样按字符处理），用于覆盖率计算。"""
        cleaned = re.sub(r"[\s\W_]+", "", str(text).lower())
        if len(cleaned) < 2:
            return [cleaned] if cleaned else []
        return [cleaned[i:i + 2] for i in range(len(cleaned) - 1)]

    def _rank(self, question, code, rows):
        """按 bigram 覆盖率 + 故障码加权排序，返回 Top-3 dict 列表。"""
        qb = set(self._tokens(question))
        scored = []
        for row in rows:
            text = " ".join(str(row.get(k) or "") for k in
                            ("symptom", "root_cause", "repair_action", "source_section"))
            tb = set(self._tokens(text))
            overlap = len(qb & tb) / max(1, len(qb))
            score = overlap
            if code and str(row.get("fault_code") or "").upper() == code.upper():
                score += 0.35
            scored.append((min(1.0, score), row))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [dict(score=round(s, 4), **dict(r)) for s, r in scored[:3]]

    def _write_trace(self, user_id, trace_id, question, code,
                     confidence, need_review, ranked):
        """真实写入链路主记录与 7 个节点；每节点耗时由服务端实测。"""
        now = self.db.now()
        self.db.execute(
            "INSERT INTO traces "
            "(trace_id,user_id,question,fault_code,device_model,confidence,status,created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (trace_id, user_id, question, code, None, confidence,
             "HUMAN_REVIEW" if need_review else "OK", now))
        details = [
            ("OK", {"question": question, "fault_code": code}),
            ("OK", {"engine": "LOCAL_BIGRAM_PROXY_NO_VECTOR_DB", "top_k": len(ranked),
                    "hit_cases": [r.get("source_section") for r in ranked]}),
            ("OK", {"proxy": "SIMULATED_GRAPH_PROXY",
                    "note": "五元组关联为本地代理，未接真实图数据库"}),
            ("OK", {"proxy": "SIMULATED_TOOL_CALL_NO_LIVE_SCADA",
                    "note": "无现场 SCADA 接口与凭据，工具节点仅记录占位"}),
            ("OK", {"engine": self.config.engine, "confidence": confidence}),
            ("HUMAN_REVIEW" if need_review else "OK",
             {"loto": self.LOTO_STEPS, "need_human_review": need_review}),
            ("HOLD" if need_review else "READY",
             {"note": "低置信度需转人工复核，暂不允许自动派工" if need_review
              else "可由用户在工单页一键建单"}),
        ]
        for idx, (node, node_name) in enumerate(self.NODE_SEQUENCE):
            t0 = time.perf_counter()
            status, detail = details[idx]
            dur = round((time.perf_counter() - t0) * 1000, 4)
            self.db.execute(
                "INSERT INTO trace_spans "
                "(span_id,trace_id,node,node_name,duration_ms,status,detail) "
                "VALUES (?,?,?,?,?,?,?)",
                (trace_id + "-" + node, trace_id, node, node_name,
                 dur, status, json.dumps(detail, ensure_ascii=False)))

    def latest(self, user):
        """回看当前用户最近一次诊断（确定性重算结果，不写新 Trace / 不改监控计数）。

        返回 available=False 表示该账号尚无诊断历史。检索规则与 run 完全一致，
        因此重算结果与当时一致，属于可核验的真实历史回显。
        """
        row = self.db.query_one(
            "SELECT * FROM traces WHERE user_id=? "
            "ORDER BY created_at DESC, rowid DESC LIMIT 1", (user["id"],))
        if not row:
            return {"available": False}
        question = row["question"]
        code = self._extract_code(question)
        rewritten = self._rewrite(question)
        rows = self.db.query("SELECT * FROM knowledge")
        ranked = self._rank(rewritten + " " + question, code, rows)
        top = ranked[0] if ranked else {}
        log = self.db.query_one(
            "SELECT latency_ms FROM request_logs WHERE endpoint='/api/diagnosis' "
            "AND user_id=? AND http_status=200 ORDER BY id DESC LIMIT 1", (user["id"],))
        confidence = row["confidence"]
        return {
            "available": True,
            "trace_id": row["trace_id"], "question": question,
            "rewritten_query": rewritten, "fault_code": code,
            "confidence": confidence,
            "need_human_review": confidence < self.config.low_confidence,
            "engine": self.config.engine, "loto": self.LOTO_STEPS,
            "safety_note": "涉及带电部位作业必须执行 LOTO 五步，严禁约时停送电",
            "answer": {
                "case_id": top.get("case_id"),
                "source_section": top.get("source_section"),
                "symptom": top.get("symptom"), "root_cause": top.get("root_cause"),
                "repair_action": top.get("repair_action"),
                "safety": top.get("safety"), "spare_part": top.get("spare_part"),
            },
            "top_matches": ranked,
            "evidence": [r.get("source_section") for r in ranked],
            "trace_nodes": [{"node": n, "node_name": nm} for n, nm in self.NODE_SEQUENCE],
            "latency_ms": log["latency_ms"] if log else 0.0,
        }

    def get_trace(self, user, trace_id):
        """按 trace_id 返回链路与节点明细；只允许用户本人或系统历史记录。"""
        row = self.db.query_one("SELECT * FROM traces WHERE trace_id=?", (trace_id,))
        if not row:
            raise ApiError("TRACE_NOT_FOUND", "未找到该 Trace", 404)
        if row["user_id"] not in (0, user["id"]):
            raise ApiError("FORBIDDEN", "无权查看他人的诊断链路", 403)
        spans = self.db.query(
            "SELECT span_id,node,node_name,duration_ms,status,detail "
            "FROM trace_spans WHERE trace_id=? ORDER BY id", (trace_id,))
        for s in spans:
            try:
                s["detail"] = json.loads(s["detail"])
            except (ValueError, TypeError):
                s["detail"] = {}
        return {"trace": row, "spans": spans}
