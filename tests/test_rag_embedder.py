from types import SimpleNamespace

import httpx
import openai
import pytest

from assistant.llm import LMStudioUnavailable
from rag.chunking import Chunk
from rag.corpus import Document
from rag.embedder import (
    EmbeddingError,
    LMStudioEmbedder,
    check_embedding_model,
    document_text,
    query_text,
)
from tests.rag_fakes import FakeEmbedder


class FakeClient:
    def __init__(self, risposta=None, errore=None):
        self.inputs = []
        self._risposta = risposta
        self._errore = errore
        self.embeddings = SimpleNamespace(create=self._create)

    def _create(self, model, input):
        self.inputs.append(list(input))
        if self._errore:
            raise self._errore
        if self._risposta:
            return self._risposta(input)
        return SimpleNamespace(data=[SimpleNamespace(embedding=[float(len(t)), 1.0]) for t in input])


def test_embed_a_lotti():
    client = FakeClient()
    embedder = LMStudioEmbedder("http://x/v1", "m", 5.0, 32, client=client)
    testi = ["a" * i for i in range(1, 71)]
    vettori = embedder.embed(testi)
    assert [len(lotto) for lotto in client.inputs] == [32, 32, 6]
    assert len(vettori) == 70
    assert [v[0] for v in vettori] == [float(i) for i in range(1, 71)]


def test_embed_vettori_mancanti():
    manca = FakeClient(risposta=lambda i: SimpleNamespace(
        data=[SimpleNamespace(embedding=[1.0, 2.0]) for _ in range(len(i) - 1)]))
    with pytest.raises(EmbeddingError):
        LMStudioEmbedder("http://x/v1", "m", 5.0, 32, client=manca).embed(["t"] * 32)
    dim = FakeClient(risposta=lambda i: SimpleNamespace(
        data=[SimpleNamespace(embedding=[1.0] * (2 + n % 2)) for n in range(len(i))]))
    with pytest.raises(EmbeddingError):
        LMStudioEmbedder("http://x/v1", "m", 5.0, 32, client=dim).embed(["t"] * 4)


def test_embed_lmstudio_spento():
    errore = openai.APIConnectionError(request=httpx.Request("POST", "http://x/v1/embeddings"))
    embedder = LMStudioEmbedder("http://x/v1", "m", 5.0, 32, client=FakeClient(errore=errore))
    with pytest.raises(EmbeddingError, match="http://x/v1"):
        embedder.embed(["t"])


def test_check_embedding_model():
    def senza(base_url, timeout):
        return ["altro-modello", "chat"]

    with pytest.raises(EmbeddingError, match="altro-modello"):
        check_embedding_model("http://x/v1", "m", 5.0, list_models=senza)

    def spento(base_url, timeout):
        raise LMStudioUnavailable("giù")

    with pytest.raises(EmbeddingError):
        check_embedding_model("http://x/v1", "m", 5.0, list_models=spento)
    check_embedding_model("http://x/v1", "m", 5.0, list_models=lambda b, t: ["m"])


def test_testi_con_prefisso():
    d = Document("ricetta", "ricetta-001", 1, "T", "C", ())
    chunk = Chunk(d, 0, 1, "testo")
    assert document_text(chunk, "search_document: ") == "search_document: testo"
    assert document_text(chunk, "") == "testo"
    assert query_text("  come? \n", "search_query: ") == "search_query: come?"
    assert query_text("come?", "") == "come?"


def test_fake_embedder_deterministico():
    f = FakeEmbedder()
    a, b = f.embed(["Il Brodo di carne", "zuppa"])
    assert f.embed(["il brodo di CARNE"])[0] == a
    assert a != b
    assert len(a) == f.dim == 64
    assert f.calls == [["Il Brodo di carne", "zuppa"], ["il brodo di CARNE"]]


def test_document_text_con_titolo():
    ricetta = Document("ricetta", "ricetta-007", 7, "Cappelletti all'uso di Romagna", "Minestre in brodo", ())
    assert document_text(Chunk(ricetta, 0, 1, "testo"), "search_document: ", True) == (
        "search_document: Cappelletti all'uso di Romagna — Minestre in brodo\n\ntesto"
    )
    intro = Document("introduzione", "introduzione-minestre", None, "Introduzione: Minestre", None, ())
    assert document_text(Chunk(intro, 0, 1, "testo"), "search_document: ", True) == (
        "search_document: Introduzione: Minestre\n\ntesto"
    )
    assert document_text(Chunk(ricetta, 0, 1, "testo"), "search_document: ") == "search_document: testo"


@pytest.mark.parametrize(
    "risposta",
    [
        SimpleNamespace(data=None),
        SimpleNamespace(data=[SimpleNamespace(indice=1)]),
        SimpleNamespace(data=[SimpleNamespace(embedding="abc")]),
        SimpleNamespace(data=[SimpleNamespace(embedding=None)]),
    ],
)
def test_embed_risposta_malformata(risposta):
    client = FakeClient(risposta=lambda i: risposta)
    with pytest.raises(EmbeddingError):
        LMStudioEmbedder("http://x/v1", "m", 5.0, 32, client=client).embed(["t"])


def test_embed_ordina_per_indice():
    def risposta(i):
        return SimpleNamespace(
            data=[SimpleNamespace(index=n, embedding=[float(n), 1.0]) for n in (2, 0, 1)]
        )

    vettori = LMStudioEmbedder("http://x/v1", "m", 5.0, 32, client=FakeClient(risposta=risposta)).embed(
        ["a", "b", "c"]
    )
    assert [v[0] for v in vettori] == [0.0, 1.0, 2.0]
