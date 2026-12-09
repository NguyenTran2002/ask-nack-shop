"""Shared helpers of the API's acceptance tests: the `serve` fixture, which starts the app over a
kit, and the helpers both endpoints' tests use. Test modules import the helpers with
`from tests.acceptance.api.conftest import ...` (the same module object pytest loaded)."""

from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from nackshop.api.app import create_app
from nackshop.api.sse import parse_sse
from nackshop.api.store import MemoryTraceStore, TraceStore
from nackshop.contracts.events import ErrorEvent
from nackshop.testing.services import Kit


def msgs(*texts: str) -> list[dict]:
    """Alternating user and assistant messages, the user's first."""
    return [
        {"role": "user" if i % 2 == 0 else "assistant", "content": text}
        for i, text in enumerate(texts)
    ]


@dataclass
class Api:
    """A running app, the kit it runs on, and where its traces go."""

    client: TestClient
    kit: Kit
    traces: TraceStore

    def post(self, path: str, *texts: str, **body):
        """`texts` as alternating messages; a `/api/partners` request ends with the Partners
        press, as the web client sends it."""
        messages = msgs(*texts)
        if path == "/api/partners":
            messages.append({"role": "user", "content": "", "kind": "partners"})
        return self.client.post(path, json={"messages": messages, **body})

    def chat(self, *texts: str, **body):
        return self.post("/api/chat", *texts, **body)

    def partners(self, *texts: str, **body):
        return self.post("/api/partners", *texts, **body)


@pytest.fixture
def serve() -> Iterator[Callable[..., Api]]:
    """Starts the app over a kit, inside `with TestClient(...)`, so the lifespan runs and the
    budget is read before the first request. Traces go to a fresh `MemoryTraceStore` unless a
    store is given."""
    with ExitStack() as stack:

        def start(kit: Kit, traces: TraceStore | None = None) -> Api:
            traces = MemoryTraceStore() if traces is None else traces
            app = create_app(settings=kit.settings, services=kit.services, traces=traces)
            return Api(stack.enter_context(TestClient(app)), kit, traces)

        yield start


def types(events) -> list[str]:
    return [e.type for e in events]


def refused(resp, status: int, code: str) -> ErrorEvent:
    """The response is one `error` event, sent as an SSE body with its status."""
    assert resp.status_code == status
    assert resp.headers["content-type"].startswith("text/event-stream")
    [event] = parse_sse(resp.text)
    assert event.type == "error" and event.code == code
    return event


def state_of(resp) -> str:
    """The signed state token a streamed turn returned."""
    [state] = [e for e in parse_sse(resp.text) if e.type == "state"]
    return state.state
