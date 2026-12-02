import asyncio
import json
import logging

import pytest
from fastmcp import Client
from qdrant_client import QdrantClient

from rag.chunking import chunk_corpus
from rag.config import RagSettings
from rag.corpus import CHAPTERS, parse_corpus
from rag.index import ChunkIndex, QdrantUnavailable
from rag.ingest import run_ingest
from rag.ricerca import Ricercatore
from rag_server.__main__ import make_factory
from rag_server.server import CAPITOLI_URI, TOOL_MAX_TESTO, create_server, tronca
from tests.test_rag_ricerca import CH, ESTRATTO, PD, PQ, SETTINGS
from tests.rag_fakes import FakeEmbedder

pytestmark = pytest.mark.filterwarnings(
    "ignore:Payload indexes have no effect:UserWarning"
)


@pytest.fixture
def ric():
    testo = ESTRATTO.read_bytes().decode("utf-8").replace("\r\n", "\n")
    docs = parse_corpus(testo, chapters=CH, expected_recipes=7)
    idx = ChunkIndex(QdrantClient(":memory:"), "ricette")
    run_ingest(chunk_corpus(docs, 300, 60), FakeEmbedder(), idx, SETTINGS)
    return Ricercatore(FakeEmbedder(), idx, PD, PQ)


def call(server, action):
    async def main():
        async with Client(server) as client:
            return await action(client)

    return asyncio.run(main())


def cerca(server, **argomenti):
    return call(
        server, lambda c: c.call_tool("search_documents", argomenti, raise_on_error=False)
    )


def test_discovery(ric):
    server = create_server(lambda: ric)
    tools = {t.name: t for t in call(server, lambda c: c.list_tools())}
    assert list(tools) == ["search_documents"]
    schema = tools["search_documents"].inputSchema
    assert set(schema["properties"]) == {"query", "top_k", "capitolo"}
    assert schema["required"] == ["query"]
    assert tools["search_documents"].description
    risorse = call(server, lambda c: c.list_resources())
    assert [str(r.uri) for r in risorse] == [CAPITOLI_URI]
    contenuto = call(server, lambda c: c.read_resource(CAPITOLI_URI))
    assert json.loads(contenuto[0].text) == [nome for _, nome in CHAPTERS]
    assert len(json.loads(contenuto[0].text)) == 23


def test_formato_risultato(ric):
    esito = cerca(create_server(lambda: ric), query="cappelletti romagna")
    assert not esito.is_error
    dati = json.loads(esito.content[0].text)
    assert dati["modalita"] == "base"
    assert dati["query_usate"] == ["cappelletti romagna"]
    assert dati["nota"] == ""
    assert len(dati["passaggi"]) == 3
    for p in dati["passaggi"]:
        assert set(p) == {"id", "ricetta", "titolo", "capitolo", "posizione", "score", "testo"}
        pos, _, tot = p["posizione"].partition("/")
        assert pos.isdigit() and tot.isdigit() and 1 <= int(pos) <= int(tot)
        assert round(p["score"], 3) == p["score"]


def test_top_k_ridotto(ric):
    dati = json.loads(cerca(create_server(lambda: ric), query="brodo", top_k=9).content[0].text)
    assert len(dati["passaggi"]) == 5
    assert "ridotto da 9 a 5" in dati["nota"]


class Rotto:
    def cerca(self, *args, **kwargs):
        raise QdrantUnavailable("Qdrant non raggiungibile su http://x.")


VUOTO = Ricercatore(FakeEmbedder(), ChunkIndex(QdrantClient(":memory:"), "ricette"), PD, PQ)


@pytest.mark.parametrize(
    "argomenti, factory, atteso",
    [
        ({"query": "  "}, None, "vuota"),
        ({"query": "brodo", "top_k": 0}, None, "top_k"),
        ({"query": "brodo", "capitolo": "Dolci"}, None, "Cose diverse"),
        ({"query": "brodo"}, lambda: VUOTO, "python -m rag.ingest"),
        ({"query": "brodo"}, lambda: Rotto(), "Qdrant non raggiungibile"),
    ],
)
def test_errori(ric, argomenti, factory, atteso):
    server = create_server(factory or (lambda: ric))
    esito = cerca(server, **argomenti)
    assert esito.is_error
    testo = esito.content[0].text
    assert atteso in testo and "Traceback" not in testo


def test_filtro_capitolo(ric):
    dati = json.loads(
        cerca(create_server(lambda: ric), query="brodo", top_k=5, capitolo="minestre in brodo")
        .content[0]
        .text
    )
    assert dati["passaggi"]
    assert {p["capitolo"] for p in dati["passaggi"]} == {"Minestre in brodo"}


def test_tronca():
    testo = " ".join(["parola"] * 300)
    corto = tronca(testo)
    assert len(corto) <= TOOL_MAX_TESTO + 1 and corto.endswith("…")
    assert all(parola == "parola" for parola in corto[:-1].split())
    assert tronca("breve testo") == "breve testo"


def test_ricercatore_riprova_dopo_errore(ric):
    chiamate = []

    def costruttore(settings):
        chiamate.append(settings)
        if len(chiamate) == 1:
            raise QdrantUnavailable("Qdrant non raggiungibile su http://x.")
        return FakeEmbedder(), ric.index

    env = {"LMSTUDIO_BASE_URL": "http://x/v1", "EMBEDDING_MODEL": "finto-embed"}
    server = create_server(make_factory(env, build=costruttore))
    assert cerca(server, query="brodo").is_error
    assert not cerca(server, query="brodo").is_error
    assert len(chiamate) == 2
    assert not cerca(server, query="brodo").is_error
    assert len(chiamate) == 2


def test_configurazione_mancante_e_errore_del_tool():
    server = create_server(make_factory({}))
    esito = cerca(server, query="brodo")
    assert esito.is_error and "mancante" in esito.content[0].text


def test_log_una_riga(ric, caplog):
    caplog.set_level(logging.DEBUG, logger="rag_server")
    assert not cerca(create_server(lambda: ric), query="brodo").is_error
    righe = [r.getMessage() for r in caplog.records if r.name == "rag_server"]
    assert len(righe) == 1 and righe[0].startswith("[ricerca]")
    assert "→ 3 passaggi:" in righe[0] and "(esito ok)" in righe[0]
    caplog.clear()
    assert cerca(create_server(lambda: Rotto()), query="brodo").is_error
    righe = [r.getMessage() for r in caplog.records if r.name == "rag_server"]
    assert len(righe) == 1 and "errore" in righe[0]
