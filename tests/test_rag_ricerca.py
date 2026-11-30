from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from rag import ricerca
from rag.chunking import chunk_corpus
from rag.config import RagSettings
from rag.corpus import parse_corpus
from rag.index import ChunkIndex, CollectionMissing
from rag.ingest import CollectionMismatch, run_ingest
from rag.ricerca import EsitoRicerca, Ricercatore, SearchError, format_esito
from tests.rag_fakes import FakeEmbedder

pytestmark = pytest.mark.filterwarnings(
    "ignore:Payload indexes have no effect:UserWarning"
)

ESTRATTO = Path(__file__).parent / "data" / "artusi_estratto.txt"
CH = (
    ("BRODI, GELATINA E SUGHI", "Brodi, gelatina e sughi"),
    ("MINESTRE IN BRODO", "Minestre in brodo"),
)
SETTINGS = RagSettings(
    base_url="http://x/v1", timeout=5, embedding_model="finto-embed", embedding_batch=4
)
PD, PQ = SETTINGS.prefix_documento, SETTINGS.prefix_domanda


@pytest.fixture(scope="module")
def docs():
    testo = ESTRATTO.read_bytes().decode("utf-8").replace("\r\n", "\n")
    return parse_corpus(testo, chapters=CH, expected_recipes=7)


@pytest.fixture
def chunks(docs):
    return chunk_corpus(docs, 300, 60)


@pytest.fixture
def idx(chunks):
    index = ChunkIndex(QdrantClient(":memory:"), "ricette")
    run_ingest(chunks, FakeEmbedder(), index, SETTINGS)
    return index


@pytest.fixture
def ric(idx):
    return Ricercatore(FakeEmbedder(), idx, PD, PQ)


def test_cerca_ordine_e_campi(ric, chunks):
    originali = {c.id_passaggio: c for c in chunks}
    domanda = next(c.testo for c in chunks if c.documento.numero == 3)
    esito = ric.cerca(domanda)
    r = esito.risultati
    assert r[0].numero == 3
    assert [x.rango for x in r] == list(range(1, len(r) + 1))
    assert len(r) == esito.k == 5
    assert [x.score for x in r] == sorted((x.score for x in r), reverse=True)
    assert r[0].testo == originali[r[0].id_passaggio].testo
    assert r[0].documento_id == originali[r[0].id_passaggio].documento.documento_id
    assert not r[0].testo.startswith(PD)
    assert esito.nota == ""


def test_cerca_domanda_vuota(ric):
    with pytest.raises(SearchError, match="vuota"):
        ric.cerca("   ")


def test_cerca_k(ric):
    with pytest.raises(SearchError):
        ric.cerca("brodo", k=0)
    esito = ric.cerca("brodo", k=25)
    assert esito.k == 10
    assert "k ridotto da 25 a 10" in esito.nota


def test_cerca_capitolo(ric):
    esito = ric.cerca("brodo", capitolo="minestre IN brodo")
    assert esito.risultati
    assert all(x.capitolo == "Minestre in brodo" for x in esito.risultati)
    with pytest.raises(SearchError, match="Valori validi"):
        ric.cerca("brodo", capitolo="Dolci")


def test_cerca_collezione_assente():
    vuoto = ChunkIndex(QdrantClient(":memory:"), "ricette")
    with pytest.raises(CollectionMissing, match="python -m rag.ingest"):
        Ricercatore(FakeEmbedder(), vuoto, PD, PQ).cerca("brodo")


def test_cerca_modello_diverso(idx):
    emb = FakeEmbedder()
    emb.model = "altro"
    with pytest.raises(CollectionMismatch):
        Ricercatore(emb, idx, PD, PQ).cerca("brodo")


def test_format_esito(ric):
    esito = ric.cerca("cappelletti romagna", k=3)
    testo = format_esito(esito)
    primo = esito.risultati[0]
    assert "1" in testo and f"{primo.score:.3f}" in testo
    assert primo.id_passaggio in testo and primo.testo in testo
    assert f"{primo.posizione + 1}/{primo.n_chunk}" in testo
    assert primo.capitolo in testo
    assert "7. Cappelletti all'uso di Romagna" in format_esito(
        ric.cerca("cappelletti romagna all'uso", k=10)
    )
    con_nota = format_esito(EsitoRicerca(esito.risultati, 10, "k ridotto da 25 a 10 (massimo consentito)."))
    assert con_nota.startswith("k ridotto")


def test_main_errori(monkeypatch, capsys, idx):
    monkeypatch.setattr(ricerca, "load_dotenv", lambda: None)
    monkeypatch.setenv("LMSTUDIO_BASE_URL", "http://x/v1")
    monkeypatch.setenv("EMBEDDING_MODEL", "finto-embed")
    monkeypatch.setattr(
        ricerca, "build_services", lambda settings: (FakeEmbedder(), idx)
    )
    assert ricerca.main(["   "]) == 1
    assert "vuota" in capsys.readouterr().err
    assert ricerca.main(["brodo", "--k", "2"]) == 0
    assert "Brodo" in capsys.readouterr().out


def test_cerca_solo_dosi_e_capitolo(ric):
    esito = ric.cerca("brodo", k=3, solo_dosi=True)
    assert esito.risultati and len(esito.risultati) <= 3
    assert all(x.contiene_dosi for x in esito.risultati)
    esito = ric.cerca("brodo", k=3, capitolo="Brodi, gelatina e sughi", solo_dosi=True)
    assert 0 < len(esito.risultati) <= 3
    assert all(x.contiene_dosi for x in esito.risultati)
    assert all(x.capitolo == "Brodi, gelatina e sughi" for x in esito.risultati)
