"""Shared builders for tests of the agent and API (lead)."""

from nackshop.config import Settings


def make_settings(**overrides) -> Settings:
    """Settings with a fixed test state secret; an override may replace the secret."""
    return Settings(**{"state_secret": "test-secret-0123456789abcdef", **overrides})
