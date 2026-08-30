from app.analysis import analyze_transcript


def test_analyze_transcript_detects_high_confidence_past_tense_error() -> None:
    candidates = analyze_transcript("Yesterday, I goed to the museum.")

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.pattern_key == "verb_tense:go:past"
    assert candidate.original_span.lower() == "goed"
    assert candidate.correction == "went"
    assert candidate.confidence == 0.95


def test_analyze_transcript_ignores_correct_or_unrecognized_text() -> None:
    assert analyze_transcript("Yesterday, I went to the museum.") == []
    assert analyze_transcript("Can you explain this grammar point?") == []


def test_analyze_transcript_detects_additional_high_confidence_patterns() -> None:
    candidates = analyze_transcript("I has more better ideas now.")

    assert [candidate.pattern_key for candidate in candidates] == [
        "verb_agreement:i:have",
        "word_choice:comparative:better",
    ]
    assert [candidate.correction for candidate in candidates] == ["I have", "better"]
