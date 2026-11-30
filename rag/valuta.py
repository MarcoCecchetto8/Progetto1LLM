"""Valutazione della ricerca: python -m rag.valuta [--k N] [--filtri] [--out FILE]."""

import argparse
import json
import os
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from assistant.config import ConfigError
from rag.chunking import Chunk
from rag.config import load_rag_settings
from rag.corpus import Document
from rag.embedder import EmbeddingError, document_text
from rag.index import CollectionMissing, QdrantUnavailable
from rag.ingest import impronta
from rag.servizi import CollectionMismatch, build_services
from rag.ricerca import DEFAULT_TOP_K, MAX_TOP_K, Ricercatore, SearchError

DOMANDE_PREDEFINITE = Path(__file__).resolve().parent.parent / "config" / "domande_rag.json"


@dataclass(frozen=True)
class Domanda:
    domanda: str
    attese: list[str]
    capitolo: str | None = None
    solo_dosi: bool = False


@dataclass(frozen=True)
class RigaValutazione:
    numero: int
    domanda: str
    attese: list[str]
    posizione: int | None
    score_fonte: float | None
    score_migliore: float | None
    primo: str | None


def load_domande(path: Path) -> list[Domanda]:
    dati = json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        Domanda(
            d["domanda"],
            list(d["attese"]),
            d.get("capitolo"),
            bool(d.get("solo_dosi", False)),
        )
        for d in dati
    ]


def _filtri_ricerca(domanda: Domanda, filtri: bool) -> dict:
    """Filtri passati a cerca: unico punto in cui si decide capitolo e solo_dosi."""
    if not filtri:
        return {"capitolo": None, "solo_dosi": False}
    return {"capitolo": domanda.capitolo, "solo_dosi": domanda.solo_dosi}


def valuta(
    domande: list[Domanda],
    ricercatore: Ricercatore,
    k: int = DEFAULT_TOP_K,
    filtri: bool = False,
) -> list[RigaValutazione]:
    righe = []
    for numero, d in enumerate(domande, start=1):
        risultati = ricercatore.cerca(d.domanda, k, **_filtri_ricerca(d, filtri)).risultati
        trovato = next((r for r in risultati if r.documento_id in d.attese), None)
        righe.append(
            RigaValutazione(
                numero=numero,
                domanda=d.domanda,
                attese=list(d.attese),
                posizione=trovato.rango if trovato else None,
                score_fonte=trovato.score if trovato else None,
                score_migliore=risultati[0].score if risultati else None,
                primo=risultati[0].id_passaggio if risultati else None,
            )
        )
    return righe


def _media(valori: list[float]) -> float | None:
    return sum(valori) / len(valori) if valori else None


def riepilogo(righe: list[RigaValutazione]) -> dict:
    con = [r for r in righe if r.attese]
    senza = [r for r in righe if not r.attese]
    return {
        "trovate": sum(1 for r in con if r.posizione is not None),
        "con_risposta": len(con),
        "mrr": sum(1 / r.posizione for r in con if r.posizione) / len(con) if con else 0.0,
        "media_con": _media([r.score_migliore for r in con if r.score_migliore is not None]),
        "media_senza": _media([r.score_migliore for r in senza if r.score_migliore is not None]),
    }


def _num(valore: float | None) -> str:
    return "—" if valore is None else f"{valore:.3f}"


def tabella_markdown(righe: list[RigaValutazione], intestazione: dict[str, str]) -> str:
    testa = [f"- {chiave}: {valore}" for chiave, valore in intestazione.items()]
    tabella = [
        "| # | Domanda | Fonte attesa | Posizione | Score fonte | Score migliore | Primo risultato |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in righe:
        attese = ", ".join(r.attese) if r.attese else "—"
        if not r.attese:
            posizione = "—"
        else:
            posizione = str(r.posizione) if r.posizione is not None else "assente"
        tabella.append(
            f"| {r.numero} | {r.domanda} | {attese} | {posizione} | "
            f"{_num(r.score_fonte)} | {_num(r.score_migliore)} | {r.primo or '—'} |"
        )
    s = riepilogo(righe)
    fondo = [
        f"- Fonte trovata in {s['trovate']} su {s['con_risposta']} domande con risposta",
        f"- MRR: {s['mrr']:.3f}",
        f"- Score migliore medio, domande con risposta: {_num(s['media_con'])}",
        f"- Score migliore medio, domande senza risposta: {_num(s['media_senza'])}",
    ]
    return "\n".join([*testa, "", *tabella, "", *fondo]) + "\n"


def titolo_nell_indice(index, modello: str, prefisso_documento: str) -> bool:
    """Dice se i punti indicizzati hanno il titolo nel testo, confrontando le impronte."""
    payload = index.sample_payload()
    if payload is None:
        raise CollectionMissing(f"La collezione {index.collection} è vuota: esegui python -m rag.ingest.")
    doc = Document(
        payload["tipo"], payload["documento_id"], payload["numero"],
        payload["titolo"], payload["capitolo"], (),
    )
    chunk = Chunk(doc, payload["posizione"], payload["n_chunk"], payload["testo"])
    for con_titolo in (True, False):
        testo = document_text(chunk, prefisso_documento, con_titolo)
        if impronta(modello, testo) == payload.get("impronta"):
            return con_titolo
    raise CollectionMismatch(MSG_INDICE)


MSG_INDICE = (
    "L'indice non corrisponde alla configurazione attuale (titolo nel testo): "
    "riesegui python -m rag.ingest."
)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        prog="python -m rag.valuta", description="Valuta la ricerca sulle domande di prova."
    )
    parser.add_argument("--k", type=int, default=DEFAULT_TOP_K)
    parser.add_argument("--filtri", action="store_true", help="usa i filtri delle domande")
    parser.add_argument("--out", default=None, help="scrive la tabella in un file")
    args = parser.parse_args(argv)
    load_dotenv()
    try:
        settings = load_rag_settings(os.environ)
        domande = load_domande(DOMANDE_PREDEFINITE)
        embedder, index = build_services(settings)
        ricercatore = Ricercatore(
            embedder, index, settings.prefix_documento, settings.prefix_domanda
        )
        titolo = titolo_nell_indice(index, settings.embedding_model, settings.prefix_documento)
        if titolo != settings.titolo_nel_testo:
            raise CollectionMismatch(MSG_INDICE)
        righe = valuta(domande, ricercatore, args.k, args.filtri)
        k_usato = min(args.k, MAX_TOP_K)
        k_testo = str(k_usato) if k_usato == args.k else f"{k_usato} (richiesto {args.k})"
        intestazione = {
            "Modello": settings.embedding_model,
            "Collezione": settings.collection,
            "Punti": str(index.count()),
            "Dimensione e overlap": f"{settings.chunk_size} e {settings.chunk_overlap}",
            "Titolo nel testo": "sì" if titolo else "no",
            "k": k_testo,
            "Filtri": "sì" if args.filtri else "no",
            "Data": date.today().isoformat(),
        }
    except (
        ConfigError,
        EmbeddingError,
        QdrantUnavailable,
        CollectionMismatch,
        CollectionMissing,
        SearchError,
        OSError,
        ValueError,
        KeyError,
    ) as error:
        print(error, file=sys.stderr)
        return 1
    testo = tabella_markdown(righe, intestazione)
    if args.out:
        destinazione = Path(args.out)
        destinazione.parent.mkdir(parents=True, exist_ok=True)
        destinazione.write_text(testo, encoding="utf-8")
        print(f"Tabella scritta in {destinazione}")
    else:
        print(testo)
    return 0


if __name__ == "__main__":
    sys.exit(main())
