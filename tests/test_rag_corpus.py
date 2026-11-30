from pathlib import Path

import pytest

from rag.corpus import (
    CHAPTERS,
    CorpusError,
    chapter_slug,
    load_corpus,
    normalize_chapter,
    parse_corpus,
)

# L'estratto in tests/data/artusi_estratto.txt contiene righe vere del ricettario
# (a capo CRLF come l'originale) con questi adattamenti, inseriti nella ricetta 2:
# una riga isolata «RICETTA A» (maiuscola interna), una riga «137. Mettete il
# composto…» (numero fuori sequenza), un paragrafo di versi rientrati di 6 spazi,
# una riga «————» e un «_corsivo_» (nella frase «Serve il brodo _balsamella_…»).
ESTRATTO = Path(__file__).parent / "data" / "artusi_estratto.txt"
CH = (
    ("BRODI, GELATINA E SUGHI", "Brodi, gelatina e sughi"),
    ("MINESTRE IN BRODO", "Minestre in brodo"),
)


@pytest.fixture(scope="module")
def testo():
    return ESTRATTO.read_bytes().decode("utf-8").replace("\r\n", "\n")


@pytest.fixture(scope="module")
def docs(testo):
    return parse_corpus(testo, chapters=CH, expected_recipes=7)


def _testi(doc):
    return [p.testo for p in doc.paragrafi]


def test_documenti_estratto(docs):
    assert len(docs) == 8
    assert [d.tipo for d in docs] == ["ricetta"] * 6 + ["introduzione", "ricetta"]
    assert docs[6].documento_id == "intro-minestre"
    assert docs[6].capitolo is None
    assert docs[6].titolo == "Introduzione: Minestre"
    assert docs[7].numero == 7
    assert docs[7].capitolo == "Minestre in brodo"
    assert docs[7].documento_id == "ricetta-007"
    assert docs[0].capitolo == "Brodi, gelatina e sughi"
    assert sum(len(t) for t in _testi(docs[7])) > 1200


def test_righe_interne_restano_testo(docs):
    testi = _testi(docs[1])
    assert "RICETTA A" in testi
    assert any(t.startswith("137. Mettete il composto") for t in testi)


def test_indice_e_appendice_esclusi(docs):
    assert not any("Brodo, 37" in t for d in docs for t in _testi(d))
    assert not any("APPENDICE" in t for d in docs for t in _testi(d))


def test_pulizia_paragrafi(docs):
    normali = [p for d in docs for p in d.paragrafi if not p.elenco]
    assert normali and all("\n" not in p.testo for p in normali)
    assert "Serve il brodo balsamella più denso." in _testi(docs[1])
    assert not any("_" in t for d in docs for t in _testi(d))
    assert not any("————" in t for d in docs for t in _testi(d))
    assert any("(vedi N. 323)" in t for t in _testi(docs[2]))


def test_elenco_dosi(docs):
    dosi = [p for p in docs[2].paragrafi if p.elenco and p.dosi]
    assert len(dosi) == 1
    righe = dosi[0].testo.split("\n")
    assert "Una zampa di vitella di latte, oppure grammi 150 di zampa di vitella." in righe
    versi = [p for p in docs[1].paragrafi if p.elenco and not p.dosi]
    assert len(versi) == 1
    assert versi[0].testo.split("\n") == [
        "Fan dieci miglia per un desinare,",
        "O che si faccia l'uffizio dei morti,",
        "Il salmo non finisce con la gloria.",
    ]


def test_corpus_ricetta_mancante(testo):
    senza = testo.replace("4. Sugo di carne\n", "", 1)
    with pytest.raises(CorpusError, match="Ricetta 4 "):
        parse_corpus(senza, chapters=CH, expected_recipes=7)


def test_corpus_capitolo_doppio(testo):
    doppio = testo.replace("MINESTRE IN BRODO\n", "MINESTRE IN BRODO\n\nMINESTRE IN BRODO\n", 1)
    with pytest.raises(CorpusError, match="Minestre in brodo"):
        parse_corpus(doppio, chapters=CH, expected_recipes=7)


def test_corpus_senza_marcatori(testo):
    senza = testo.replace("RICETTE\n", "", 1)
    with pytest.raises(CorpusError):
        parse_corpus(senza, chapters=CH, expected_recipes=7)


def test_load_corpus_bom_e_crlf(testo, docs, tmp_path):
    righe = testo.split("\n")
    # a capo misti per blocchi: CRLF, poi CR, poi LF (alternarli riga per riga sarebbe
    # ambiguo: un CR seguito da una riga vuota con LF diventa un solo a capo)
    n = len(righe) // 3

    def fine(i):
        return "\r\n" if i < n else "\r" if i < 2 * n else "\n"

    misto = "".join(r + fine(i) for i, r in enumerate(righe[:-1])) + righe[-1]
    percorso = tmp_path / "artusi.txt"
    percorso.write_bytes(b"\xef\xbb\xbf" + misto.encode("utf-8"))
    assert load_corpus(percorso, chapters=CH, expected_recipes=7) == docs


def test_load_corpus_mancante(tmp_path):
    with pytest.raises(CorpusError, match="data/artusi.txt"):
        load_corpus(tmp_path / "non_esiste.txt")


def test_chapter_slug():
    assert chapter_slug("Erbaggi e legumi") == "erbaggi-e-legumi"
    assert chapter_slug("Brodi, gelatina e sughi") == "brodi-gelatina-e-sughi"


def test_normalize_chapter_varianti():
    assert normalize_chapter("piatti di PESCE") == "Piatti di pesce"
    assert normalize_chapter(" Erbaggi e legumi ") == "Erbaggi e legumi"
    assert normalize_chapter("MINESTRE IN BRODO") == "Minestre in brodo"
    assert normalize_chapter("Fritti") == "Fritti"
    with pytest.raises(ValueError, match="Cose diverse"):
        normalize_chapter("Dolci")


def test_capitoli_23():
    assert len(CHAPTERS) == 23
    assert [n for _, n in CHAPTERS][:3] == [
        "Brodi, gelatina e sughi",
        "Minestre in brodo",
        "Minestre asciutte e di magro",
    ]
    assert CHAPTERS[-1] == ("COSE DIVERSE", "Cose diverse")
    assert all(riga == nome.upper() for riga, nome in CHAPTERS)


def test_marcatori_illustrazione_e_richiami_rimossi(docs, testo):
    assert "[Illustrazione" in testo and "[2]" in testo
    tutti = [t for d in docs for t in _testi(d)]
    assert not any("[Illustrazione" in t or "[2]" in t for t in tutti)
    ricetta7 = _testi(docs[7])
    assert any("forma a cappello. Ecco" in t for t in ricetta7)
    assert not any("Disco pei Cappelletti" in t or "nell'illustrazione originale" in t for t in ricetta7)


def test_parentesi_quadre_di_testo_restano():
    righe = "\n".join(
        [
            "*** START OF THE PROJECT GUTENBERG EBOOK X ***",
            "RICETTE",
            "1. Prova",
            "",
            "Testo con [nota] e un [Illustrazione] nel mezzo.",
            "",
            "APPENDICE",
        ]
    )
    d = parse_corpus(righe, chapters=(), expected_recipes=1)
    assert "[nota]" in d[0].paragrafi[0].testo
