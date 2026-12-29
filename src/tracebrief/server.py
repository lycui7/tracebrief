"""Read-only MCP adapter. Inference is never enabled through these tools."""

from dataclasses import asdict

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from .evidence import RUNBOOK, Trace
from .workflow import Brief, diagnose

server = FastMCP("TraceBrief")
read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)


@server.tool(annotations=read_only)
def inspect_delivery(trace: Trace) -> Brief:
    """Triage attempts for one webhook event. Supply only at_ms and result."""
    return diagnose(trace)


@server.tool(annotations=read_only)
def read_runbook(card: str) -> dict[str, str]:
    """Look up a cited runbook card such as RB-01."""
    if card not in RUNBOOK:
        raise ValueError("Unknown runbook card")
    return asdict(RUNBOOK[card])


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
