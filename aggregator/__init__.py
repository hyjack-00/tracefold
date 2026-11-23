"""Semantic aggregation & validation package."""
from .hierarchy import build_baseline_hierarchy, determine_depth, validate_hierarchy
from .semantic_merge import apply_semantic_overlay

__all__ = [
    "build_baseline_hierarchy",
    "determine_depth",
    "validate_hierarchy",
    "apply_semantic_overlay",
]
