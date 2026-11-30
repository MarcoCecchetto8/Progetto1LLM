"""Collezione Qdrant dei chunk: ID stabili, metadati, upsert, ricerca."""

import uuid
from dataclasses import asdict, dataclass
from functools import wraps

import httpx
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException

NAMESPACE = uuid.UUID("6f1c2b8e-4a53-4d0e-9c1a-5b7e3d2f8a41")


def point_id(id_passaggio: str) -> str:
    return str(uuid.uuid5(NAMESPACE, id_passaggio))


class QdrantUnavailable(Exception):
    pass


class CollectionMissing(Exception):
    pass


@dataclass(frozen=True)
class CollectionMeta:
    modello_embedding: str
    dimensione: int
    prefisso_documento: str
    prefisso_domanda: str

    def as_dict(self) -> dict:
        return asdict(self)


def _traduce_errori(metodo):
    @wraps(metodo)
    def wrapper(self, *args, **kwargs):
        try:
            return metodo(self, *args, **kwargs)
        except (ResponseHandlingException, httpx.HTTPError, ConnectionError) as exc:
            raise QdrantUnavailable(
                f"Qdrant non raggiungibile su {self.url}: "
                "controlla docker compose ps e QDRANT_URL."
            ) from exc

    return wrapper


class ChunkIndex:
    def __init__(self, client: QdrantClient, collection: str, url: str = ""):
        self.client = client
        self.collection = collection
        self.url = url

    @_traduce_errori
    def meta(self) -> dict | None:
        if not self.client.collection_exists(self.collection):
            return None
        info = self.client.get_collection(self.collection)
        return dict(info.config.metadata or {})

    @_traduce_errori
    def create(self, meta: CollectionMeta) -> None:
        self.client.create_collection(
            self.collection,
            vectors_config=models.VectorParams(
                size=meta.dimensione, distance=models.Distance.COSINE
            ),
            metadata=meta.as_dict(),
        )
        self._crea_indici()

    def _crea_indici(self) -> None:
        schemi = (
            ("capitolo", models.PayloadSchemaType.KEYWORD),
            ("tipo", models.PayloadSchemaType.KEYWORD),
            ("contiene_dosi", models.PayloadSchemaType.BOOL),
        )
        for campo, schema in schemi:
            self.client.create_payload_index(
                self.collection, field_name=campo, field_schema=schema
            )

    @_traduce_errori
    def ensure_indexes(self) -> None:
        """Crea gli indici sui campi di filtro in una collezione esistente (idempotente)."""
        self._crea_indici()

    @_traduce_errori
    def drop(self) -> None:
        if self.client.collection_exists(self.collection):
            self.client.delete_collection(self.collection)

    @_traduce_errori
    def payloads(self) -> dict[str, dict]:
        risultato: dict[str, dict] = {}
        offset = None
        while True:
            punti, offset = self.client.scroll(
                self.collection,
                limit=256,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            for p in punti:
                risultato[str(p.id)] = dict(p.payload or {})
            if offset is None:
                return risultato

    @_traduce_errori
    def sample_payload(self) -> dict | None:
        punti, _ = self.client.scroll(
            self.collection, limit=1, with_payload=True, with_vectors=False
        )
        return dict(punti[0].payload or {}) if punti else None

    @_traduce_errori
    def upsert(self, points: list[tuple[str, list[float], dict]]) -> None:
        if not points:
            return
        self.client.upsert(
            self.collection,
            points=[
                models.PointStruct(id=pid, vector=vettore, payload=payload)
                for pid, vettore, payload in points
            ],
        )

    @_traduce_errori
    def set_payloads(self, items: list[tuple[str, dict]]) -> None:
        for pid, payload in items:
            self.client.overwrite_payload(
                self.collection, payload=payload, points=[pid]
            )

    @_traduce_errori
    def delete(self, ids: list[str]) -> None:
        if not ids:
            return
        self.client.delete(
            self.collection, points_selector=models.PointIdsList(points=list(ids))
        )

    @_traduce_errori
    def count(self) -> int:
        return self.client.count(self.collection, exact=True).count

    @_traduce_errori
    def search(
        self,
        vector: list[float],
        k: int,
        capitolo: str | None = None,
        solo_dosi: bool = False,
    ) -> list[tuple[float, dict]]:
        if not self.client.collection_exists(self.collection):
            raise CollectionMissing(self.collection)
        condizioni = []
        if capitolo is not None:
            condizioni.append(
                models.FieldCondition(
                    key="capitolo", match=models.MatchValue(value=capitolo)
                )
            )
        if solo_dosi:
            condizioni.append(
                models.FieldCondition(
                    key="contiene_dosi", match=models.MatchValue(value=True)
                )
            )
        filtro = models.Filter(must=condizioni) if condizioni else None
        risposta = self.client.query_points(
            self.collection,
            query=vector,
            limit=k,
            query_filter=filtro,
            with_payload=True,
        )
        return [(p.score, dict(p.payload or {})) for p in risposta.points]
