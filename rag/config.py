"""Configurazione del RAG, letta solo da variabili d'ambiente."""

from collections.abc import Mapping
from dataclasses import dataclass

from assistant.config import ConfigError


@dataclass(frozen=True)
class RagSettings:
    base_url: str
    timeout: float
    embedding_model: str
    qdrant_url: str = "http://127.0.0.1:6333"
    collection: str = "ricette"
    corpus_file: str = "data/artusi.txt"
    chunk_size: int = 1200
    chunk_overlap: int = 200
    embedding_batch: int = 32
    prefix_documento: str = "search_document: "
    prefix_domanda: str = "search_query: "
    titolo_nel_testo: bool = False


def _get(env: Mapping[str, str], name: str, default: str | None = None) -> str:
    value = env.get(name, "").strip()
    if value:
        return value
    if default is None:
        raise ConfigError(f"Variabile {name} mancante: impostala nel file .env.")
    return default


def _prefix(env: Mapping[str, str], name: str, default: str) -> str:
    # Presente ma vuota = nessun prefisso; assente = predefinito. Il valore non si accorcia.
    value = env.get(name)
    return default if value is None else value


def _number(env: Mapping[str, str], name: str, default: str, cast, minimum, kind: str):
    raw = _get(env, name, default)
    try:
        value = cast(raw)
    except ValueError:
        raise ConfigError(f"{name} non valida: '{raw}' non è {kind}.") from None
    if value < minimum:
        raise ConfigError(f"{name} non valida: {raw} (minimo {minimum}).")
    return value


def load_rag_settings(env: Mapping[str, str]) -> RagSettings:
    base_url = _get(env, "LMSTUDIO_BASE_URL")
    model = _get(env, "EMBEDDING_MODEL")

    timeout = _number(env, "LMSTUDIO_TIMEOUT", "120", float, 0, "un numero")
    if timeout <= 0:
        raise ConfigError(f"LMSTUDIO_TIMEOUT non valida: {timeout} (deve essere maggiore di 0).")

    qdrant_url = _get(env, "QDRANT_URL", "http://127.0.0.1:6333").rstrip("/")
    collection = _get(env, "RAG_COLLECTION", "ricette")
    corpus_file = _get(env, "CORPUS_FILE", "data/artusi.txt")

    chunk_size = _number(env, "CHUNK_SIZE", "1200", int, 200, "un intero")
    chunk_overlap = _number(env, "CHUNK_OVERLAP", "200", int, 0, "un intero")
    if chunk_overlap >= chunk_size // 2:
        raise ConfigError(
            f"CHUNK_OVERLAP non valida: {chunk_overlap} (deve essere minore di metà di CHUNK_SIZE, cioè {chunk_size // 2})."
        )
    batch = _number(env, "EMBEDDING_BATCH", "32", int, 1, "un intero")

    prefix_doc = _prefix(env, "EMBEDDING_PREFIX_DOCUMENTO", "search_document: ")
    prefix_query = _prefix(env, "EMBEDDING_PREFIX_DOMANDA", "search_query: ")

    titolo = _get(env, "RAG_TITOLO_NEL_TESTO", "false").lower()
    if titolo not in ("true", "false"):
        raise ConfigError(f"RAG_TITOLO_NEL_TESTO non valida: '{titolo}' (valori ammessi: true, false).")

    return RagSettings(base_url, timeout, model, qdrant_url, collection, corpus_file, chunk_size,
                       chunk_overlap, batch, prefix_doc, prefix_query, titolo == "true")
