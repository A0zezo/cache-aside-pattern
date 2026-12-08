# cache-aside-pattern

Cache-aside with a TTL, LRU eviction, negative caching and single-flight loading: when several requests miss the same key at once, one loader runs and the rest wait for its result instead of stampeding the backend.

## What is here

- `cacheaside/cache.py` - `TTLCache` (`get`, `set`, `delete`, per-entry TTL, LRU eviction, injected clock), `get_or_load` with `negative_ttl` and a `single_flight` switch, and `CacheStats` with a hit rate.
- `tests/test_cache.py` - TTL expiry and per-entry TTL, LRU eviction order, loader called once, loader errors never cached, negative caching and its own TTL, single-flight collapsing 8 concurrent misses into 1 load, the same test with single-flight off giving 8 loads, stats and validation.
- `demo.py` - 600 requests over 60 keys with a simulated backend, then a 40-thread stampede on one expired key with single-flight off and on.

## Run it

```
python3 -m pytest -q     # standard library only
python3 demo.py
```

## Real output (`python3 demo.py`, this machine)

```
600 requests over 60 keys, backend latency 2 ms
scenario                      backend loads  wall (ms)  hit rate
no cache                                600       1219         -
cache-aside (ttl 5s)                     60        125    90.00%

stampede: 40 concurrent requests for one expired key (backend latency 20 ms)
  single-flight off   40 backend loads for 40 requests,    22 ms wall
  single-flight on     1 backend loads for 40 requests,    23 ms wall

stats from the cache-aside run above: {'hits': 540, 'misses': 60, 'loads': 60, 'evictions': 0, 'expirations': 0, 'negative_hits': 0, 'single_flight_waits': 0, 'errors': 0, 'hit_rate': 0.9}
```

Tests: `12 passed in 0.11s`

## What the numbers say

- Without a cache, 600 requests cost 600 backend loads and 1219 ms. With cache-aside at a 5 second TTL it is 60 loads and 125 ms, a 90% hit rate: ten times fewer backend calls and roughly ten times less wall time.
- The stampede is the interesting part. Forty threads hit one expired key: 40 backend loads without single-flight, 1 with it. The wall time is about the same (22 vs 23 ms) because the loads run in parallel, so the win is on the backend, not on this request's latency.
- Loader exceptions are not cached: the error propagates, `errors` is counted, and the next request tries again. Caching a failure is how a blip becomes an outage.
- `None` is only cached when `negative_ttl` is set, so "not found" answers get their own shorter lifetime instead of a full TTL.

## Limits

- In-process only: the cache and the single-flight registry live in one process, so ten replicas still make ten calls per cold key. A distributed lock or request coalescing in front of the backend is a separate piece of work.
- No background refresh and no TTL jitter, so keys written together expire together and re-stampede on a schedule.
- LRU with TTL is an approximation; there is no size-aware eviction by byte cost.
- The demo's backend latency is a sleep, not a real service, and the numbers are from this machine.
