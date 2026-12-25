import asyncio
import json
import os
from contextlib import asynccontextmanager

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from common import ROOT, ROUTES, TOOLS, commands, env, write


@asynccontextmanager
async def connect(site):
    cmd, *args = commands()[site]
    params = StdioServerParameters(command=cmd, args=args, env=env())
    with open(os.devnull, "w") as err:
        async with (
            stdio_client(params, errlog=err) as streams,
            ClientSession(*streams) as session,
        ):
            async with asyncio.timeout(18):
                await session.initialize()
                specs = {t.name: t for t in (await session.list_tools()).tools}
            yield session, specs


async def catalog(site):
    async with connect(site) as (_, specs):
        print(site, list(specs), flush=True)
        if set(TOOLS[site]) != set(specs):
            raise ValueError("Tool inventory changed, review the allowlist")
        return {
            name: specs[orig].model_dump(mode="json", exclude_none=True)
            for name, (key, orig) in ROUTES.items()
            if key == site
        }


async def refresh():
    data = {}
    for batch in await asyncio.gather(*(catalog(s) for s in TOOLS)):
        data.update(batch)
    write(ROOT / "catalog.json", json.dumps(data, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    asyncio.run(refresh())
