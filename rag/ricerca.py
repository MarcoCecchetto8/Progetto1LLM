"""Ricerca nel ricettario: python -m rag.ricerca "domanda" [--capitolo NOME] [--k N]."""

import argparse
import os
import sys
from dataclasses import dataclass

from dotenv import load_dotenv

from assistant.config import ConfigError
from rag.config import load_rag_settings
from rag.corpus import normalize_chapter
from rag.embedder import EmbeddingError, query_text
from rag.index import ChunkIndex, CollectionMissing, QdrantUnavailable
from rag.servizi import CollectionMismatch, build_services, check_meta

MAX_TOP_K = 10
DEFAULT_TOP_K = 5


class SearchError(Exception):
    pass


@dataclass(frozen=True)
class Risultato:
    rango: int
    score: float
    id_passaggio: str
    documento_id: str
    tipo: str
    numero: int | None
    titolo: str
    capitolo: str | None
    posizione: int
    n_chunk: int
    testo: str
    fonte: str
    contiene_dosi: bool = False


@dataclass(frozen=True)
class EsitoRicerca:
    risultati: list[Risultato]
    k: int
    nota: str = ""


class Ricercatore:
    def __init__(
        self, embedder, index: ChunkIndex, prefisso_documento: str, prefisso_domanda: str
    ):
        self.embedder = embedder
        self.index = index
        self.prefisso_documento = prefisso_documento
        self.prefisso_domanda = prefisso_domanda

    def cerca(
        self,
        domanda: str,
        k: int = DEFAULT_TOP_K,
        capitolo: str | None = None,
        solo_dosi: bool = False,
    ) -> EsitoRicerca:
        if not domanda.strip():
            raise SearchError("La domanda è vuota.")
        if k < 1:
            raise SearchError("k deve essere almeno 1.")
        nota = ""
        if k > MAX_TOP_K:
            nota = f"k ridotto da {k} a {MAX_TOP_K} (massimo consentito)."
            k = MAX_TOP_K
        if capitolo is not None:
            try:
                capitolo = normalize_chapter(capitolo)
            except ValueError as error:
                raise SearchError(str(error)) from error
        trovata = self.index.meta()
        if trovata is None:
            raise CollectionMissing(
                f"La collezione {self.index.collection} non esiste: "
                "esegui python -m rag.ingest."
            )
        check_meta(
            trovata,
            self.embedder.model,
            self.prefisso_documento,
            self.prefisso_domanda,
            self.index.collection,
        )
        vettore = self.embedder.embed([query_text(domanda, self.prefisso_domanda)])[0]
        trovati = self.index.search(vettore, k, capitolo, solo_dosi)
        risultati = [
            Risultato(
                rango=i,
                score=score,
                id_passaggio=p["id_passaggio"],
                documento_id=p["documento_id"],
                tipo=p["tipo"],
                numero=p["numero"],
                titolo=p["titolo"],
                capitolo=p["capitolo"],
                posizione=p["posizione"],
                n_chunk=p["n_chunk"],
                testo=p["testo"],
                fonte=p["fonte"],
                contiene_dosi=bool(p.get("contiene_dosi", False)),
            )
            for i, (score, p) in enumerate(trovati, start=1)
        ]
        return EsitoRicerca(risultati, k, nota)


def format_esito(esito: EsitoRicerca) -> str:
    blocchi = [esito.nota] if esito.nota else []
    for r in esito.risultati:
        nome = f"{r.numero}. {r.titolo}" if r.numero is not None else r.titolo
        blocchi.append(
            f"[{r.rango}] score {r.score:.3f}  {r.id_passaggio}\n"
            f"{nome} - {r.capitolo or 'senza capitolo'} "
            f"(passaggio {r.posizione + 1}/{r.n_chunk})\n{r.testo}"
        )
    if not esito.risultati:
        blocchi.append("Nessun risultato.")
    return "\n\n".join(blocchi)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        prog="python -m rag.ricerca", description="Cerca nel ricettario."
    )
    parser.add_argument("domanda")
    parser.add_argument("--capitolo", default=None, help="limita a un capitolo")
    parser.add_argument("--k", type=int, default=DEFAULT_TOP_K)
    parser.add_argument(
        "--solo-dosi", action="store_true", help="solo passaggi con elenco di dosi"
    )
    args = parser.parse_args(argv)
    load_dotenv()
    try:
        settings = load_rag_settings(os.environ)
        embedder, index = build_services(settings)
        esito = Ricercatore(
            embedder, index, settings.prefix_documento, settings.prefix_domanda
        ).cerca(args.domanda, args.k, args.capitolo, args.solo_dosi)
    except (
        ConfigError,
        EmbeddingError,
        QdrantUnavailable,
        CollectionMismatch,
        CollectionMissing,
        SearchError,
    ) as error:
        print(error, file=sys.stderr)
        return 1
    print(format_esito(esito))
    return 0


if __name__ == "__main__":
    sys.exit(main())
