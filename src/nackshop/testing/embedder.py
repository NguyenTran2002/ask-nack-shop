"""`FakeEmbedder`: the `Embedder` contract with no key, no network and no cost."""

import hashlib

import numpy as np


class FakeEmbedder:
    """Deterministic unit vectors from the sha256 of the text (UTF-8) or of the photo bytes.

    Same input, same vector, across runs, machines and library versions (the vector is expanded
    from the hash with SHAKE-256, not a random generator). A query and a document with the same
    text get the same vector, and a photo searched with its own bytes matches itself exactly, so
    photo plumbing is tested for real. The vectors carry no meaning otherwise: tests check
    shapes, normalization, filters and ordering, never semantic quality. Counts its calls.
    """

    model = "fake"

    def __init__(self, dim: int = 1024):
        if dim < 1:
            raise ValueError(f"dim must be at least 1, not {dim}")
        self.dim = dim
        self.calls = 0  # embed_documents, embed_images and embed_query calls
        self.texts_embedded = 0
        self.images_embedded = 0

    def _vector(self, data: bytes) -> list[float]:
        seed = hashlib.sha256(data).digest()
        raw = np.frombuffer(hashlib.shake_256(seed).digest(4 * self.dim), dtype="<u4")
        vector = raw.astype(np.float64) / 2**32 - 0.5  # centred, so directions vary
        norm = np.linalg.norm(vector)
        if norm == 0:  # not reachable in practice; keeps the unit-norm promise anyway
            vector, norm = np.ones(self.dim), np.sqrt(self.dim)
        return (vector / norm).tolist()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        self.texts_embedded += len(texts)
        return [self._vector(text.encode("utf-8")) for text in texts]

    def embed_images(self, images: list[bytes]) -> list[list[float]]:
        self.calls += 1
        self.images_embedded += len(images)
        return [self._vector(bytes(image)) for image in images]

    def embed_query(self, text: str) -> list[float]:
        self.calls += 1
        self.texts_embedded += 1
        return self._vector(text.encode("utf-8"))
