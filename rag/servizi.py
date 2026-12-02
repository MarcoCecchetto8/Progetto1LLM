"""Servizi condivisi del RAG: costruzione di embedder e indice, controllo dei metadati."""

from qdrant_client import QdrantClient

from rag.config import RagSettings
from rag.embedder import LMStudioEmbedder, check_embedding_model
from rag.index import ChunkIndex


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
