"""Errors raised by the search layer."""

from __future__ import annotations


class SearchError(Exception):
    """A search cannot run on the build it was given; the message says what has to change."""
