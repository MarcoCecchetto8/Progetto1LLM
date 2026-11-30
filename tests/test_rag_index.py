import pytest
from qdrant_client import QdrantClient

from rag.index import (
    ChunkIndex,
    CollectionMeta,
    CollectionMissing,
    QdrantUnavailable,
    point_id,
)

pytestmark = pytest.mark.filterwarnings(
    "ignore:Payload indexes have no effect:UserWarning"
)

META = CollectionMeta("finto-embed", 3, "search_document: ", "search_query: ")


@pytest.fixture
def idx():
    return ChunkIndex(QdrantClient(":memory:"), "ricette")


def _punti(capitoli=("A", "A", "A")):
    vettori = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    return [
        (point_id(f"{i}.0"), vettori[i], {"capitolo": c, "n": i})
        for i, c in enumerate(capitoli)
    ]


def test_point_id_stabile():
    assert point_id("89.1") == point_id("89.1")
    assert point_id("89.1") != point_id("89.2")


def test_create_e_meta(idx):
    assert idx.meta() is None
    idx.create(META)
    assert idx.meta() == META.as_dict()


def test_upsert_count_payloads(idx):
    idx.create(META)
    punti = _punti()
    idx.upsert(punti)
    assert idx.count() == 3
    assert idx.payloads() == {pid: pl for pid, _, pl in punti}
    idx.upsert(punti)
    assert idx.count() == 3


def test_set_payloads_tiene_il_vettore(idx):
    idx.create(META)
    punti = _punti()
    idx.upsert(punti)
    pid, vettore, _ = punti[0]
    idx.set_payloads([(pid, {"capitolo": "Nuovo"})])
    assert idx.payloads()[pid] == {"capitolo": "Nuovo"}
    score, payload = idx.search(vettore, 1)[0]
    assert payload == {"capitolo": "Nuovo"}
    assert score == pytest.approx(1.0)


def test_delete(idx):
    idx.create(META)
    punti = _punti()
    idx.upsert(punti)
    idx.delete([punti[0][0], punti[1][0]])
    assert list(idx.payloads()) == [punti[2][0]]


def test_search_filtro_capitolo(idx):
    idx.create(META)
    idx.upsert(_punti(("Fritti", "Arrosti", "Fritti")))
    risultati = idx.search([1.0, 1.0, 1.0], 5, capitolo="Fritti")
    assert len(risultati) == 2
    assert {p["capitolo"] for _, p in risultati} == {"Fritti"}


def test_search_collezione_assente(idx):
    with pytest.raises(CollectionMissing):
        idx.search([1.0, 0.0, 0.0], 5)


def test_qdrant_irraggiungibile():
    url = "http://127.0.0.1:1"
    idx = ChunkIndex(QdrantClient(url=url, timeout=1, check_compatibility=False), "ricette", url=url)
    with pytest.raises(QdrantUnavailable, match="docker compose ps"):
        idx.meta()


def test_search_solo_dosi(idx):
    idx.create(META)
    vettori = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0], [1.0, 1.0, 0.0]]
    idx.upsert([
        (point_id(f"{i}.0"), v, {"capitolo": c, "contiene_dosi": d})
        for i, (v, c, d) in enumerate(zip(
            vettori, ("A", "A", "B", "A"), (True, False, True, True)))
    ])
    r = idx.search([1.0, 1.0, 1.0], 2, solo_dosi=True)
    assert len(r) == 2 and all(p["contiene_dosi"] for _, p in r)
    r = idx.search([1.0, 1.0, 1.0], 5, capitolo="A", solo_dosi=True)
    assert len(r) == 2
    assert all(p["contiene_dosi"] and p["capitolo"] == "A" for _, p in r)


def test_ensure_indexes_idempotente(idx):
    idx.create(META)
    idx.ensure_indexes()
    idx.ensure_indexes()
