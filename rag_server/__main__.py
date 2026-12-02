"""Avvio del server MCP di ricerca in stdio: python -m rag_server."""

import logging
import os
import sys
from collections.abc import Callable, Mapping

from rag.config import RagSettings, load_rag_settings
from rag.index import ChunkIndex
from rag.embedder import LMStudioEmbedder
from rag.ricerca import Ricercatore
from rag.servizi import build_services
from rag_server.server import create_server


def make_factory(
    env: Mapping[str, str],
    build: Callable[[RagSettings], tuple[LMStudioEmbedder, ChunkIndex]] = build_services,
) -> Callable[[], Ricercatore]:
    """Costruisce il ricercatore alla prima chiamata riuscita e lo riusa; gli errori non restano in cache."""
    cache: list[Ricercatore] = []

    def get() -> Ricercatore:
        if not cache:
            settings = load_rag_settings(env)
            embedder, index = build(settings)
            cache.append(
                Ricercatore(embedder, index, settings.prefix_documento, settings.prefix_domanda)
            )
        return cache[0]

    return get


def main() -> None:
    # Lo stderr è quello dell'agente: in UTF-8 come i suoi log (con cp1252 «» e → diventerebbero illeggibili)
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    debug = os.environ.get("LOG_LEVEL", "").strip().upper() == "DEBUG"
    # Con stdio lo stdout è riservato al protocollo: i log vanno su stderr
    logging.basicConfig(level=logging.DEBUG if debug else logging.WARNING, stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    create_server(make_factory(os.environ)).run(show_banner=False)


if __name__ == "__main__":
    main()
