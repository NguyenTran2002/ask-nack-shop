"""Shared contracts every area builds on: records, protocols, events (lead; read-only to seats).

Only the stub marker is re-exported here; import everything else from its submodule
(`nackshop.contracts.products`, `.colors`, `.ids`, ...).
"""

from nackshop.contracts.stub import STUB_ATTR, STUB_SKIP_PREFIX, is_stub, stub

__all__ = ["STUB_ATTR", "STUB_SKIP_PREFIX", "is_stub", "stub"]
