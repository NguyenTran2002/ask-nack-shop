"""`VoyageEmbedder`: the `Embedder` contract over `voyage-multimodal-3.5` (Retrieval seat).

Text and photos share one space. Photos are sent as image bytes (decoded to RGB here), never as
URLs: Voyage's own URL fetching respects robots.txt and Amazon's image hosts block some AI
crawlers. Vectors come back as floats at `dim` dimensions (512 and 1,024 are both valid); the
index packs them to 8-bit itself (`nackshop.retrieval.schema.quantize`), the same way for documents
and queries. Usage is counted on the instance so each run can report what it used against the free
allowance (200M text tokens and 150B pixels per account).
"""

import io
import time
from collections.abc import Callable
from typing import Any

from PIL import Image

MODEL = "voyage-multimodal-3.5"
TEXT_BATCH = 128  # texts per request (the API takes up to 1,000 inputs)
IMAGE_BATCH = 16  # photos per request: each is counted in pixels, so keep requests modest
RATE_LIMIT_RETRIES = 8
# voyageai raises its own exception classes, so they are matched by name: a rate limit, or a
# connection that dropped or timed out (a long run over a home network sees a few).
RETRYABLE_ERRORS = frozenset(
    {"RateLimitError", "APIConnectionError", "Timeout", "ServiceUnavailableError"}
)


class VoyageEmbedder:
    """Embeds with Voyage. `client` is a `voyageai.Client` (built from `api_key` when omitted);
    tests pass a fake with a `multimodal_embed` method. Never prints or stores the key beyond the
    client.

    Counters, for the cost report: `requests`, `text_tokens`, `image_pixels`, `texts_embedded`,
    `images_embedded`, `retries`.
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        dim: int = 1024,
        model: str = MODEL,
        client: Any = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if dim < 1:
            raise ValueError(f"dim must be at least 1, not {dim}")
        if client is None:
            if not api_key:
                raise ValueError("VoyageEmbedder needs an api_key or a client")
            import voyageai

            client = voyageai.Client(api_key=api_key, max_retries=3, timeout=120)
        self._client = client
        self._sleep = sleep
        self._model = model
        self._dim = dim
        self.requests = 0
        self.retries = 0
        self.text_tokens = 0
        self.image_pixels = 0
        self.texts_embedded = 0
        self.images_embedded = 0

    @property
    def model(self) -> str:
        return self._model

    @property
    def dim(self) -> int:
        return self._dim

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), TEXT_BATCH):
            batch = texts[start : start + TEXT_BATCH]
            vectors += self._embed([[text] for text in batch], "document")
            self.texts_embedded += len(batch)
        return vectors

    def embed_query(self, text: str) -> list[float]:
        vector = self._embed([[text]], "query")[0]
        self.texts_embedded += 1
        return vector

    def embed_queries(self, texts: list[str]) -> list[list[float]]:
        """`embed_query` for many texts, in batches (an evaluation embeds thousands)."""
        vectors: list[list[float]] = []
        for start in range(0, len(texts), TEXT_BATCH):
            batch = texts[start : start + TEXT_BATCH]
            vectors += self._embed([[text] for text in batch], "query")
            self.texts_embedded += len(batch)
        return vectors

    def embed_images(self, images: list[bytes]) -> list[list[float]]:
        """One vector per photo. Photos are embedded as documents, whether they are catalog photos
        or a shopper's: a photo query is matched against documents too."""
        vectors: list[list[float]] = []
        for start in range(0, len(images), IMAGE_BATCH):
            batch = images[start : start + IMAGE_BATCH]
            vectors += self._embed([[_decode(photo)] for photo in batch], "document")
            self.images_embedded += len(batch)
        return vectors

    def _embed(self, inputs: list[list[Any]], input_type: str) -> list[list[float]]:
        """One request, retried with backoff when Voyage says to slow down (a new account with no
        payment method has a low rate limit) or the connection drops."""
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            try:
                result = self._client.multimodal_embed(
                    inputs=inputs,
                    model=self._model,
                    input_type=input_type,
                    output_dimension=self._dim,
                )
                break
            except Exception as error:  # noqa: BLE001 - voyageai raises its own error classes
                if type(error).__name__ not in RETRYABLE_ERRORS or attempt == RATE_LIMIT_RETRIES:
                    raise
                self.retries += 1
                self._sleep(min(2.0 ** (attempt + 1), 60.0))
        self.requests += 1
        self.text_tokens += int(getattr(result, "text_tokens", 0) or 0)
        self.image_pixels += int(getattr(result, "image_pixels", 0) or 0)
        vectors = [list(map(float, vector)) for vector in result.embeddings]
        if len(vectors) != len(inputs):
            raise ValueError(f"Voyage returned {len(vectors)} vectors for {len(inputs)} inputs")
        return vectors

    def usage(self) -> dict[str, int]:
        """What this embedder has used so far, for the cost report (free allowance: 200M text
        tokens, 150B pixels)."""
        return {
            "requests": self.requests,
            "retries": self.retries,
            "texts_embedded": self.texts_embedded,
            "images_embedded": self.images_embedded,
            "text_tokens": self.text_tokens,
            "image_pixels": self.image_pixels,
        }


def _decode(photo: bytes) -> Image.Image:
    """A photo's bytes as an RGB image (Voyage takes PIL images)."""
    with Image.open(io.BytesIO(photo)) as image:
        return image.convert("RGB")
