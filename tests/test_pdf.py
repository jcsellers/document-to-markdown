import random

from doc_to_markdown.pdf import _crossings  # pyright: ignore[reportPrivateUsage]


def test_crossings_match_the_direct_count() -> None:
    rng = random.Random(7)
    for _ in range(50):
        spans: list[tuple[float, float]] = []
        for _ in range(rng.randint(0, 60)):
            a = rng.uniform(0, 600)
            spans.append((a, a + rng.choice([0.0, 0.5, 1.0, rng.uniform(0, 200)])))
        spans += [(200.0, 201.0), (199.5, 300.0), (180.0, 180.0)]  # whole-number edges
        xs = range(180, 421)
        assert _crossings(spans, xs) == {x: sum(1 for a, b in spans if a < x < b) for x in xs}
