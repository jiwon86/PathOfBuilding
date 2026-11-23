"""The error the discovery raises when it cannot do what was asked."""

from __future__ import annotations


class DiscoverError(Exception):
    """What was asked cannot be measured: no character to measure it on, say."""
