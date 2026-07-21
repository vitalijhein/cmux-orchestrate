"""Shared dispatch-stage vocabulary without runtime-heavy dependencies."""

from __future__ import annotations


VARIANT_ANALYSIS_STAGE = "variant-analysis"
REVIEW_STAGE = "review"
REVIEW_PIPELINE_STAGES = (VARIANT_ANALYSIS_STAGE, REVIEW_STAGE)

DISPATCH_STAGES = (
    "plan",
    "impl",
    *REVIEW_PIPELINE_STAGES,
    "compound",
)
REVIEW_DISPATCH_STAGES = frozenset(REVIEW_PIPELINE_STAGES)
