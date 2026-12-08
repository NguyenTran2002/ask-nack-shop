import time
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import BaseModel

from nackshop.api.redact import ID_KEYS, redact_obj, redact_pii


def test_redact_pii_keeps_store_facts():
    assert (
        redact_pii("mail me at a.b@x.com or (312) 555-0199 or +44 20 7946 0958")
        == "mail me at [EMAIL] or [PHONE] or [PHONE]"
    )
    for keep in ("$1,299.99", "B07Y45KHTS", "12 x 18 inches", "2020 listing", "ages 3-10"):
        assert redact_pii(keep) == keep


@pytest.mark.parametrize(
    "text",
    ["jane.doe@example.com", "312-555-0199", "312.555.0199", "3125550199", "+1 312 555 0199"],
)
def test_redact_pii_forms(text):
    out = redact_pii(f"Contact me at {text} please")
    assert text not in out and ("[EMAIL]" in out or "[PHONE]" in out)


def test_id_fields_survive_redaction():
    doc = {
        "events": [{"type": "citation", "product_id": "1604189274"}],
        "messages": [{"role": "user", "content": "call 1604189274"}],
    }
    out = redact_obj(doc)
    assert out["events"][0]["product_id"] == "1604189274"
    assert out["messages"][0]["content"] == "call [PHONE]"
    cited = redact_obj(
        {"messages": [{"role": "assistant", "content": "x", "citations": ["1604189274"]}]}
    )
    assert cited["messages"][0]["citations"] == ["1604189274"]


def test_every_id_key_keeps_its_string_and_its_lists():
    for key in ID_KEYS:
        assert redact_obj({key: "1604189274"}) == {key: "1604189274"}
        assert redact_obj({key: ["1604189274", "1452154325"]}) == {
            key: ["1604189274", "1452154325"]
        }


def test_redact_obj_walks_nested_containers_without_mutating():
    doc = {"a": [{"q": "me@x.com"}, ("312-555-0199",)], "n": 3, "none": None, "ok": True}
    out = redact_obj(doc)
    assert out == {"a": [{"q": "[EMAIL]"}, ("[PHONE]",)], "n": 3, "none": None, "ok": True}
    assert doc["a"][0]["q"] == "me@x.com"


def test_redact_obj_custom_keep_keys():
    assert redact_obj({"sku": "3125550199", "q": "3125550199"}, keep_keys=frozenset({"sku"})) == {
        "sku": "3125550199",
        "q": "[PHONE]",
    }


@pytest.mark.parametrize(
    "token",
    [
        "a" * 40_000,
        "1" * 40_000,
        "a." * 20_000,
        "a@" * 20_000,
        "a@b." * 10_000,
        "1 " * 20_000,
        "1-" * 20_000,
        "+1" * 20_000,
    ],
)
def test_redaction_is_linear_on_a_long_unbroken_token(token):
    start = time.perf_counter()
    redact_pii(token)
    assert time.perf_counter() - start < 0.2


def test_a_long_email_local_part_is_still_redacted_in_its_valid_tail():
    assert redact_pii("a" * 64 + "@x.com") == "[EMAIL]"


class _Event(BaseModel):
    type: str
    product_id: str
    note: str


def test_redact_obj_dumps_pydantic_models_and_keeps_their_ids():
    out = redact_obj({"events": [_Event(type="x", product_id="1604189274", note="me@x.com")]})
    assert out == {"events": [{"type": "x", "product_id": "1604189274", "note": "[EMAIL]"}]}


def test_redact_obj_fails_closed_on_types_it_cannot_see_into():
    for value in (b"me@x.com", {"me@x.com"}, object(), Path("me@x.com")):
        with pytest.raises(TypeError):
            redact_obj({"note": value})
    assert redact_obj([1, 2.5, True, None]) == [1, 2.5, True, None]


def test_redact_obj_passes_values_that_cannot_carry_pii():
    values = [datetime(2026, 12, 8, tzinfo=UTC), date(2026, 12, 8), Decimal("1.50"), uuid4()]
    doc = {"created_at": values[0], "nested": [{"d": values[1]}, values[2], values[3]]}
    assert redact_obj(doc) == doc
