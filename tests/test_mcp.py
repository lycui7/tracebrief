import asyncio
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from tracebrief.evidence import example


def test_stdio_round_trip():
    async def run():
        server = StdioServerParameters(command=sys.executable, args=["-m", "tracebrief.server"])
        async with (
            stdio_client(server) as (reader, writer),
            ClientSession(reader, writer) as session,
        ):
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert {t.name for t in tools} == {"inspect_delivery", "read_runbook"}
            assert all(t.annotations.readOnlyHint for t in tools)
            result = await session.call_tool(
                "inspect_delivery", {"trace": example("retry").model_dump()}
            )
            assert not result.isError
            assert result.structuredContent["references"]["RB-01"] == [1, 2]
            card = await session.call_tool("read_runbook", {"card": "RB-01"})
            assert not card.isError and "idempotency" in card.content[0].text
            assert (await session.call_tool("read_runbook", {"card": "RB-99"})).isError

    asyncio.run(asyncio.wait_for(run(), timeout=30))
