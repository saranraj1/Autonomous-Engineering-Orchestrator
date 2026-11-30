"""Model Context Protocol (MCP) stdio bridge exposing AEO control-plane tools."""

from src.mcp_bridge.server import AeoMcpServer, serve_mcp_stdio

__all__ = ["AeoMcpServer", "serve_mcp_stdio"]
