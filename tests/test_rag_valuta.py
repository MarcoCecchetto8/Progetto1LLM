import re
from pathlib import Path

from rag.ricerca import EsitoRicerca, Risultato
from rag.valuta import (
    Domanda,
    RigaValutazione,
    load_domande,
    riepilogo,
    tabella_markdown,
    valuta,
)

RADICE = Path(__file__).resolve().parent.parent


def ris(rango, doc, score=0.5):
    return Risultato(
        rango=rango,
        score=score,
        id_passaggio=f"{doc}#0",
        documento_id=doc,
        tipo="ricetta",
        numero=1,
        titolo="T",
        capitolo="C",
        posizione=0,
        n_chunk=1,
        testo="x",
        fonte="f",
    )


class RicercatoreFinto:
    def __init__(self, esiti):
        self.esiti = esiti
        self.chiamate = []
        self.solo_dosi = []

    def cerca(self, domanda, k=5, capitolo=None, solo_dosi=False):
        self.chiamate.append((domanda, k, capitolo))
        self.solo_dosi.append(solo_dosi)
        return self.esiti[domanda]


def test_posizione_trovata():
    esito = EsitoRicerca(
        [ris(1, "ricetta-001", 0.9), ris(2, "ricetta-002", 0.8), ris(3, "ricetta-089", 0.7)], 5
    )
    r = RicercatoreFinto({"d": esito})
    righe = valuta([Domanda("d", ["ricetta-089"])], r)
    assert righe[0].posizione == 3
    assert righe[0].score_fonte == 0.7
    assert righe[0].score_migliore == 0.9
    assert righe[0].primo == "ricetta-001#0"


def test_fonte_assente():
    r = RicercatoreFinto({"d": EsitoRicerca([ris(1, "ricetta-001")], 5)})
    righe = valuta([Domanda("d", ["ricetta-089"])], r)
    assert righe[0].posizione is None
    assert righe[0].score_fonte is None


def test_piu_attese():
    esito = EsitoRicerca([ris(1, "ricetta-001"), ris(2, "ricetta-456")], 5)
    r = RicercatoreFinto({"d": esito})
    righe = valuta([Domanda("d", ["ricetta-455", "ricetta-456"])], r)
    assert righe[0].posizione == 2


def test_senza_risposta_posizione_none():
    r = RicercatoreFinto({"d": EsitoRicerca([ris(1, "ricetta-001")], 5)})
    righe = valuta([Domanda("d", [])], r)
    assert righe[0].posizione is None
    assert righe[0].score_migliore == 0.5


def test_filtri_passati():
    esito = EsitoRicerca([ris(1, "ricetta-001")], 5)
    r = RicercatoreFinto({"d": esito})
    d = Domanda("d", ["ricetta-001"], capitolo="Minestre in brodo")
    valuta([d], r, k=4, filtri=True)
    valuta([d], r, k=4, filtri=False)
    assert r.chiamate == [("d", 4, "Minestre in brodo"), ("d", 4, None)]


def riga(n, pos, attese=("ricetta-001",), score_fonte=None, migliore=0.5):
    return RigaValutazione(
        n, f"domanda {n}", list(attese), pos, score_fonte, migliore, f"ricetta-00{n}#0"
    )


def test_riepilogo():
    righe = [
        riga(1, 1, score_fonte=0.8, migliore=0.8),
        riga(2, 4, score_fonte=0.5, migliore=0.7),
        riga(3, None, migliore=0.6),
        riga(4, None, attese=(), migliore=0.4),
    ]
    r = riepilogo(righe)
    assert r["trovate"] == 2
    assert r["con_risposta"] == 3
    assert r["mrr"] == (1 + 0.25 + 0) / 3
    assert abs(r["media_con"] - (0.8 + 0.7 + 0.6) / 3) < 1e-9
    assert r["media_senza"] == 0.4


def test_tabella():
    righe = [
        riga(1, 1, score_fonte=0.812, migliore=0.812),
        riga(2, None, migliore=0.6),
        riga(3, None, attese=(), migliore=0.4),
    ]
    testo = tabella_markdown(righe, {"Modello": "m", "k": "5"})
    print(testo)
    assert "Modello: m" in testo and "k: 5" in testo
    assert "| 1 | domanda 1 | ricetta-001 | 1 | 0.812 | 0.812 | ricetta-001#0 |" in testo
    assert "| 2 | domanda 2 | ricetta-001 | assente | — | 0.600 |" in testo
    assert "| 3 | domanda 3 | — | — | — | 0.400 |" in testo
    assert testo.count("\n| ") == 3 + 1  # intestazione colonne + 3 righe (separatore a parte)
    assert "MRR" in testo and "0.500" not in testo.split("MRR")[0]
    assert testo.index("MRR") > testo.index("domanda 3")


def test_domande_rag_json():
    domande = load_domande(RADICE / "config" / "domande_rag.json")
    assert len(domande) == 11
    for d in domande:
        for a in d.attese:
            assert re.fullmatch(r"ricetta-\d{3}|intro-[a-z0-9-]+", a)
    assert domande[9].attese == [] and domande[10].attese == []
    assert domande[2].attese == ["ricetta-455", "ricetta-456"]


def test_filtri_solo_dosi():
    esito = EsitoRicerca([ris(1, "ricetta-001")], 5)
    r = RicercatoreFinto({"d": esito})
    d = Domanda("d", ["ricetta-001"], solo_dosi=True)
    valuta([d], r, filtri=True)
    valuta([d], r, filtri=False)
    assert r.solo_dosi == [True, False]


def test_domande_con_solo_dosi():
    domande = load_domande(RADICE / "config" / "domande_rag.json")
    assert [i for i, d in enumerate(domande, 1) if d.solo_dosi] == [1, 7]


# --- intestazione fedele all'indice -------------------------------------------------

import dataclasses

import pytest
from qdrant_client import QdrantClient

from rag import valuta as modulo_valuta
from rag.chunking import chunk_corpus
from rag.config import RagSettings
from rag.corpus import parse_corpus
from rag.index import ChunkIndex
from rag.ingest import CollectionMismatch, run_ingest
from rag.valuta import titolo_nell_indice
from tests.rag_fakes import FakeEmbedder

ESTRATTO = RADICE / "tests" / "data" / "artusi_estratto.txt"
CH = (
    ("BRODI, GELATINA E SUGHI", "Brodi, gelatina e sughi"),
    ("MINESTRE IN BRODO", "Minestre in brodo"),
)
SETTINGS = RagSettings(
    base_url="http://x/v1", timeout=5, embedding_model="finto-embed", embedding_batch=4
)


@pytest.fixture(scope="module")
def chunks_estratto():
    testo = ESTRATTO.read_bytes().decode("utf-8").replace("\r\n", "\n")
    return chunk_corpus(parse_corpus(testo, chapters=CH, expected_recipes=7), 300, 60)


def indice(chunks, titolo):
    idx = ChunkIndex(QdrantClient(":memory:"), "ricette")
    s = dataclasses.replace(SETTINGS, titolo_nel_testo=titolo)
    run_ingest(chunks, FakeEmbedder(), idx, s)
    return idx


@pytest.mark.filterwarnings("ignore:Payload indexes have no effect:UserWarning")
@pytest.mark.parametrize("titolo", [True, False])
def test_titolo_nell_indice(chunks_estratto, titolo):
    idx = indice(chunks_estratto, titolo)
    assert titolo_nell_indice(idx, "finto-embed", SETTINGS.prefix_documento) is titolo


@pytest.mark.filterwarnings("ignore:Payload indexes have no effect:UserWarning")
def test_titolo_nell_indice_incoerente(chunks_estratto):
    idx = indice(chunks_estratto, True)
    with pytest.raises(CollectionMismatch):
        titolo_nell_indice(idx, "altro-modello", SETTINGS.prefix_documento)


@pytest.fixture
def ambiente(monkeypatch):
    monkeypatch.setattr(modulo_valuta, "load_dotenv", lambda: None)
    monkeypatch.setenv("LMSTUDIO_BASE_URL", "http://x/v1")
    monkeypatch.setenv("EMBEDDING_MODEL", "finto-embed")
    monkeypatch.setattr(
        modulo_valuta,
        "valuta",
        lambda domande, ric, k, filtri: [riga(1, 1, score_fonte=0.8, migliore=0.8)],
    )


@pytest.mark.filterwarnings("ignore:Payload indexes have no effect:UserWarning")
def test_main_intestazione_dall_indice(ambiente, monkeypatch, chunks_estratto, capsys):
    idx = indice(chunks_estratto, False)
    monkeypatch.setenv("RAG_TITOLO_NEL_TESTO", "false")
    monkeypatch.setattr(modulo_valuta, "build_services", lambda s: (FakeEmbedder(), idx))
    assert modulo_valuta.main(["--k", "25"]) == 0
    out = capsys.readouterr().out
    assert "Titolo nel testo: no" in out
    assert "k: 10 (richiesto 25)" in out


@pytest.mark.filterwarnings("ignore:Payload indexes have no effect:UserWarning")
def test_main_indice_non_corrisponde(ambiente, monkeypatch, chunks_estratto, capsys):
    idx = indice(chunks_estratto, False)
    monkeypatch.setenv("RAG_TITOLO_NEL_TESTO", "true")
    monkeypatch.setattr(modulo_valuta, "build_services", lambda s: (FakeEmbedder(), idx))
    assert modulo_valuta.main([]) == 1
    err = capsys.readouterr().err
    assert "L'indice non corrisponde alla configurazione attuale (titolo nel testo)" in err
    assert "Traceback" not in err
