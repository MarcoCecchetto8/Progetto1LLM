import hashlib
import re

from rag.embedder import EmbeddingError


class FakeEmbedder:
    """Embedder finto e deterministico (md5, non hash()): conta le parole in 64 componenti."""

    model = "finto-embed"
    dim = 64

    def __init__(self, fail_on_call: int | None = None):
        self.calls: list[list[str]] = []
        self.fail_on_call = fail_on_call

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.fail_on_call == len(self.calls):
            raise EmbeddingError("Errore simulato negli embedding")
        return [self._vector(t) for t in texts]

    def _vector(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for parola in re.findall(r"\w+", text.lower()):
            v[int(hashlib.md5(parola.encode()).hexdigest(), 16) % self.dim] += 1.0
        if not any(v):
            v[0] = 1.0
        return v
