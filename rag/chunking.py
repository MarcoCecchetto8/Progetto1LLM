"""Chunking dei documenti: paragrafi interi, frasi quando serve, overlap a frasi intere."""

import re
from dataclasses import dataclass

from rag.corpus import Document, Paragraph

_FINE_FRASE = re.compile(r"(?<=[.!?»;])(\s+)")

# Unità: (separatore che la precede, testo, utilizzabile come overlap, da riga di dosi).
_Unita = tuple[str, str, bool, bool]


@dataclass(frozen=True)
class Chunk:
    documento: Document
    posizione: int
    n_chunk: int
    testo: str
    contiene_dosi: bool = False

    @property
    def id_passaggio(self) -> str:
        if self.documento.numero is not None:
            return f"{self.documento.numero}.{self.posizione}"
        return f"{self.documento.documento_id}.{self.posizione}"


def _unita_paragrafo(p: Paragraph) -> list[tuple[str, str]]:
    """Frasi (o righe, per un elenco) con il separatore originale che le precede."""
    if p.elenco:
        return [("\n" if i else "", r) for i, r in enumerate(p.testo.split("\n"))]
    pezzi = _FINE_FRASE.split(p.testo)
    return [(pezzi[i - 1] if i else "", pezzi[i]) for i in range(0, len(pezzi), 2)]


def _parole(testo: str, size: int) -> list[str]:
    """Divide fra parole; una parola più lunga di size viene tagliata."""
    out = []
    for parola in testo.split():
        while len(parola) > size:
            out.append(parola[:size])
            parola = parola[size:]
        out.append(parola)
    return out


def _lunghezza(unita: list[_Unita]) -> int:
    if not unita:
        return 0
    return sum(len(u[1]) for u in unita) + sum(len(u[0]) for u in unita[1:])


def _testo(unita: list[_Unita]) -> str:
    return "".join(t if i == 0 else s + t for i, (s, t, _, _) in enumerate(unita))


def _overlap(unita: list[_Unita], overlap: int) -> list[_Unita]:
    """Ultime unità intere (frasi o righe) lunghe in tutto al più `overlap`."""
    presi: list[_Unita] = []
    for u in reversed(unita):
        if not u[2]:
            break
        if _lunghezza([u] + presi) > overlap:
            break
        presi.insert(0, u)
    return presi


def _testi_chunk(doc: Document, size: int, overlap: int) -> list[tuple[str, bool]]:
    chiusi: list[tuple[str, bool]] = []
    cur: list[_Unita] = []
    nuove = 0  # unità del chunk corrente che non sono overlap

    def chiudi() -> None:
        nonlocal cur, nuove
        if nuove > 0:
            chiusi.append((_testo(cur), any(u[3] for u in cur)))
            cur = _overlap(cur, overlap)
            nuove = 0

    for p in doc.paragrafi:
        testo = p.testo
        sep = "\n\n" if cur else ""
        # Passo 2: il paragrafo sta nel chunk corrente.
        if _lunghezza(cur) + len(sep) + len(testo) <= size:
            for i, (s, t) in enumerate(_unita_paragrafo(p)):
                cur.append((sep if i == 0 else s, t, True, p.dosi))
                nuove += 1
            continue
        # Passo 3: chunk corrente abbastanza lungo e paragrafo che sta da solo.
        if nuove > 0 and len(testo) <= size and _lunghezza(cur) >= size // 2:
            chiudi()
            if cur and _lunghezza(cur) + 2 + len(testo) > size:
                cur = []
            sep = "\n\n" if cur else ""
            for i, (s, t) in enumerate(_unita_paragrafo(p)):
                cur.append((sep if i == 0 else s, t, True, p.dosi))
                nuove += 1
            continue
        # Passo 4: il paragrafo si aggiunge a frasi (o righe, o parole).
        unita: list[_Unita] = []
        for i, (s, t) in enumerate(_unita_paragrafo(p)):
            s = "\n\n" if i == 0 else s
            if len(t) > size:
                for j, w in enumerate(_parole(t, size)):
                    unita.append((s if j == 0 else " ", w, False, p.dosi))
            else:
                unita.append((s, t, True, p.dosi))
        for s, t, ovl, ds in unita:
            if not cur:
                cur.append(("", t, ovl, ds))
                nuove += 1
            elif _lunghezza(cur) + len(s) + len(t) <= size:
                cur.append((s, t, ovl, ds))
                nuove += 1
            else:
                chiudi()
                if cur and _lunghezza(cur) + len(s) + len(t) > size:
                    cur = []
                cur.append((s if cur else "", t, ovl, ds))
                nuove += 1
    chiudi()
    return chiusi


def chunk_document(doc: Document, size: int, overlap: int) -> list[Chunk]:
    testi = _testi_chunk(doc, size, overlap)
    return [Chunk(doc, i, len(testi), t, d) for i, (t, d) in enumerate(testi)]


def chunk_corpus(docs: list[Document], size: int, overlap: int) -> list[Chunk]:
    return [c for d in docs for c in chunk_document(d, size, overlap)]
