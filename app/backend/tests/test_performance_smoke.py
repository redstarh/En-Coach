from scripts.run_performance_smoke import percentile


def test_percentile_uses_a_stable_nearest_rank() -> None:
    assert percentile([1, 2, 3, 4, 5], 0.50) == 3
    assert percentile([1, 2, 3, 4, 5], 0.95) == 5
