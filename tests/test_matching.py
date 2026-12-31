"""Tests for the scoring rules in ai/matching.py. No models or database needed."""

import pytest

from ai.matching import DEFAULT_MATCH_THRESHOLD, MatchingEngine

engine = MatchingEngine()


def item(**overrides):
    base = {
        "title": "Black backpack",
        "description": "Black backpack with a red keychain",
        "category": "bag",
        "location": "Main auditorium",
        "item_timestamp": "2026-10-01T10:00:00Z",
        "image_embedding": [1.0, 0.0],
        "text_embedding": [1.0, 0.0],
    }
    return {**base, **overrides}


def test_identical_items_score_one():
    scores = engine.compute_match_score(item(), item())
    assert scores["confidence_score"] == 1.0


def test_weights_are_70_20_10():
    unrelated = [0.0, 1.0]
    only_image = engine.compute_match_score(item(), item(text_embedding=unrelated))
    only_text = engine.compute_match_score(item(), item(image_embedding=unrelated))
    # Metadata matches in both cases and adds its 0.10.
    assert only_image["confidence_score"] == pytest.approx(0.80)
    assert only_text["confidence_score"] == pytest.approx(0.30)


def test_missing_photo_falls_back_to_text_and_metadata():
    scores = engine.compute_match_score(item(image_embedding=None), item())
    assert scores["image_score"] == 0.0
    assert scores["confidence_score"] == 1.0


def test_pgvector_text_format_is_parsed():
    """pgvector returns embeddings as "[1,0]". Failing to parse that once meant
    image and text similarity never counted towards a match."""
    scores = engine.compute_match_score(item(image_embedding="[1.0,0.0]"), item())
    assert scores["image_score"] == 1.0


@pytest.mark.parametrize("bad", ["not a vector", "", [], ["x"]])
def test_unusable_embeddings_do_not_crash(bad):
    scores = engine.compute_match_score(item(image_embedding=bad), item())
    assert scores["image_score"] == 0.0


def test_different_length_embeddings_do_not_match():
    scores = engine.compute_match_score(item(image_embedding=[1.0, 0.0, 0.0]), item())
    assert scores["image_score"] == 0.0


@pytest.mark.parametrize(
    ("raw", "expected"), [(0.2, 0.0), (0.55, 0.0), (0.75, 0.5), (0.95, 1.0), (0.99, 1.0)]
)
def test_calibration_stretches_the_useful_band(raw, expected):
    assert engine._calibrate(raw, 0.55, 0.95) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("found_at", "expected"),
    [
        ("2026-10-01T20:00:00Z", 1.0),
        ("2026-10-03T10:00:00Z", 0.8),
        ("2026-10-06T10:00:00Z", 0.5),
        ("2026-10-20T10:00:00Z", 0.25),
        ("2026-12-25T10:00:00Z", 0.1),
        ("not a date", 0.0),
        (None, 0.0),
    ],
)
def test_time_score_drops_with_distance(found_at, expected):
    assert engine._time_similarity("2026-10-01T10:00:00Z", found_at) == expected


def test_location_ignores_case_and_ranks_overlap_higher():
    assert engine._location_similarity("Main Auditorium", "main auditorium ") == 1.0
    near = engine._location_similarity("Main auditorium", "Auditorium gate")
    far = engine._location_similarity("Main auditorium", "Hostel 5")
    assert near > far


def test_ranking_filters_sorts_and_limits():
    exact = item(id="exact")
    text_differs = item(id="text-differs", text_embedding=[0.0, 1.0])
    unrelated = item(
        id="unrelated",
        image_embedding=[0.0, 1.0],
        text_embedding=[0.0, 1.0],
        category="phone",
        location="Hostel 5",
    )
    ranked = engine.rank_matches(item(), [unrelated, text_differs, exact])
    assert [m["id"] for m in ranked] == ["exact", "text-differs"]
    assert all(m["confidence_score"] >= DEFAULT_MATCH_THRESHOLD for m in ranked)
    assert len(engine.rank_matches(item(), [exact] * 10, top_k=3)) == 3
