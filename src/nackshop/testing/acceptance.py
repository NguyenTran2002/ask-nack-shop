"""Shared helpers for tests/acceptance/ (lead; read-only to seats). Imports pytest, so it is not
re-exported from `nackshop.testing`.

Seat tests call `skip_if_stub(target, ...)` first: while a target carries the setup-phase stub
marker, the test skips with a `STUB:` reason, which `make progress` counts as unfinished work.
"""

import pytest

from nackshop.contracts import STUB_SKIP_PREFIX, is_stub


def skip_if_stub(*targets: object) -> None:
    for target in targets:
        if is_stub(target):
            name = getattr(target, "__name__", type(target).__name__)
            pytest.skip(f"{STUB_SKIP_PREFIX} {name} is not implemented yet")
