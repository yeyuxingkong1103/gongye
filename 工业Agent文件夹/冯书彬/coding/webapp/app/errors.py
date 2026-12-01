"""统一业务异常类型，供各 Service 抛出、由 ApiRouter 转成 JSON 响应。"""


class ApiError(Exception):
    """可预期的业务错误。

    属性:
        code: 稳定错误码（前端据此提示）。
        message: 面向用户的中文说明。
        status: HTTP 状态码。
    """

    def __init__(self, code, message, status=400):
        """初始化业务异常。"""
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status

    def to_dict(self):
        """序列化为统一错误响应体。"""
        return {"ok": False, "error": {"code": self.code, "message": self.message}}
