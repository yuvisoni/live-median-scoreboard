"""
tests/test_median_engine.py

Comprehensive automated test suite and performance benchmark for:
  1. Manual heap operations (heap_push, heap_pop, sift_up, sift_down)
  2. MedianEngine correctness across edge cases, 32-bit limits, random streams, and 100,000+ scores
  3. Flask REST API endpoints (/api/add-score, /api/replay, /api/stats, /api/history, /api/clear)
  4. Performance comparison: Two-Heap Engine vs Repeated-Sorting Baseline
"""

import io
import os
import random
import sys
import time
import pytest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from median_engine import (
    INT32_MAX,
    INT32_MIN,
    MedianEngine,
    heap_pop,
    heap_push,
)
from app import app, baseline_repeated_sort_median


def reference_median_from_sorted(ordered_values):
    """Test-only helper to compute exact median of an already-sorted list."""
    n = len(ordered_values)
    mid = n // 2
    if n % 2 == 1:
        return ordered_values[mid]
    total_mid = ordered_values[mid - 1] + ordered_values[mid]
    return total_mid // 2 if total_mid % 2 == 0 else total_mid / 2


def assert_heap_invariants(engine):
    """Verify both Two-Heap structural and ordering invariants."""
    assert abs(engine.lower_size - engine.upper_size) <= 1
    assert len(engine.lower_half) == engine.lower_size
    assert len(engine.upper_half) == engine.upper_size

    # Verify min-heap property on upper_half
    for i in range(engine.upper_size):
        left = 2 * i + 1
        right = 2 * i + 2
        if left < engine.upper_size:
            assert engine.upper_half[i] <= engine.upper_half[left]
        if right < engine.upper_size:
            assert engine.upper_half[i] <= engine.upper_half[right]

    # Verify max-heap property (stored negated) on lower_half
    for i in range(engine.lower_size):
        left = 2 * i + 1
        right = 2 * i + 2
        if left < engine.lower_size:
            assert engine.lower_half[i] <= engine.lower_half[left]
        if right < engine.lower_size:
            assert engine.lower_half[i] <= engine.lower_half[right]

    # Verify cross-heap ordering invariant: max(lower) <= min(upper)
    if engine.lower_size > 0 and engine.upper_size > 0:
        assert -engine.lower_half[0] <= engine.upper_half[0]


def test_manual_heap_operations():
    heap = []
    size = 0
    for val in [10, 4, 15, -3, 7, 0, -10]:
        size = heap_push(heap, val, size)
    assert size == 7

    popped = []
    while size > 0:
        item, size = heap_pop(heap, size)
        popped.append(item)
    assert popped == [-10, -3, 0, 4, 7, 10, 15]

    with pytest.raises(IndexError):
        heap_pop(heap, 0)


def test_single_and_two_scores():
    eng = MedianEngine()
    assert eng.get_median() is None

    eng.add_score(42)
    assert_heap_invariants(eng)
    assert eng.total_scores == 1
    assert eng.get_median() == 42

    eng.add_score(43)
    assert_heap_invariants(eng)
    assert eng.total_scores == 2
    assert eng.get_median() == 42.5


def test_odd_and_even_counts():
    eng = MedianEngine()
    stream = [12, 4, 5, 3, 8, 7]
    expected = [12, 8, 5, 4.5, 5, 6]
    for score, exp_med in zip(stream, expected):
        res = eng.add_score(score)
        assert_heap_invariants(eng)
        assert res["median"] == exp_med


def test_negative_zero_and_repeated_scores():
    eng = MedianEngine()
    stream = [-50, -10, -50, 0, 0, -10, -5, 0]
    collected = []
    for score in stream:
        collected.append(score)
        res = eng.add_score(score)
        assert_heap_invariants(eng)
        assert res["median"] == reference_median_from_sorted(sorted(collected))


def test_int32_extremes_and_validation():
    eng = MedianEngine()
    eng.add_score(INT32_MIN)
    assert eng.get_median() == INT32_MIN

    eng.add_score(INT32_MAX)
    assert_heap_invariants(eng)
    assert eng.get_median() == -0.5

    eng.add_score(INT32_MAX)
    assert_heap_invariants(eng)
    assert eng.get_median() == INT32_MAX

    with pytest.raises(ValueError):
        eng.add_score(INT32_MIN - 1)
    with pytest.raises(ValueError):
        eng.add_score(INT32_MAX + 1)
    with pytest.raises(TypeError):
        eng.add_score(True)
    with pytest.raises(TypeError):
        eng.add_score(12.5)


def test_random_sequences_against_sorting_baseline():
    rng = random.Random(2026)
    for trial in range(5):
        eng = MedianEngine()
        collected = []
        for _ in range(300):
            score = rng.randint(-10000, 10000)
            collected.append(score)
            res = eng.add_score(score)
            assert_heap_invariants(eng)
            expected = reference_median_from_sorted(sorted(collected))
            assert res["median"] == expected


def test_large_scale_100k_insertions():
    """Verify Two-Heap handles 100,000+ insertions accurately and preserves invariants."""
    count = 100000
    rng = random.Random(77)
    scores = [rng.randint(INT32_MIN // 2, INT32_MAX // 2) for _ in range(count)]

    eng = MedianEngine()
    t0 = time.perf_counter()
    for s in scores:
        eng.add_score(s, record_history=False)
    elapsed = time.perf_counter() - t0

    assert_heap_invariants(eng)
    assert eng.total_scores == count
    expected_final = reference_median_from_sorted(sorted(scores))
    assert eng.get_median() == expected_final
    assert elapsed < 3.0, f"100,000 insertions took too long: {elapsed:.3f}s"


def test_performance_comparison_two_heap_vs_repeated_sorting():
    """
    Benchmark Two-Heap Engine vs Repeated Sorting baseline and print results.
    Uses 10,000 scores for fast CI test execution while clearly proving O(n log n) vs O(n^2 log n).
    """
    count = 10000
    rng = random.Random(42)
    scores = [rng.randint(-100000, 100000) for _ in range(count)]

    eng = MedianEngine()
    t_heap_start = time.perf_counter()
    for s in scores:
        eng.add_score(s, record_history=False)
    heap_median = eng.get_median()
    heap_time = time.perf_counter() - t_heap_start

    t_sort_start = time.perf_counter()
    sort_median = baseline_repeated_sort_median(scores)
    sort_time = time.perf_counter() - t_sort_start

    assert heap_median == sort_median
    assert heap_time < sort_time

    print(
        f"\n[Benchmark | {count} scores] "
        f"Two Heap: {heap_time * 1000:.2f} ms | "
        f"Repeated Sorting: {sort_time * 1000:.2f} ms | "
        f"Speedup: {sort_time / heap_time:.1f}x"
    )


def test_flask_api_endpoints_and_clear_all():
    client = app.test_client()

    # Ensure clean starting state
    res_clear = client.post("/api/clear")
    assert res_clear.status_code == 200
    assert res_clear.get_json()["stats"]["total_scores"] == 0

    # Add scores via API
    for score in [10, 20, 30, 40]:
        resp = client.post("/api/add-score", json={"score": score})
        assert resp.status_code == 200

    stats = client.get("/api/stats").get_json()["stats"]
    assert stats["total_scores"] == 4
    assert stats["latest_score"] == 40
    assert stats["current_median"] == 25
    assert stats["lower_heap_size"] == 2
    assert stats["upper_heap_size"] == 2

    # Invalid inputs must fail gracefully
    assert client.post("/api/add-score", json={"score": "abc"}).status_code == 400
    assert client.post("/api/add-score", json={"score": 3.14}).status_code == 400
    assert client.post("/api/add-score", json={"score": INT32_MAX + 1}).status_code == 400

    # Check history endpoint
    hist = client.get("/api/history").get_json()["history"]
    assert len(hist) == 4
    assert hist[-1] == {"insertion": 4, "score": 40, "median": 25}

    # Test CSV replay upload (immediate processing)
    csv_payload = b"score\n100\n-50\n0\n"
    replay_res = client.post(
        "/api/replay",
        data={"file": (io.BytesIO(csv_payload), "test_scores.csv")},
        content_type="multipart/form-data",
    )
    assert replay_res.status_code == 200
    replay_json = replay_res.get_json()
    assert replay_json["total_processed"] == 3
    assert replay_json["stats"]["total_scores"] == 7

    # Test Clear All resets everything
    clear_res = client.post("/api/clear")
    assert clear_res.status_code == 200
    stats_after_clear = client.get("/api/stats").get_json()["stats"]
    assert stats_after_clear["total_scores"] == 0
    assert stats_after_clear["current_median"] is None
    assert stats_after_clear["latest_score"] is None
    assert client.get("/api/history").get_json()["history"] == []


def test_session_isolation_between_visitors():
    """Verify two independent visitors cannot read or mutate each other's state."""
    client_a = app.test_client()
    client_b = app.test_client()

    # Initialize both sessions
    assert client_a.get("/").status_code == 200
    assert client_b.get("/").status_code == 200

    # Visitor A adds scores [10, 20, 30]
    for val in [10, 20, 30]:
        assert client_a.post("/api/add-score", json={"score": val}).status_code == 200

    # Visitor B adds [-5, 5]
    for val in [-5, 5]:
        assert client_b.post("/api/add-score", json={"score": val}).status_code == 200

    stats_a = client_a.get("/api/stats").get_json()["stats"]
    stats_b = client_b.get("/api/stats").get_json()["stats"]
    assert stats_a["total_scores"] == 3
    assert stats_a["current_median"] == 20
    assert stats_b["total_scores"] == 2
    assert stats_b["current_median"] == 0

    # Clearing Visitor A must NOT affect Visitor B
    assert client_a.post("/api/clear").status_code == 200
    assert client_a.get("/api/stats").get_json()["stats"]["total_scores"] == 0
    assert client_b.get("/api/stats").get_json()["stats"]["total_scores"] == 2
    assert len(client_b.get("/api/history").get_json()["history"]) == 2


def test_chunked_replay_prepare_and_batched_next():
    """Verify chunked prepare/append upload and batched /api/replay/next processing."""
    client = app.test_client()
    assert client.post("/api/clear").status_code == 200

    res1 = client.post(
        "/api/replay",
        json={"mode": "prepare", "append": False, "filename": "chunk.csv", "chunk_text": "score\n10\n20\n"},
    )
    assert res1.status_code == 200
    assert res1.get_json()["total_queued"] == 2

    res2 = client.post(
        "/api/replay",
        json={"mode": "prepare", "append": True, "filename": "chunk.csv", "chunk_text": "30\n40\n"},
    )
    assert res2.status_code == 200
    assert res2.get_json()["total_queued"] == 4

    tick1 = client.post("/api/replay/next", json={"batch_size": 2}).get_json()
    assert tick1["status"] == "playing"
    assert tick1["stats"]["total_scores"] == 2
    assert tick1["stats"]["current_median"] == 15

    tick2 = client.post("/api/replay/next", json={"batch_size": 2}).get_json()
    assert tick2["status"] == "done"
    assert tick2["stats"]["total_scores"] == 4
    assert tick2["stats"]["current_median"] == 25


class _FakePipeline:
    def __init__(self, redis_client):
        self._client = redis_client
        self._ops = []

    def __getattr__(self, name):
        fn = getattr(self._client, name)

        def queued(*args, **kwargs):
            self._ops.append((fn, args, kwargs))
            return self

        return queued

    def exec(self):
        return [fn(*args, **kwargs) for fn, args, kwargs in self._ops]


class _FakeUpstashRedis:
    """Minimal in-memory Upstash Redis REST mock verifying exact Redis commands."""

    def __init__(self):
        self.kv = {}
        self.lists = {}

    def get(self, key):
        return self.kv.get(key)

    def set(self, key, value, ex=None):
        self.kv[key] = value
        return True

    def delete(self, *keys):
        for k in keys:
            self.kv.pop(k, None)
            self.lists.pop(k, None)
        return len(keys)

    def expire(self, key, seconds):
        return True

    def rpush(self, key, *values):
        lst = self.lists.setdefault(key, [])
        lst.extend(values)
        return len(lst)

    def llen(self, key):
        return len(self.lists.get(key, []))

    def lrange(self, key, start, stop):
        lst = self.lists.get(key, [])
        if stop == -1:
            stop = len(lst) - 1
        if not lst or stop < start:
            return []
        return list(lst[start : stop + 1])

    def lindex(self, key, index):
        lst = self.lists.get(key, [])
        if 0 <= index < len(lst):
            return lst[index]
        return None

    def pipeline(self):
        return _FakePipeline(self)


def test_upstash_redis_store_persistence_and_isolation():
    """
    Simulate two stateless Vercel instances sharing one Upstash Redis backend.
    Ensures Two-Heap state, history pagination, chart sampling, replay batches,
    and session isolation persist cleanly across instances.
    """
    from state_store import UpstashRedisSessionStore

    shared_redis = _FakeUpstashRedis()
    instance_1 = UpstashRedisSessionStore("https://example.upstash.io", "tok", client=shared_redis)
    instance_2 = UpstashRedisSessionStore("https://example.upstash.io", "tok", client=shared_redis)

    sid_a = "a" * 32
    sid_b = "b" * 32

    # Instance 1 writes for Session A
    instance_1.add_scores(sid_a, [100, -50, 25])
    # Instance 2 reads Session A (cold-start simulation)
    stats_a = instance_2.get_stats(sid_a)
    assert stats_a["total_scores"] == 3
    assert stats_a["current_median"] == 25
    assert stats_a["latest_score"] == 25

    # Session B on Instance 2 stays completely isolated
    assert instance_2.get_stats(sid_b)["total_scores"] == 0
    instance_2.add_scores(sid_b, [999])
    assert instance_1.get_stats(sid_b)["current_median"] == 999
    assert instance_1.get_stats(sid_a)["total_scores"] == 3

    # Replay queue + batched execution across instances
    instance_1.prepare_replay(sid_a, [10, 20, 30, 40], "batch.txt")
    step_1 = instance_2.advance_replay(sid_a, 2)
    assert step_1["status"] == "playing"
    assert step_1["stats"]["total_scores"] == 5

    step_2 = instance_1.advance_replay(sid_a, 10)
    assert step_2["status"] == "done"
    assert step_2["stats"]["total_scores"] == 7

    total_hist, desc_page = instance_2.get_history_page(sid_a, page=1, per_page=3, order="desc")
    assert total_hist == 7
    assert [row["insertion"] for row in desc_page] == [7, 6, 5]

    series = instance_1.get_chart_series(sid_a, max_points=4)
    assert len(series) == 4
    assert series[0]["x"] == 1
    assert series[-1]["x"] == 7

    # Clearing Session A leaves Session B intact
    instance_1.clear_session(sid_a)
    assert instance_2.get_stats(sid_a)["total_scores"] == 0
    assert instance_2.get_stats(sid_b)["total_scores"] == 1
