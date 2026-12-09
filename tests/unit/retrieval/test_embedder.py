"""Unit tests for `VoyageEmbedder` with a fake client: no key, no network, no cost."""

import io
from types import SimpleNamespace

import pytest
from PIL import Image

from nackshop.contracts.retrieval import Embedder
from nackshop.retrieval import embedder as embedder_module
from nackshop.retrieval.embedder import VoyageEmbedder


class RateLimitError(Exception):  # matched by name, as voyageai's own is
    pass


class FakeClient:
    """Records each request; returns 3-dimension vectors and fixed usage."""

    def __init__(self, fail_first: int = 0):
        self.requests: list[dict] = []
        self.fail_first = fail_first

    def multimodal_embed(self, inputs, model, input_type=None, output_dimension=None, **_):
        if self.fail_first:
            self.fail_first -= 1
            raise RateLimitError("slow down")
        self.requests.append(
            {
                "inputs": inputs,
                "model": model,
                "input_type": input_type,
                "output_dimension": output_dimension,
            }
        )
        return SimpleNamespace(
            embeddings=[[float(i), 1.0, 2.0] for i, _ in enumerate(inputs)],
            text_tokens=10 * len(inputs),
            image_pixels=0,
        )


def _jpeg(color=(200, 30, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(buffer, "JPEG")
    return buffer.getvalue()


def test_it_satisfies_the_embedder_contract():
    embedder = VoyageEmbedder(client=FakeClient(), dim=512)

    assert isinstance(embedder, Embedder)
    assert (embedder.model, embedder.dim) == ("voyage-multimodal-3.5", 512)


def test_documents_and_queries_use_their_input_types_and_the_dimension():
    client = FakeClient()
    embedder = VoyageEmbedder(client=client, dim=512)

    docs = embedder.embed_documents(["a", "b"])
    query = embedder.embed_query("c")

    assert len(docs) == 2 and len(query) == 3
    assert [r["input_type"] for r in client.requests] == ["document", "query"]
    assert all(r["output_dimension"] == 512 for r in client.requests)
    assert client.requests[0]["inputs"] == [["a"], ["b"]]  # one text per input
    assert embedder.usage()["texts_embedded"] == 3 and embedder.usage()["text_tokens"] == 30


def test_texts_are_sent_in_batches(monkeypatch):
    monkeypatch.setattr(embedder_module, "TEXT_BATCH", 2)
    client = FakeClient()
    embedder = VoyageEmbedder(client=client)

    vectors = embedder.embed_documents(["a", "b", "c", "d", "e"])

    assert len(vectors) == 5
    assert [len(r["inputs"]) for r in client.requests] == [2, 2, 1]


def test_many_queries_are_sent_in_batches_as_queries(monkeypatch):
    monkeypatch.setattr(embedder_module, "TEXT_BATCH", 2)
    client = FakeClient()
    embedder = VoyageEmbedder(client=client)

    vectors = embedder.embed_queries(["a", "b", "c"])

    assert len(vectors) == 3
    assert [r["input_type"] for r in client.requests] == ["query", "query"]
    assert [len(r["inputs"]) for r in client.requests] == [2, 1]
    assert embedder.usage()["texts_embedded"] == 3


def test_photos_are_sent_as_rgb_images_not_urls():
    client = FakeClient()
    embedder = VoyageEmbedder(client=client)

    embedder.embed_images([_jpeg(), _jpeg((0, 0, 255))])

    (request,) = client.requests
    images = [item[0] for item in request["inputs"]]
    assert all(isinstance(image, Image.Image) and image.mode == "RGB" for image in images)
    assert embedder.usage()["images_embedded"] == 2


def test_a_rate_limit_is_retried_with_backoff():
    sleeps: list[float] = []
    embedder = VoyageEmbedder(client=FakeClient(fail_first=2), sleep=sleeps.append)

    assert embedder.embed_query("hello")
    assert embedder.usage()["retries"] == 2 and len(sleeps) == 2
    assert sleeps[1] > sleeps[0]


def test_a_dropped_connection_is_retried():
    class APIConnectionError(Exception):  # matched by name, as voyageai's own is
        pass

    class Flaky(FakeClient):
        dropped = False

        def multimodal_embed(self, **kwargs):
            if not self.dropped:
                self.dropped = True  # fail once, then work
                raise APIConnectionError("bad record mac")
            return super().multimodal_embed(**kwargs)

    sleeps: list[float] = []
    embedder = VoyageEmbedder(client=Flaky(), sleep=sleeps.append)

    assert embedder.embed_query("hello")
    assert embedder.usage()["retries"] == 1 and len(sleeps) == 1


def test_other_errors_are_not_retried():
    class Broken:
        def multimodal_embed(self, **_):
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        VoyageEmbedder(client=Broken()).embed_query("x")


def test_it_needs_a_key_or_a_client():
    with pytest.raises(ValueError, match="api_key"):
        VoyageEmbedder()
