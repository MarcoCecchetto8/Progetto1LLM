import pytest

from assistant.config import ConfigError
from rag.config import RagSettings, load_rag_settings

BASE = {"LMSTUDIO_BASE_URL": "http://localhost:1234/v1", "EMBEDDING_MODEL": "text-embedding-nomic-embed-text-v1.5"}


def test_rag_defaults():
    s = load_rag_settings(BASE)
    assert s == RagSettings(
        base_url="http://localhost:1234/v1",
        timeout=120.0,
        embedding_model="text-embedding-nomic-embed-text-v1.5",
        qdrant_url="http://127.0.0.1:6333",
        collection="ricette",
        corpus_file="data/artusi.txt",
        chunk_size=1200,
        chunk_overlap=200,
        embedding_batch=32,
        prefix_documento="search_document: ",
        prefix_domanda="search_query: ",
        titolo_nel_testo=False,
    )
    assert s.timeout == 120.0


@pytest.mark.parametrize("missing", ["LMSTUDIO_BASE_URL", "EMBEDDING_MODEL"])
def test_rag_missing_required(missing):
    env = {k: v for k, v in BASE.items() if k != missing}
    with pytest.raises(ConfigError, match=missing):
        load_rag_settings(env)


@pytest.mark.parametrize(
    "name, value",
    [
        ("CHUNK_SIZE", "199"),
        ("CHUNK_SIZE", "abc"),
        ("CHUNK_OVERLAP", "-1"),
        ("CHUNK_OVERLAP", "600"),
        ("EMBEDDING_BATCH", "0"),
        ("RAG_TITOLO_NEL_TESTO", "forse"),
    ],
)
def test_rag_invalid(name, value):
    with pytest.raises(ConfigError, match=name):
        load_rag_settings({**BASE, name: value})


def test_rag_prefissi_vuoti():
    s = load_rag_settings({**BASE, "EMBEDDING_PREFIX_DOCUMENTO": "", "EMBEDDING_PREFIX_DOMANDA": ""})
    assert (s.prefix_documento, s.prefix_domanda) == ("", "")
    s = load_rag_settings({**BASE, "EMBEDDING_PREFIX_DOCUMENTO": "doc: "})
    assert (s.prefix_documento, s.prefix_domanda) == ("doc: ", "search_query: ")


@pytest.mark.parametrize("raw, expected", [("true", True), ("TRUE", True), ("False", False), ("false", False)])
def test_rag_titolo_nel_testo(raw, expected):
    assert load_rag_settings({**BASE, "RAG_TITOLO_NEL_TESTO": raw}).titolo_nel_testo is expected
