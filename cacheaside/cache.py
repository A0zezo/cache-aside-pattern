"""Cache-aside with a TTL, LRU eviction, negative caching and single-flight loading.

`get_or_load` is the cache-aside path: on a miss it calls the loader once and
stores the result. With single-flight on, concurrent misses for the same key
wait for the first loader instead of stampeding the backend.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from dataclasses import dataclass


class _Missing:
    def __repr__(self):
        return "MISS"


MISS = _Missing()


@dataclass
class CacheStats:
    hits: int = 0
    misses: int = 0
    loads: int = 0
    evictions: int = 0
    expirations: int = 0
    negative_hits: int = 0
    single_flight_waits: int = 0
    errors: int = 0

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total else 0.0

    def as_dict(self) -> dict:
        return {
            "hits": self.hits, "misses": self.misses, "loads": self.loads,
            "evictions": self.evictions, "expirations": self.expirations,
            "negative_hits": self.negative_hits, "single_flight_waits": self.single_flight_waits,
            "errors": self.errors, "hit_rate": round(self.hit_rate, 4),
        }


class TTLCache:
    def __init__(self, ttl: float = 60.0, maxsize: int = 1024, clock=time.monotonic):
        if ttl <= 0:
            raise ValueError("ttl must be positive")
        if maxsize < 1:
            raise ValueError("maxsize must be >= 1")
        self.ttl = float(ttl)
        self.maxsize = maxsize
        self.clock = clock
        self.stats = CacheStats()
        self._data: OrderedDict = OrderedDict()      # key -> (expires_at, value)
        self._lock = threading.Lock()
        self._inflight: dict = {}

    # ---------- basic operations ----------
    def set(self, key, value, ttl: float | None = None) -> None:
        expires = self.clock() + (self.ttl if ttl is None else ttl)
        with self._lock:
            self._data[key] = (expires, value)
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)
                self.stats.evictions += 1

    def _lookup(self, key):
        """Value or MISS, without touching the hit/miss counters."""
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return MISS
            expires, value = entry
            if expires <= self.clock():
                del self._data[key]
                self.stats.expirations += 1
                return MISS
            self._data.move_to_end(key)
            return value

    def get(self, key):
        """Returns the cached value or MISS, and counts the access."""
        value = self._lookup(key)
        if value is MISS:
            self.stats.misses += 1
        else:
            self.stats.hits += 1
        return value

    def delete(self, key) -> bool:
        with self._lock:
            return self._data.pop(key, None) is not None

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __len__(self) -> int:
        return len(self._data)

    def __contains__(self, key) -> bool:
        return self._lookup(key) is not MISS

    # ---------- cache-aside ----------
    def get_or_load(self, key, loader, ttl: float | None = None,
                    negative_ttl: float | None = None, single_flight: bool = True):
        value = self._lookup(key)
        if value is not MISS:
            self.stats.hits += 1
            if value is None:
                self.stats.negative_hits += 1
            return value

        self.stats.misses += 1
        leader = True
        event = None
        if single_flight:
            with self._lock:
                event = self._inflight.get(key)
                if event is None:
                    event = threading.Event()
                    self._inflight[key] = event
                else:
                    leader = False
            if not leader:
                event.wait()
                value = self._lookup(key)
                if value is not MISS:
                    self.stats.hits += 1
                    self.stats.single_flight_waits += 1
                    if value is None:
                        self.stats.negative_hits += 1
                    return value
                # the leader failed; load directly rather than waiting forever
                return self._load(key, loader, ttl, negative_ttl)

        try:
            return self._load(key, loader, ttl, negative_ttl)
        finally:
            if event is not None:
                with self._lock:
                    self._inflight.pop(key, None)
                event.set()

    def _load(self, key, loader, ttl, negative_ttl):
        self.stats.loads += 1
        try:
            value = loader()
        except Exception:
            self.stats.errors += 1
            raise                      # failures are never cached
        if value is None and negative_ttl is not None:
            self.set(key, None, ttl=negative_ttl)
        elif value is not None:
            self.set(key, value, ttl=ttl)
        return value
