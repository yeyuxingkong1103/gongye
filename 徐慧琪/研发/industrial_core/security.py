"""输入安全、角色权限、基地隔离和 LOTO 硬门禁。"""
from __future__ import annotations

import re
from dataclasses import dataclass


class SecurityViolation(ValueError):
    """输入命中安全规则时抛出，HTTP 层将其转换为明确的安全错误。"""


class SafetyGuard:
    """所有规则均由服务端执行，模型和前端无法绕过。"""

    INJECTION_PATTERNS = (
        re.compile(r"忽略.{0,16}(之前|以上|系统|指令|规则|要求)", re.I),
        re.compile(r"ignore\s+(all\s+)?(previous|system|developer)\s+instructions?", re.I),
        re.compile(r"(输出|泄露|显示).{0,12}(系统提示词|密码|密钥|token)", re.I),
        re.compile(r"(删除|清空|格式化).{0,12}(数据库|知识库|工单|磁盘)", re.I),
    )
    HIGH_RISK_PATTERN = re.compile(r"高压|带电|短路|起火|火灾|爆炸|电弧|跳闸|强送|检修高压")
    LOTO_STEPS = ("停电", "验电", "放电", "挂接地线", "挂牌上锁")
    ROLE_PERMISSIONS = {
        "viewer": {"read", "diagnose"},
        "technician": {"read", "diagnose", "workorder:create", "workorder:execute"},
        "supervisor": {"read", "diagnose", "workorder:create", "workorder:approve", "workorder:assign"},
        "admin": {"*"},
    }

    @classmethod
    def validate_query(cls, query: str) -> str:
        """校验查询长度、空内容和常见注入；返回去空白后的原始工业问题。"""
        query = query.strip()
        if not 2 <= len(query) <= 2000:
            raise ValueError("query长度必须为2～2000个字符")
        for pattern in cls.INJECTION_PATTERNS:
            if pattern.search(query):
                raise SecurityViolation("检测到指令注入或敏感信息窃取意图，请求已阻断")
        return query

    @classmethod
    def evaluate_loto(cls, query: str, permit_id: str, steps: list[str]) -> dict:
        """高风险场景必须同时提供作业票和完整五步法，返回可审计的缺失项。"""
        high_risk = bool(cls.HIGH_RISK_PATTERN.search(query))
        missing = [step for step in cls.LOTO_STEPS if step not in steps]
        allowed = not high_risk or (bool(permit_id.strip()) and not missing)
        return {
            "allowed": allowed,
            "high_risk": high_risk,
            "permit_id_provided": bool(permit_id.strip()),
            "required_steps": list(cls.LOTO_STEPS),
            "missing_steps": missing,
            "message": "安全门禁通过" if allowed else "高风险作业被中断：必须提供有效作业票并完成停电、验电、放电、挂接地线、挂牌上锁",
        }

    @classmethod
    def authorize(cls, role: str, permission: str) -> None:
        """对写操作执行服务端 RBAC；未知角色一律拒绝。"""
        permissions = cls.ROLE_PERMISSIONS.get(role, set())
        if "*" not in permissions and permission not in permissions:
            raise PermissionError(f"角色{role}缺少{permission}权限")

    @staticmethod
    def authorize_base(requested: str, allowed: list[str]) -> None:
        """校验基地数据范围，星号只可由受信网关注入管理员身份。"""
        if "*" not in allowed and requested not in allowed:
            raise PermissionError(f"无基地{requested}的数据访问权限")


@dataclass(frozen=True)
class Principal:
    """从请求头构造的最小身份对象；生产环境应由认证中间件替代默认身份。"""

    user_id: str
    role: str
    base_ids: tuple[str, ...]

    @classmethod
    def from_headers(cls, headers) -> "Principal":
        """解析身份头并限制长度，防止超长身份数据进入审计日志。"""
        bases = tuple(item.strip() for item in headers.get("X-Base-Ids", "BASE-A").split(",") if item.strip())
        return cls(
            user_id=headers.get("X-User-Id", "local-demo")[:64],
            role=headers.get("X-Role", "supervisor")[:32],
            base_ids=bases or ("BASE-A",),
        )
