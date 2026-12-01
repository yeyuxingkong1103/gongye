"""MCP 工具封装：契约、注册中心、路由、JSON-RPC Server 与对比评测。"""

from .comparison import MCPComparator
from .registry import MCPRegistry
from .router import ToolRouter
from .server import MCPServer

__all__ = ["MCPComparator", "MCPRegistry", "ToolRouter", "MCPServer"]
