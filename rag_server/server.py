"""Server MCP di ricerca: espone la ricerca semantica nel ricettario come tool."""

import json
import logging
from collections.abc import Callable
from typing import Annotated

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from assistant.config import ConfigError
from lab_server.validation import ItalianValidationErrors
from rag.corpus import CHAPTERS
from rag.embedder import EmbeddingError
from rag.index import CollectionMissing, QdrantUnavailable
from rag.ricerca import EsitoRicerca, Ricercatore, SearchError
from rag.servizi import CollectionMismatch

logger = logging.getLogger("rag_server")

TOOL_MAX_TOP_K = 5
TOOL_DEFAULT_TOP_K = 3
TOOL_MAX_TESTO = 1000
CAPITOLI_URI = "ricettario://capitoli"
MSG_COLLEZIONE_ASSENTE = (
    "La collezione ricette non esiste: va eseguita l'ingestion (python -m rag.ingest)."
)


def tronca(testo: str, massimo: int = TOOL_MAX_TESTO) -> str:
    """Taglia a fine parola entro `massimo` caratteri, aggiungendo … se ha tagliato."""
    if len(testo) <= massimo:
        return testo
    taglio = testo[: massimo + 1]
    if not taglio[-1].isspace():
        # il carattere dopo il limite non è uno spazio: l'ultima parola è incompleta
        taglio = taglio.rsplit(None, 1)[0] if any(c.isspace() for c in taglio) else taglio[:massimo]
    return taglio.rstrip() + "…"


def risultato_json(query: str, esito: EsitoRicerca, nota: str) -> str:
    passaggi = [
        {
            "id": r.id_passaggio,
            "ricetta": r.numero,
            "titolo": r.titolo,
            "capitolo": r.capitolo,
            "posizione": f"{r.posizione + 1}/{r.n_chunk}",
            "score": round(r.score, 3),
            "testo": tronca(r.testo),
        }
        for r in esito.risultati
    ]
    return json.dumps(
        {"modalita": "base", "query_usate": [query], "passaggi": passaggi, "nota": nota},
        ensure_ascii=False,
    )


def create_server(get_ricercatore: Callable[[], Ricercatore]) -> FastMCP:
    mcp = FastMCP("Ricerca nel ricettario", middleware=[ItalianValidationErrors()])

    @mcp.tool
    def search_documents(
        query: Annotated[str, Field(description="Poche parole chiave della domanda, es. 'farina gnocchi di patate'.")],
        top_k: Annotated[int, Field(description=f"Numero di passaggi da restituire (1-{TOOL_MAX_TOP_K}).")] = TOOL_DEFAULT_TOP_K,
        capitolo: Annotated[str | None, Field(description="Nome di un capitolo del ricettario, solo se l'utente lo indica.")] = None,
    ) -> str:
        """Cerca passaggi nel ricettario «La scienza in cucina» di Pellegrino Artusi.

        Usalo per domande su ricette, ingredienti, dosi, procedimenti e cucina del ricettario.
        Restituisce un JSON con i passaggi più simili alla query; ognuno ha un campo "id"
        (es. 89.1), il titolo, il capitolo e il testo.
        Rispondi solo con le informazioni dei passaggi e cita l'id tra parentesi quadre dopo
        ogni informazione, esattamente come compare (es. [89.1]).
        Se i passaggi non rispondono alla domanda, dillo chiaramente e non citare nulla.
        Il parametro capitolo (facoltativo) limita la ricerca a un capitolo; se il capitolo
        non esiste, l'errore elenca i valori validi.
        """
        ricerca = f"[ricerca] query=«{query}» top_k={top_k} capitolo={capitolo or '-'}"
        try:
            if top_k < 1:
                raise ValueError("top_k deve essere almeno 1.")
            nota = ""
            if top_k > TOOL_MAX_TOP_K:
                nota = f"top_k ridotto da {top_k} a {TOOL_MAX_TOP_K} (massimo consentito)."
                top_k = TOOL_MAX_TOP_K
            esito = get_ricercatore().cerca(query, top_k, capitolo or None)
        except CollectionMissing:
            logger.debug("%s → errore: %s", ricerca, MSG_COLLEZIONE_ASSENTE)
            raise ToolError(MSG_COLLEZIONE_ASSENTE) from None
        except (
            SearchError, CollectionMismatch, QdrantUnavailable,
            EmbeddingError, ConfigError, ValueError,
        ) as error:
            logger.debug("%s → errore: %s", ricerca, error)
            raise ToolError(str(error)) from None
        ids = ", ".join(r.id_passaggio for r in esito.risultati)
        logger.debug("%s → %d passaggi: %s (esito ok)", ricerca, len(esito.risultati), ids)
        return risultato_json(query, esito, nota)

    @mcp.resource(CAPITOLI_URI, name="capitoli", mime_type="application/json",
                  description="Nomi dei capitoli del ricettario: valori validi del parametro capitolo.")
    def capitoli() -> str:
        return json.dumps([nome for _, nome in CHAPTERS], ensure_ascii=False)

    return mcp
