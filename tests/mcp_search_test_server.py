"""Server MCP di ricerca di prova: python -m tests.mcp_search_test_server."""

import json

from fastmcp import FastMCP

mcp = FastMCP("Ricerca di prova")


@mcp.tool
def search_documents(query: str, top_k: int = 3, capitolo: str | None = None) -> str:
    """Cerca nel ricettario (risposta fissa di prova)."""
    return json.dumps({"passaggi": [{"id": "89.1", "capitolo": "Brodi", "testo": "Testo di prova."}]})


if __name__ == "__main__":
    mcp.run(show_banner=False)
