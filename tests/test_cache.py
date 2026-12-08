import threading
import time

import pytest

from cacheaside import MISS, TTLCache


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_set_get_delete():
    cache = TTLCache(ttl=10)
    assert cache.get("a") is MISS
    cache.set("a", 1)
    assert cache.get("a") == 1
    assert "a" in cache
    assert cache.delete("a") is True
    assert cache.delete("a") is False
    assert cache.get("a") is MISS


def test_ttl_expiry():
    clock = FakeClock()
    cache = TTLCache(ttl=10, clock=clock)
    cache.set("a", 1)
    clock.t = 9.9
    assert cache.get("a") == 1
    clock.t = 10.0
    assert cache.get("a") is MISS
    assert cache.stats.expirations == 1


def test_per_entry_ttl_overrides_default():
    clock = FakeClock()
    cache = TTLCache(ttl=100, clock=clock)
    cache.set("short", 1, ttl=5)
    clock.t = 6
    assert cache.get("short") is MISS


def test_lru_eviction():
    cache = TTLCache(ttl=100, maxsize=2)
    cache.set("a", 1)
    cache.set("b", 2)
    assert cache.get("a") == 1          # a is now the most recently used
    cache.set("c", 3)                   # b is the least recently used
    assert cache.get("b") is MISS
    assert cache.get("a") == 1
    assert cache.stats.evictions == 1


def test_get_or_load_caches_the_result():
    cache = TTLCache(ttl=100)
    calls = []

    def loader():
        calls.append(1)
        return "value"

    assert cache.get_or_load("k", loader) == "value"
    assert cache.get_or_load("k", loader) == "value"
    assert len(calls) == 1
    assert cache.stats.loads == 1
    assert cache.stats.hits == 1


def test_loader_errors_are_not_cached():
    cache = TTLCache(ttl=100)
    calls = []

    def loader():
        calls.append(1)
        raise RuntimeError("backend down")

    with pytest.raises(RuntimeError):
        cache.get_or_load("k", loader)
    with pytest.raises(RuntimeError):
        cache.get_or_load("k", loader)
    assert len(calls) == 2
    assert cache.stats.errors == 2
    assert cache.get("k") is MISS


def test_negative_caching():
    clock = FakeClock()
    cache = TTLCache(ttl=100, clock=clock)
    calls = []

    def loader():
        calls.append(1)
        return None

    assert cache.get_or_load("k", loader, negative_ttl=5) is None
    assert cache.get_or_load("k", loader, negative_ttl=5) is None
    assert len(calls) == 1
    assert cache.stats.negative_hits == 1
    clock.t = 6
    assert cache.get_or_load("k", loader, negative_ttl=5) is None
    assert len(calls) == 2


def test_without_negative_ttl_a_none_is_not_cached():
    cache = TTLCache(ttl=100)
    calls = []

    def loader():
        calls.append(1)
        return None

    cache.get_or_load("k", loader)
    cache.get_or_load("k", loader)
    assert len(calls) == 2


def test_single_flight_collapses_concurrent_misses():
    cache = TTLCache(ttl=100)
    calls = []
    results = []
    barrier = threading.Barrier(8)

    def loader():
        calls.append(1)
        time.sleep(0.05)
        return "value"

    def worker():
        barrier.wait()
        results.append(cache.get_or_load("k", loader))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1
    assert results == ["value"] * 8
    assert cache.stats.single_flight_waits >= 1


def test_without_single_flight_every_thread_loads():
    cache = TTLCache(ttl=100)
    calls = []
    results = []
    barrier = threading.Barrier(8)

    def loader():
        calls.append(1)
        time.sleep(0.05)
        return "value"

    def worker():
        barrier.wait()
        results.append(cache.get_or_load("k", loader, single_flight=False))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 8


def test_stats_and_hit_rate():
    cache = TTLCache(ttl=100)
    cache.set("a", 1)
    cache.get("a")
    cache.get("b")
    stats = cache.stats
    assert (stats.hits, stats.misses) == (1, 1)
    assert stats.hit_rate == 0.5
    assert stats.as_dict()["hit_rate"] == 0.5


def test_bad_parameters():
    with pytest.raises(ValueError):
        TTLCache(ttl=0)
    with pytest.raises(ValueError):
        TTLCache(maxsize=0)
