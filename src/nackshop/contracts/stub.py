"""The setup-phase stub marker.

A stub carries the marker until its owner lands the real implementation and removes the decorator.
Acceptance tests skip while their target is a stub, with a reason starting with STUB_SKIP_PREFIX;
`make progress` counts those skips as unfinished work, never as passes.
"""

STUB_ATTR = "__nackshop_stub__"
STUB_SKIP_PREFIX = "STUB:"


def stub[T](obj: T) -> T:
    """Mark a function or class as a setup-phase stub."""
    setattr(obj, STUB_ATTR, True)
    return obj


def is_stub(obj: object) -> bool:
    """True if `obj` (or, for an instance, its class) carries the stub marker."""
    return bool(getattr(obj, STUB_ATTR, False))
