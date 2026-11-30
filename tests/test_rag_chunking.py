import random
from pathlib import Path

from rag.chunking import Chunk, chunk_corpus, chunk_document
from rag.corpus import Document, Paragraph, parse_corpus

ESTRATTO = Path(__file__).parent / "data" / "artusi_estratto.txt"
CH = (
    ("BRODI, GELATINA E SUGHI", "Brodi, gelatina e sughi"),
    ("MINESTRE IN BRODO", "Minestre in brodo"),
)


def doc(*paragrafi, tipo="ricetta", documento_id="ricetta-001", numero=1):
    ps = tuple(p if isinstance(p, Paragraph) else Paragraph(p) for p in paragrafi)
    return Document(tipo, documento_id, numero, "Titolo", "Capitolo", ps)


def par(n, car="a"):
    """Paragrafo di n caratteri, una sola frase."""
    return car * (n - 1) + "."


def frasi(n_frasi, lung=100):
    """Paragrafo di frasi lunghe `lung` caratteri ciascuna (separatore incluso)."""
    return " ".join(("%02d" % i) + "x" * (lung - 4) + "." for i in range(n_frasi))


def test_documento_corto_un_chunk():
    d = doc("a" * 99 + ".", "b" * 99 + ".")
    chunks = chunk_document(d, 1200, 200)
    assert len(chunks) == 1
    assert chunks[0].testo == d.paragrafi[0].testo + "\n\n" + d.paragrafi[1].testo
    assert chunks[0].n_chunk == 1
    assert chunks[0].posizione == 0


def test_limite_rispettato():
    testo = ESTRATTO.read_bytes().decode("utf-8").replace("\r\n", "\n")
    docs = parse_corpus(testo, chapters=CH, expected_recipes=7)
    ricetta7 = [d for d in docs if d.numero == 7][0]
    chunks = chunk_document(ricetta7, 300, 60)
    assert len(chunks) > 1
    assert all(len(c.testo) <= 300 for c in chunks)
    rnd = random.Random(42)
    for _ in range(30):
        ps = []
        for _ in range(rnd.randint(1, 8)):
            n = rnd.randint(1, 900)
            ps.append(" ".join(
                "w" * rnd.randint(1, 12) + rnd.choice([".", "", "", "!"])
                for _ in range(n // 6)
            ) or "x")
        for c in chunk_document(doc(*ps), 300, 60):
            assert len(c.testo) <= 300


def test_paragrafi_interi():
    d = doc(par(500), par(500), par(500))
    chunks = chunk_document(d, 1200, 0)
    assert [c.testo for c in chunks] == [
        par(500) + "\n\n" + par(500),
        par(500),
    ]


def test_riempimento_a_frasi():
    primo = frasi(3)  # 3 frasi da 100 -> 299 caratteri (< size/2)
    secondo = frasi(11)  # ~1099 caratteri
    d = doc(primo, secondo)
    chunks = chunk_document(d, 1200, 0)
    assert len(chunks) == 2
    # il primo chunk si riempie con frasi intere del secondo paragrafo
    assert len(chunks[0].testo) > 1000
    assert chunks[0].testo.startswith(primo + "\n\n")
    for c in chunks:
        assert c.testo[-1] in ".!?»;"
        assert len(c.testo) <= 1200


def test_elenco_diviso_alle_righe():
    righe = [f"{i:02d} " + "r" * 36 for i in range(40)]  # 39 caratteri
    d = doc(Paragraph("\n".join(righe), elenco=True))
    chunks = chunk_document(d, 400, 0)
    assert len(chunks) > 1
    visti = []
    for c in chunks:
        for riga in c.testo.split("\n"):
            assert riga in righe
            visti.append(riga)
    assert visti == righe


def test_frase_lunghissima():
    parole = ["parola%03d" % i for i in range(3000 // 10)]
    testo = " ".join(parole)
    chunks = chunk_document(doc(testo), 1200, 200)
    assert len(chunks) >= 3
    for c in chunks:
        assert len(c.testo) <= 1200
        assert all(p in parole for p in c.testo.split())


def test_overlap_frasi_intere():
    # 14 frasi da 100: due chunk; overlap 250 -> due frasi intere (199 ≤ 250)
    d = doc(frasi(14))
    chunks = chunk_document(d, 1200, 250)
    assert len(chunks) == 2
    inizio = chunks[1].testo[:199]
    assert inizio == frasi(14)[1000:1199]  # frasi 10 e 11 (da 0), le ultime di chunk 0
    assert chunks[0].testo.endswith(inizio)
    assert chunks[1].testo[200:].strip() != ""


def test_overlap_vuoto():
    lunga = "y" * 299 + "."
    d = doc(frasi(9) + " " + lunga + " " + frasi(5))
    chunks = chunk_document(d, 1200, 200)
    assert len(chunks) >= 2
    assert chunks[0].testo.endswith(lunga)
    assert chunks[1].testo.startswith("0")
    assert not chunks[1].testo.startswith(lunga)


def test_nessun_chunk_solo_overlap():
    casi = [
        doc(frasi(14)),
        doc(par(500, "a"), par(500, "b"), par(500, "c")),
        doc(frasi(3), frasi(11)),
        doc(" ".join("w%03d" % i for i in range(700))),
    ]
    for d in casi:
        chunks = chunk_document(d, 1200, 250)
        for prec, c in zip(chunks, chunks[1:]):
            assert not prec.testo.endswith(c.testo)
            assert c.testo != prec.testo


def test_deterministico():
    d = doc(frasi(30), frasi(3), par(900))
    assert chunk_document(d, 600, 100) == chunk_document(d, 600, 100)


def test_id_passaggio():
    r = Document("ricetta", "ricetta-089", 89, "Gnocchi", "Cap", (Paragraph("x."),))
    assert Chunk(r, 1, 2, "x.").id_passaggio == "89.1"
    i = Document("introduzione", "intro-piatti-di-pesce", None, "Intro", None, ())
    assert Chunk(i, 0, 1, "x.").id_passaggio == "intro-piatti-di-pesce.0"


def test_chunk_corpus_posizioni():
    d1 = doc(frasi(30), documento_id="ricetta-001", numero=1)
    d2 = doc("breve.", documento_id="ricetta-002", numero=2)
    chunks = chunk_corpus([d1, d2], 600, 100)
    for d in (d1, d2):
        suoi = [c for c in chunks if c.documento is d]
        assert [c.posizione for c in suoi] == list(range(len(suoi)))
        assert {c.n_chunk for c in suoi} == {len(suoi)}
    assert [c.documento for c in chunks if c.documento is d2] == [d2]


def test_contiene_dosi():
    testo = ESTRATTO.read_bytes().decode("utf-8").replace("\r\n", "\n")
    docs = {d.numero: d for d in parse_corpus(testo, chapters=CH, expected_recipes=7)
            if d.numero is not None}
    c3 = chunk_document(docs[3], 1200, 200)
    assert c3[0].contiene_dosi is True
    c2 = chunk_document(docs[2], 1200, 200)
    assert any("\n" in c.testo for c in c2)  # i versi
    assert not any(c.contiene_dosi for c in c2)
    c1 = chunk_document(docs[1], 1200, 200)
    assert not any(c.contiene_dosi for c in c1)


def test_contiene_dosi_overlap():
    righe = [f"{i:02d} " + "r" * 36 for i in range(10)]
    d = doc(Paragraph("\n".join(righe), elenco=True, dosi=True), "b" * 299 + ".")
    chunks = chunk_document(d, 450, 100)
    assert len(chunks) == 2
    assert chunks[0].contiene_dosi is True
    # il secondo chunk riprende le ultime righe dell'elenco come overlap
    assert chunks[1].testo.startswith(righe[-1]) or righe[-1] in chunks[1].testo
    assert chunks[1].contiene_dosi is True
