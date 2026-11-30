"""Ingestion del ricettario: python -m rag.ingest [--ricrea]."""

import argparse
import hashlib
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from qdrant_client import QdrantClient

from assistant.config import ConfigError
from rag.chunking import Chunk, chunk_corpus
from rag.config import RagSettings, load_rag_settings
from rag.corpus import FONTE, CorpusError, load_corpus
from rag.embedder import (
    EmbeddingError,
    LMStudioEmbedder,
    check_embedding_model,
    document_text,
)
from rag.index import ChunkIndex, CollectionMeta, QdrantUnavailable, point_id

ROOT = Path(__file__).resolve().parents[1]


class CollectionMismatch(Exception):
    pass


def check_meta(
    found: dict, expected_model: str, prefix_doc: str, prefix_query: str, collection: str
) -> None:
    if not found.get("modello_embedding"):
        raise CollectionMismatch(
            f"La collezione {collection} non ha i metadati del modello: "
            "riesegui l'ingestion con --ricrea"
        )
    if found.get("modello_embedding") != expected_model:
        raise CollectionMismatch(
            f"La collezione {collection} è stata creata con il modello "
            f"{found.get('modello_embedding')}: per cambiare modello "
            "riesegui l'ingestion con --ricrea"
        )
    if (
        found.get("prefisso_documento") != prefix_doc
        or found.get("prefisso_domanda") != prefix_query
    ):
        raise CollectionMismatch(
            f"La collezione {collection} è stata creata con i prefissi "
            f"documento '{found.get('prefisso_documento')}' e domanda "
            f"'{found.get('prefisso_domanda')}', ma quelli attuali sono "
            f"'{prefix_doc}' e '{prefix_query}': riesegui l'ingestion con --ricrea"
        )


def impronta(model: str, text: str) -> str:
    return hashlib.sha256(f"{model}\n{text}".encode("utf-8")).hexdigest()


def build_payload(chunk: Chunk, impronta: str) -> dict:
    doc = chunk.documento
    return {
        "tipo": doc.tipo,
        "documento_id": doc.documento_id,
        "numero": doc.numero,
        "titolo": doc.titolo,
        "capitolo": doc.capitolo,
        "posizione": chunk.posizione,
        "n_chunk": chunk.n_chunk,
        "id_passaggio": chunk.id_passaggio,
        "testo": chunk.testo,
        "contiene_dosi": chunk.contiene_dosi,
        "fonte": FONTE,
        "impronta": impronta,
    }


def indexed_text(chunk: Chunk, settings: RagSettings) -> str:
    return document_text(chunk, settings.prefix_documento, settings.titolo_nel_testo)


@dataclass
class IngestReport:
    chunk: int
    calcolati: int
    riusati: int
    prima: int
    dopo: int
    aggiunti: int
    aggiornati: int
    rimossi: int


def run_ingest(
    chunks: list[Chunk],
    embedder,
    index: ChunkIndex,
    settings: RagSettings,
    recreate: bool = False,
) -> IngestReport:
    found = index.meta()
    prima_ricreata = 0
    if recreate and found is not None:
        prima_ricreata = index.count()
        index.drop()
        found = None
    if found is not None:
        check_meta(
            found,
            embedder.model,
            settings.prefix_documento,
            settings.prefix_domanda,
            settings.collection,
        )
    if found is not None:
        index.ensure_indexes()
    esistenti = index.payloads() if found is not None else {}
    prima = len(esistenti) or prima_ricreata

    da_calcolare: list[tuple[str, str, dict]] = []
    da_aggiornare: list[tuple[str, dict]] = []
    riusati = 0
    for chunk in chunks:
        pid = point_id(chunk.id_passaggio)
        text = indexed_text(chunk, settings)
        imp = impronta(embedder.model, text)
        payload = build_payload(chunk, imp)
        attuale = esistenti.get(pid)
        if attuale is not None and attuale.get("impronta") == imp:
            riusati += 1
            if attuale != payload:
                da_aggiornare.append((pid, payload))
        else:
            da_calcolare.append((pid, text, payload))

    batch = settings.embedding_batch
    for i in range(0, len(da_calcolare), batch):
        lotto = da_calcolare[i : i + batch]
        vettori = embedder.embed([text for _, text, _ in lotto])
        if found is None:
            meta = CollectionMeta(
                embedder.model,
                len(vettori[0]),
                settings.prefix_documento,
                settings.prefix_domanda,
            )
            index.create(meta)
            found = meta.as_dict()
        elif len(vettori[0]) != found["dimensione"]:
            raise CollectionMismatch(
                f"I vettori hanno dimensione {len(vettori[0])} ma la collezione "
                f"{settings.collection} usa {found['dimensione']}: "
                "riesegui l'ingestion con --ricrea."
            )
        index.upsert(
            [(pid, v, payload) for (pid, _, payload), v in zip(lotto, vettori)]
        )

    index.set_payloads(da_aggiornare)
    prodotti = {point_id(c.id_passaggio) for c in chunks}
    in_eccesso = [pid for pid in esistenti if pid not in prodotti]
    index.delete(in_eccesso)
    dopo = index.count() if found is not None else 0
    nuovi = sum(pid not in esistenti for pid, _, _ in da_calcolare)
    return IngestReport(
        chunk=len(chunks),
        calcolati=len(da_calcolare),
        riusati=riusati,
        prima=prima,
        dopo=dopo,
        aggiunti=nuovi,
        aggiornati=len(da_calcolare) - nuovi + len(da_aggiornare),
        rimossi=len(in_eccesso),
    )


def build_services(settings: RagSettings) -> tuple[LMStudioEmbedder, ChunkIndex]:
    check_embedding_model(settings.base_url, settings.embedding_model, settings.timeout)
    embedder = LMStudioEmbedder(
        settings.base_url,
        settings.embedding_model,
        settings.timeout,
        settings.embedding_batch,
    )
    index = ChunkIndex(
        QdrantClient(url=settings.qdrant_url, check_compatibility=False),
        settings.collection,
        url=settings.qdrant_url,
    )
    return embedder, index


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        prog="python -m rag.ingest", description="Indicizza il ricettario in Qdrant."
    )
    parser.add_argument(
        "--ricrea",
        action="store_true",
        help="elimina e ricrea la collezione (unico modo per cambiare modello)",
    )
    args = parser.parse_args(argv)
    load_dotenv()
    try:
        settings = load_rag_settings(os.environ)
        corpus = Path(settings.corpus_file)
        if not corpus.is_absolute():
            corpus = ROOT / corpus
        docs = load_corpus(corpus)
        ricette = sum(d.tipo == "ricetta" for d in docs)
        capitoli = {d.capitolo for d in docs if d.capitolo}
        print(
            f"Corpus: {ricette} ricette, {len(docs) - ricette} introduzioni, "
            f"{len(capitoli)} capitoli"
        )
        chunks = chunk_corpus(docs, settings.chunk_size, settings.chunk_overlap)
        print(
            f"Chunk: {len(chunks)} (dimensione {settings.chunk_size}, "
            f"overlap {settings.chunk_overlap})"
        )
        embedder, index = build_services(settings)
        r = run_ingest(chunks, embedder, index, settings, recreate=args.ricrea)
    except (
        ConfigError,
        CorpusError,
        EmbeddingError,
        QdrantUnavailable,
        CollectionMismatch,
    ) as error:
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(
            "Ingestion interrotta: riesegui python -m rag.ingest; "
            "i lotti già salvati non vengono ricalcolati.",
            file=sys.stderr,
        )
        return 130
    print(f"Embedding calcolati: {r.calcolati}, riusati: {r.riusati}")
    print(
        f"Punti: prima {r.prima}, dopo {r.dopo} "
        f"(aggiunti {r.aggiunti}, aggiornati {r.aggiornati}, rimossi {r.rimossi})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
