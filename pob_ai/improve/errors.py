"""Errors applying a measured upgrade to a loaded build."""


class ImproveError(Exception):
    """The original build cannot be upgraded under the requested constraints."""
