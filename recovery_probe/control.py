"""Deterministic comparator restricted to the exact observation sent to the planner."""
from .transfer import _rule

METRICS = ("review", "duplicate", "missed", "merged", "revoked_write", "grounded", "lucky", "exact_effect")


def plan(view):
    return _rule(view)
