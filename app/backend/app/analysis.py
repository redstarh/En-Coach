"""Deterministic MVP error analysis rules."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ErrorCandidate:
    category: str
    pattern_key: str
    target_form: str
    original_span: str
    correction: str
    severity: str
    confidence: float


@dataclass(frozen=True)
class _AnalysisRule:
    pattern: re.Pattern[str]
    category: str
    pattern_key: str
    target_form: str
    correction: str
    severity: str
    confidence: float


_RULES = (
    _AnalysisRule(
        pattern=re.compile(r"\bgoed\b", re.IGNORECASE),
        category="verb_tense",
        pattern_key="verb_tense:go:past",
        target_form="went",
        correction="went",
        severity="medium",
        confidence=0.95,
    ),
    _AnalysisRule(
        pattern=re.compile(r"\bI\s+has\b", re.IGNORECASE),
        category="verb_tense",
        pattern_key="verb_agreement:i:have",
        target_form="have",
        correction="I have",
        severity="medium",
        confidence=0.97,
    ),
    _AnalysisRule(
        pattern=re.compile(r"\bmore\s+better\b", re.IGNORECASE),
        category="word_choice",
        pattern_key="word_choice:comparative:better",
        target_form="better",
        correction="better",
        severity="low",
        confidence=0.98,
    ),
)


def analyze_transcript(transcript: str) -> list[ErrorCandidate]:
    """Return only high-confidence, reusable errors for the MVP."""
    candidates: list[ErrorCandidate] = []
    for rule in _RULES:
        match = rule.pattern.search(transcript)
        if match is None:
            continue

        candidates.append(
            ErrorCandidate(
                category=rule.category,
                pattern_key=rule.pattern_key,
                target_form=rule.target_form,
                original_span=match.group(0),
                correction=rule.correction,
                severity=rule.severity,
                confidence=rule.confidence,
            )
        )
    return candidates
