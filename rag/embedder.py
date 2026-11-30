"""Embedding dei testi con LM Studio (API compatibile OpenAI), a lotti."""

import openai

from assistant.llm import LMStudioUnavailable, list_models
from rag.chunking import Chunk


class EmbeddingError(Exception):
    """Errore previsto negli embedding (LM Studio, modello, risposta incoerente)."""


def _vettori(risposta) -> list[list[float]]:
    dati = getattr(risposta, "data", None)
    if not isinstance(dati, (list, tuple)):
        raise EmbeddingError("LM Studio ha restituito una risposta di embedding malformata.")
    if all(isinstance(getattr(item, "index", None), int) for item in dati):
        dati = sorted(dati, key=lambda item: item.index)
    vettori = []
    for item in dati:
        vettore = getattr(item, "embedding", None)
        if not isinstance(vettore, (list, tuple)):
            raise EmbeddingError("LM Studio ha restituito una risposta di embedding malformata.")
        vettori.append(list(vettore))
    return vettori


class LMStudioEmbedder:
    def __init__(self, base_url: str, model: str, timeout: float, batch_size: int, client=None):
        self.base_url = base_url
        self.model = model
        self.batch_size = batch_size
        self.client = client or openai.OpenAI(base_url=base_url, api_key="lm-studio", timeout=timeout)

    def embed(self, texts: list[str]) -> list[list[float]]:
        vettori: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            lotto = texts[i:i + self.batch_size]
            try:
                risposta = self.client.embeddings.create(model=self.model, input=lotto)
            except (openai.APIError, openai.APIConnectionError) as errore:
                raise EmbeddingError(
                    f"LM Studio non raggiungibile o errore negli embedding su {self.base_url}: {errore}"
                ) from errore
            nuovi = _vettori(risposta)
            if len(nuovi) != len(lotto):
                raise EmbeddingError(
                    f"LM Studio ha restituito {len(nuovi)} vettori per {len(lotto)} testi."
                )
            vettori.extend(nuovi)
        if len({len(v) for v in vettori}) > 1:
            raise EmbeddingError("LM Studio ha restituito vettori di dimensioni diverse.")
        return vettori


def check_embedding_model(base_url: str, model: str, timeout: float, list_models=list_models) -> None:
    try:
        disponibili = list_models(base_url, timeout)
    except LMStudioUnavailable as errore:
        raise EmbeddingError(str(errore)) from errore
    if model not in disponibili:
        elenco = ", ".join(disponibili) or "nessuno"
        raise EmbeddingError(
            f"Il modello di embedding «{model}» non risulta in LM Studio. Modelli disponibili: {elenco}."
        )


def document_text(chunk: Chunk, prefix: str, titolo_nel_testo: bool = False) -> str:
    if not titolo_nel_testo:
        return prefix + chunk.testo
    doc = chunk.documento
    intestazione = doc.titolo if doc.capitolo is None else f"{doc.titolo} — {doc.capitolo}"
    return prefix + f"{intestazione}\n\n{chunk.testo}"


def query_text(question: str, prefix: str) -> str:
    return prefix + question.strip()
