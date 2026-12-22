"""Drives the real server over MCP with the official client, on a copy of the sample sheet."""
import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main() -> None:
    sheet = Path(tempfile.mkdtemp()) / "contacts.csv"
    shutil.copy(Path(__file__).parent / "sample/contacts.csv", sheet)
    params = StdioServerParameters(command=sys.executable, args=["-m", "contacts_sheet_mcp"], env={"CONTACTS_CSV": str(sheet)})
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        print("tools:", ", ".join(t.name for t in (await s.list_tools()).tools), flush=True)
        new = {"name": "Dee Park", "email": "dee@example.com", "company": "Harbor Demo"}
        for tool, args in [
            ("search_contacts", {"query": "northwind"}),
            ("add_contact", new),
            ("add_contact", new),
            ("add_contact", {**new, "email": "eve@example.com", "name": "=1+1"}),
            ("search_contacts", {"query": "harbor"}),
        ]:
            await asyncio.sleep(float(sys.argv[1]) if len(sys.argv) > 1 else 0)
            print(f"\n> {tool} {json.dumps(args)}", flush=True)
            res = await s.call_tool(tool, args)
            text = res.content[0].text
            print(text if res.isError else json.dumps(json.loads(text), indent=1), flush=True)


asyncio.run(main())
