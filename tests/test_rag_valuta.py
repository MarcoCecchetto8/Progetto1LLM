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
