"""Errors for the data-quality monitor."""

from __future__ import annotations


class DataQualityError(Exception):
    """Base error for the data-quality monitor."""


class ValidationError(DataQualityError):
    """A value, rule, or definition failed validation."""


class NotFoundError(DataQualityError):
    """A named dataset, rule, incident, or run does not exist."""


class ConflictError(DataQualityError):
    """The requested state change conflicts with current state."""


class ApprovalError(DataQualityError):
    """A deliberate human action (e.g. incident resolution) was refused."""
