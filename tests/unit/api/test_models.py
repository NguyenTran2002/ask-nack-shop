import pytest
from pydantic import ValidationError

from nackshop.api.models import ChatRequest


def test_chat_request_needs_a_message_and_forbids_extras():
    request = ChatRequest(messages=[{"role": "user", "content": "hi"}])
    assert request.state is None and request.photo is None
    with pytest.raises(ValidationError):
        ChatRequest(messages=[])
    with pytest.raises(ValidationError):
        ChatRequest(messages=[{"role": "user", "content": "hi"}], partners=True)
    ChatRequest(messages=[{"role": "user", "content": "hi"}], state="s", photo="data:...")
