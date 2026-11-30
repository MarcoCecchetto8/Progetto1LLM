import dataclasses
from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from rag import ingest, servizi
from rag.chunking import chunk_corpus
from rag.config import RagSettings
from rag.corpus import FONTE, parse_corpus
from rag.embedder import EmbeddingError
from rag.index import ChunkIndex, point_id
from rag.ingest import (
    CollectionMismatch,
    build_payload,
    check_meta,
    impronta,
    indexed_text,
    run_ingest,
)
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


@pytest.fixture(scope="module")
def docs():
    testo = ESTRATTO.read_bytes().decode("utf-8").replace("\r\n", "\n")
    return parse_corpus(testo, chapters=CH, expected_recipes=7)


@pytest.fixture
def chunks(docs):
    return chunk_corpus(docs, 300, 60)


@pytest.fixture
def idx():
    return ChunkIndex(QdrantClient(":memory:"), "ricette")


def test_prima_ingestion(chunks, idx):
    r = run_ingest(chunks, FakeEmbedder(), idx, SETTINGS)
    assert len(chunks) > 4
    assert r.chunk == r.calcolati == r.dopo == len(chunks)
    assert r.prima == 0 and r.rimossi == 0 and r.riusati == 0
    assert r.aggiunti == len(chunks) and r.aggiornati == 0
    assert r.prima + r.aggiunti - r.rimossi == r.dopo
    meta = idx.meta()
    assert meta["modello_embedding"] == "finto-embed"
    assert meta["dimensione"] == 64


def test_seconda_ingestion_identica(chunks, idx):
    run_ingest(chunks, FakeEmbedder(), idx, SETTINGS)
    emb = FakeEmbedder()
    r = run_ingest(chunks, emb, idx, SETTINGS)
    assert r.calcolati == 0 and r.riusati == len(chunks)
    assert r.prima == r.dopo == len(chunks)
    assert r.prima + r.aggiunti - r.rimossi == r.dopo
    assert r.aggiornati == 0 and r.aggiunti == 0
    assert emb.calls == []


def test_payload(chunks, idx):
    run_ingest(chunks, FakeEmbedder(), idx, SETTINGS)
    payloads = idx.payloads()
    p = payloads[point_id("7.0")]
    assert p["tipo"] == "ricetta"
    assert p["documento_id"] == "ricetta-007"
    assert p["numero"] == 7
    assert p["titolo"] == "Cappelletti all'uso di Romagna"
    assert p["capitolo"] == "Minestre in brodo"
    assert p["posizione"] == 0
    assert p["id_passaggio"] == "7.0"
    assert p["fonte"] == FONTE
    chunk = next(c for c in chunks if c.id_passaggio == "7.0")
    assert p["testo"] == chunk.testo
    assert len(p["impronta"]) == 64
    int(p["impronta"], 16)
    intro = next(c for c in chunks if c.documento.tipo == "introduzione")
    pi = payloads[point_id(intro.id_passaggio)]
    assert pi["numero"] is None and pi["capitolo"] is None


def test_impronta_e_testo(chunks):
    assert impronta("m", "t") != impronta("n", "t")
    assert impronta("m", "t") == impronta("m", "t")
    assert indexed_text(chunks[0], SETTINGS).startswith(SETTINGS.prefix_documento)
    assert build_payload(chunks[0], "abc")["impronta"] == "abc"


def test_punti_in_eccesso_rimossi(docs, idx):
    run_ingest(chunk_corpus(docs, 300, 60), FakeEmbedder(), idx, SETTINGS)
    grandi = chunk_corpus(docs, 1200, 60)
    r = run_ingest(grandi, FakeEmbedder(), idx, SETTINGS)
    assert r.rimossi > 0
    assert r.dopo == len(grandi) == idx.count()
    assert r.prima + r.aggiunti - r.rimossi == r.dopo


def test_payload_cambiato_senza_nuovo_embedding(chunks, idx):
    run_ingest(chunks, FakeEmbedder(), idx, SETTINGS)
    pid = point_id(chunks[0].id_passaggio)
    idx.set_payloads([(pid, {**idx.payloads()[pid], "titolo": "vecchio"})])
    emb = FakeEmbedder()
    r = run_ingest(chunks, emb, idx, SETTINGS)
    assert r.calcolati == 0 and r.aggiornati == 1 and emb.calls == []
    assert idx.payloads()[pid]["titolo"] == chunks[0].documento.titolo


def test_testo_cambiato_conta_aggiornati(chunks, idx, monkeypatch):
    run_ingest(chunks, FakeEmbedder(), idx, SETTINGS)
    originale = ingest.indexed_text
    monkeypatch.setattr(ingest, "indexed_text", lambda c, s: "X " + originale(c, s))
    r = run_ingest(chunks, FakeEmbedder(), idx, SETTINGS)
    assert r.calcolati == len(chunks)
    assert r.aggiunti == 0 and r.aggiornati == len(chunks)
    assert r.prima == r.dopo
    assert r.prima + r.aggiunti - r.rimossi == r.dopo


class Altro(FakeEmbedder):
    model = "altro"


def test_modello_diverso_bloccato(chunks, idx):
    run_ingest(chunks, Altro(), idx, SETTINGS)
    emb = FakeEmbedder()
    with pytest.raises(CollectionMismatch) as exc:
        run_ingest(chunks, emb, idx, SETTINGS)
    assert str(exc.value) == (
        "La collezione ricette è stata creata con il modello altro: "
        "per cambiare modello riesegui l'ingestion con --ricrea"
    )
    assert emb.calls == []
    r = run_ingest(chunks, emb, idx, SETTINGS, recreate=True)
    assert r.calcolati == len(chunks)
    assert idx.meta()["modello_embedding"] == "finto-embed"


def test_prefisso_diverso_bloccato(chunks, idx):
    run_ingest(chunks, FakeEmbedder(), idx, SETTINGS)
    altri = dataclasses.replace(SETTINGS, prefix_documento="doc: ")
    emb = FakeEmbedder()
    with pytest.raises(CollectionMismatch) as exc:
        run_ingest(chunks, emb, idx, altri)
    msg = str(exc.value)
    assert "search_document: " in msg and "doc: " in msg
    assert "modello" not in msg and msg.endswith("riesegui l'ingestion con --ricrea")
    assert emb.calls == []
    run_ingest(chunks, emb, idx, altri, recreate=True)
    assert idx.meta()["prefisso_documento"] == "doc: "


def test_check_meta_ok():
    found = {"modello_embedding": "m", "prefisso_documento": "a", "prefisso_domanda": "b"}
    check_meta(found, "m", "a", "b", "ricette")
    with pytest.raises(CollectionMismatch, match="ricette"):
        check_meta(found, "x", "a", "b", "ricette")


def test_ingest_dopo_interruzione(chunks, idx):
    with pytest.raises(EmbeddingError):
        run_ingest(chunks, FakeEmbedder(fail_on_call=2), idx, SETTINGS)
    assert idx.count() == 4
    r = run_ingest(chunks, FakeEmbedder(), idx, SETTINGS)
    assert r.calcolati == len(chunks) - 4
    assert r.dopo == len(chunks) == idx.count()
    assert r.prima == 4
    assert r.prima + r.aggiunti - r.rimossi == r.dopo


def test_testo_inviato_con_prefisso(chunks, idx):
    emb = FakeEmbedder()
    run_ingest(chunks, emb, idx, SETTINGS)
    testi = [t for lotto in emb.calls for t in lotto]
    assert len(testi) == len(chunks)
    assert all(t.startswith(SETTINGS.prefix_documento) for t in testi)
    assert all(len(lotto) <= 4 for lotto in emb.calls)


@pytest.fixture
def ambiente(monkeypatch):
    monkeypatch.setattr(ingest, "load_dotenv", lambda: None)
    for nome in ("CORPUS_FILE", "QDRANT_URL"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setenv("LMSTUDIO_BASE_URL", "http://127.0.0.1:1/v1")
    monkeypatch.setenv("EMBEDDING_MODEL", "finto-embed")


def test_main_corpus_mancante(ambiente, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("CORPUS_FILE", str(tmp_path / "non_esiste.txt"))
    assert ingest.main([]) == 1
    err = capsys.readouterr().err
    assert "Corpus non trovato" in err and "Traceback" not in err


def test_main_qdrant_irraggiungibile(ambiente, monkeypatch, docs, capsys):
    monkeypatch.setattr(ingest, "load_corpus", lambda path: docs)
    monkeypatch.setattr(servizi, "check_embedding_model", lambda *a, **k: None)
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:1")
    assert ingest.main([]) == 1
    captured = capsys.readouterr()
    assert "Qdrant non raggiungibile" in captured.err
    assert "Traceback" not in captured.err
    assert "Chunk:" in captured.out


def test_ingest_aggiunge_campo_senza_embedding(chunks, idx):
    run_ingest(chunks, FakeEmbedder(), idx, SETTINGS)
    vecchi = {
        pid: {k: v for k, v in pl.items() if k != "contiene_dosi"}
        for pid, pl in idx.payloads().items()
    }
    idx.set_payloads(list(vecchi.items()))
    assert all("contiene_dosi" not in p for p in idx.payloads().values())
    emb = FakeEmbedder()
    r = run_ingest(chunks, emb, idx, SETTINGS)
    assert r.calcolati == 0 and r.aggiornati > 0
    assert emb.calls == []
    payloads = idx.payloads()
    assert all("contiene_dosi" in p for p in payloads.values())
    attesi = {point_id(c.id_passaggio): c.contiene_dosi for c in chunks}
    assert {pid: p["contiene_dosi"] for pid, p in payloads.items()} == attesi
    assert any(attesi.values())


def test_ingest_titolo_ricalcola_senza_nuovi_punti(chunks, idx):
    senza = dataclasses.replace(SETTINGS, titolo_nel_testo=False)
    con = dataclasses.replace(SETTINGS, titolo_nel_testo=True)
    run_ingest(chunks, FakeEmbedder(), idx, senza)
    meta = idx.meta()
    emb = FakeEmbedder()
    r = run_ingest(chunks, emb, idx, con)
    assert r.calcolati == len(chunks)
    assert r.prima == r.dopo == len(chunks)
    assert r.aggiunti == 0 and r.rimossi == 0
    assert idx.meta() == meta
    testi = [t for lotto in emb.calls for t in lotto]
    assert all(c.documento.titolo in t for c, t in zip(chunks, testi))
    for c in chunks:
        assert idx.payloads()[point_id(c.id_passaggio)]["testo"] == c.testo


def test_ricrea_riporta_punti_prima(chunks, idx):
    run_ingest(chunks, FakeEmbedder(), idx, SETTINGS)
    r = run_ingest(chunks, FakeEmbedder(), idx, SETTINGS, recreate=True)
    assert r.prima == len(chunks)
    assert r.calcolati == r.dopo == len(chunks)


def test_main_ctrl_c(ambiente, monkeypatch, docs, capsys):
    monkeypatch.setattr(ingest, "load_corpus", lambda path: docs)

    def interrompi(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(ingest, "build_services", interrompi)
    assert ingest.main([]) == 130
    err = capsys.readouterr().err
    assert "Ingestion interrotta: riesegui python -m rag.ingest" in err
    assert "Traceback" not in err


def test_metadati_mancanti():
    with pytest.raises(CollectionMismatch) as exc:
        check_meta({}, "finto-embed", "a", "b", "ricette")
    assert str(exc.value) == (
        "La collezione ricette non ha i metadati del modello: "
        "riesegui l'ingestion con --ricrea"
    )
    assert "None" not in str(exc.value)
