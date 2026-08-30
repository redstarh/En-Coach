"""OpenAI Responses client and strict parser for deferred LLM analysis."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID

from app.analysis import ErrorCandidate
from app.config import LLMSettings, get_llm_settings

ALLOWED_CATEGORIES = {
    "verb_tense",
    "article",
    "preposition",
    "word_order",
    "word_choice",
    "business_expression",
}
ALLOWED_SEVERITIES = {"low", "medium", "high"}


class LLMAnalysisError(RuntimeError):
    """Raised when a provider response is unavailable or unusable."""


@dataclass(frozen=True)
class LLMAnalysisResult:
    report_text: str
    candidates_by_utterance: dict[UUID, list[ErrorCandidate]]
    input_tokens: int
    output_tokens: int


class LLMAnalyzer(Protocol):
    """Provider boundary kept small so tests do not need network access."""

    def analyze(self, utterances: list[dict[str, Any]]) -> LLMAnalysisResult: ...


def _prompt_for(utterances: list[dict[str, Any]]) -> str:
    """Return the provider prompt with a JSON-only response contract."""
    serialized = json.dumps(
        [{"utterance_id": str(item["id"]), "transcript": item["transcript"]} for item in utterances],
        ensure_ascii=False,
    )
    return f"""You analyze English-learning utterances. Return JSON only, with this exact shape:
{{
  "report_text": "concise Korean text report",
  "findings": [
    {{
      "utterance_id": "uuid",
      "category": "verb_tense|article|preposition|word_order|word_choice|business_expression",
      "pattern_key": "stable reusable lower-case key",
      "target_form": "correct target form",
      "original_span": "incorrect source text",
      "correction": "short correction",
      "severity": "low|medium|high",
      "confidence": 0.0
    }}
  ]
}}
Only include clear, reusable learner errors. Do not invent an error when the text is correct.
Utterances:
{serialized}"""


def _response_text(payload: dict[str, Any]) -> str:
    """Extract text from current and compatibility-shaped Responses payloads."""
    output_text = payload.get("output_text")
    if isinstance(output_text, str) and output_text:
        return output_text

    fragments: list[str] = []
    for output in payload.get("output", []):
        for content in output.get("content", []):
            if content.get("type") in {"output_text", "text"}:
                text = content.get("text")
                if isinstance(text, str):
                    fragments.append(text)
    if fragments:
        return "".join(fragments)
    raise LLMAnalysisError("LLM response did not contain output text")


def _parse_result(
    text: str,
    allowed_utterance_ids: set[UUID],
    input_tokens: int,
    output_tokens: int,
) -> LLMAnalysisResult:
    """Validate untrusted model output before it reaches learning records."""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as error:
        raise LLMAnalysisError("LLM response was not valid JSON") from error

    report_text = payload.get("report_text")
    findings = payload.get("findings")
    if not isinstance(report_text, str) or not report_text.strip():
        raise LLMAnalysisError("LLM response did not provide report_text")
    if not isinstance(findings, list):
        raise LLMAnalysisError("LLM response did not provide a findings list")

    candidates_by_utterance: dict[UUID, list[ErrorCandidate]] = {}
    for finding in findings:
        if not isinstance(finding, dict):
            raise LLMAnalysisError("LLM finding was not an object")
        try:
            utterance_id = UUID(str(finding["utterance_id"]))
            confidence = float(finding["confidence"])
        except (KeyError, TypeError, ValueError) as error:
            raise LLMAnalysisError("LLM finding has invalid identifiers or confidence") from error
        if utterance_id not in allowed_utterance_ids:
            raise LLMAnalysisError("LLM finding references an utterance outside this run")

        category = finding.get("category")
        severity = finding.get("severity")
        fields = ("pattern_key", "target_form", "original_span", "correction")
        if category not in ALLOWED_CATEGORIES or severity not in ALLOWED_SEVERITIES:
            raise LLMAnalysisError("LLM finding has an unsupported category or severity")
        if not 0 <= confidence <= 1:
            raise LLMAnalysisError("LLM finding confidence is outside the allowed range")
        if any(not isinstance(finding.get(field), str) or not finding[field].strip() for field in fields):
            raise LLMAnalysisError("LLM finding has missing text fields")

        candidates_by_utterance.setdefault(utterance_id, []).append(
            ErrorCandidate(
                category=category,
                pattern_key=finding["pattern_key"].strip().lower(),
                target_form=finding["target_form"].strip(),
                original_span=finding["original_span"].strip(),
                correction=finding["correction"].strip(),
                severity=severity,
                confidence=confidence,
            )
        )

    return LLMAnalysisResult(
        report_text=report_text.strip(),
        candidates_by_utterance=candidates_by_utterance,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


class OpenAIResponsesAnalyzer:
    """Minimal stdlib client for an OpenAI-compatible Responses endpoint."""

    def __init__(self, settings: LLMSettings) -> None:
        self._settings = settings

    def analyze(self, utterances: list[dict[str, Any]]) -> LLMAnalysisResult:
        payload = {
            "model": self._settings.model,
            "input": _prompt_for(utterances),
            "max_output_tokens": self._settings.max_output_tokens,
        }
        request = Request(
            f"{self._settings.base_url}/responses",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._settings.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=60) as response:  # noqa: S310
                response_payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            raise LLMAnalysisError(f"LLM provider returned HTTP {error.code}") from error
        except (URLError, TimeoutError, json.JSONDecodeError) as error:
            raise LLMAnalysisError("LLM provider request failed") from error

        usage = response_payload.get("usage", {})
        input_tokens = int(usage.get("input_tokens", 0))
        output_tokens = int(usage.get("output_tokens", 0))
        return _parse_result(
            _response_text(response_payload),
            {item["id"] for item in utterances},
            input_tokens,
            output_tokens,
        )


def get_llm_analyzer() -> LLMAnalyzer:
    """Return the configured analyzer only when an operator enabled it."""
    settings = get_llm_settings()
    if not settings.enabled:
        raise LLMAnalysisError("LLM analysis is disabled")
    return OpenAIResponsesAnalyzer(settings)


def calculate_cost_usd(
    input_tokens: int,
    output_tokens: int,
    settings: LLMSettings,
) -> float:
    """Calculate a model-configured cost without logging the model payload."""
    return round(
        (
            input_tokens * settings.input_cost_per_million_usd
            + output_tokens * settings.output_cost_per_million_usd
        )
        / 1_000_000,
        6,
    )


def maximum_possible_cost_usd(
    utterances: list[dict[str, Any]],
    settings: LLMSettings,
) -> float:
    """Reserve a conservative upper bound before sending learner data externally.

    UTF-8 bytes are a safe upper bound for token count under byte-based
    tokenizers. The configured response cap bounds the output portion.
    """
    input_token_upper_bound = len(_prompt_for(utterances).encode("utf-8"))
    return calculate_cost_usd(
        input_token_upper_bound,
        settings.max_output_tokens,
        settings,
    )
