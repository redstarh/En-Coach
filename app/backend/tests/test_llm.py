from __future__ import annotations

from uuid import UUID

import pytest

from app.llm import (
    LLMAnalysisError,
    _parse_result,
    calculate_cost_usd,
    maximum_possible_cost_usd,
)
from app.config import LLMSettings

UTTERANCE_ID = UUID("00000000-0000-0000-0000-000000000100")
OTHER_UTTERANCE_ID = UUID("00000000-0000-0000-0000-000000000101")


def test_llm_result_parser_accepts_valid_reusable_finding() -> None:
    result = _parse_result(
        f"""{{
          "report_text": "동사 과거형을 복습하세요.",
          "findings": [{{
            "utterance_id": "{UTTERANCE_ID}",
            "category": "verb_tense",
            "pattern_key": "verb_tense:go:past",
            "target_form": "went",
            "original_span": "goed",
            "correction": "went",
            "severity": "medium",
            "confidence": 0.95
          }}]
        }}""",
        {UTTERANCE_ID},
        100,
        50,
    )

    assert result.report_text == "동사 과거형을 복습하세요."
    assert result.input_tokens == 100
    assert result.candidates_by_utterance[UTTERANCE_ID][0].correction == "went"


def test_llm_result_parser_rejects_a_finding_for_another_run() -> None:
    with pytest.raises(LLMAnalysisError, match="outside this run"):
        _parse_result(
            f"""{{
              "report_text": "report",
              "findings": [{{
                "utterance_id": "{OTHER_UTTERANCE_ID}",
                "category": "verb_tense",
                "pattern_key": "verb_tense:go:past",
                "target_form": "went",
                "original_span": "goed",
                "correction": "went",
                "severity": "medium",
                "confidence": 0.95
              }}]
            }}""",
            {UTTERANCE_ID},
            0,
            0,
        )


def test_cost_uses_model_price_configuration() -> None:
    settings = LLMSettings(
        enabled=True,
        api_key="not-used",
        model="test-model",
        base_url="https://example.test",
        daily_budget_usd=100,
        input_cost_per_million_usd=2,
        output_cost_per_million_usd=8,
        max_output_tokens=100,
    )

    assert calculate_cost_usd(1_000_000, 500_000, settings) == 6.0


def test_maximum_cost_reserves_the_configured_output_cap() -> None:
    settings = LLMSettings(
        enabled=True,
        api_key="not-used",
        model="test-model",
        base_url="https://example.test",
        daily_budget_usd=100,
        input_cost_per_million_usd=1,
        output_cost_per_million_usd=10,
        max_output_tokens=2_000,
    )

    assert maximum_possible_cost_usd(
        [{"id": UTTERANCE_ID, "transcript": "I goed yesterday."}],
        settings,
    ) >= 0.02
