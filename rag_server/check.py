"""Verifica diretta del server, senza assistente e senza modello.

python -m rag_server.check                         → catalogo (tool con schema) e resource
python -m rag_server.check <tool> chiave=valore    → invoca il tool (ricerca reale) e stampa il JSON
"""

import asyncio
import json
import os
import sys

from dotenv import load_dotenv
from fastmcp import Client
from fastmcp.client.transports import StdioTransport


def parse_args(items: list[str]) -> dict[str, object]:
    arguments = {}
    for item in items:
        key, sep, raw = item.partition("=")
        if not sep or not key:
            raise SystemExit(f"Argomento non valido: '{item}'. Usa chiave=valore, es. top_k=3.")
        try:
            # 2.5 → numero, true → booleano; il resto resta testo
            arguments[key] = json.loads(raw)
        except json.JSONDecodeError:
            arguments[key] = raw
    return arguments


async def check(argv: list[str]) -> int:
    env = {**os.environ, "FASTMCP_LOG_LEVEL": os.environ.get("FASTMCP_LOG_LEVEL", "CRITICAL")}
    # Stesso avvio dell'assistente: il server parte come sottoprocesso e si parla in stdio
    transport = StdioTransport(sys.executable, ["-m", "rag_server"], env=env)
    async with Client(transport) as client:
        if not argv:
            for tool in await client.list_tools():
                print(f"{tool.name}: {tool.description}")
                print(json.dumps(tool.inputSchema, ensure_ascii=False, indent=2))
            for resource in await client.list_resources():
                print(f"resource {resource.uri}: {resource.name} ({resource.mimeType})")
            return 0
        result = await client.call_tool(argv[0], parse_args(argv[1:]), raise_on_error=False)
        text = "\n".join(block.text for block in result.content if block.type == "text")
        if result.is_error:
            print(f"ERRORE: {text}")
            return 1
        print(text)
        return 0


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    # Il server di ricerca legge EMBEDDING_MODEL, QDRANT_URL ecc. dall'ambiente: senza .env la chiamata fallisce
    load_dotenv()
    return asyncio.run(check(sys.argv[1:]))


if __name__ == "__main__":
    raise SystemExit(main())
