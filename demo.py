import threading
import time

from cacheaside import TTLCache

LOAD_S = 0.002      # simulated backend latency
N_KEYS = 60
N_REQUESTS = 600


def loader_factory(latency=LOAD_S):
    state = {"loads": 0}

    def load(key):
        state["loads"] += 1
        time.sleep(latency)
        return f"value-for-{key}"

    return load, state


requests = [f"k{i % N_KEYS}" for i in range(N_REQUESTS)]
print(f"{N_REQUESTS} requests over {N_KEYS} keys, backend latency {LOAD_S * 1000:.0f} ms")
print(f"{'scenario':<28} {'backend loads':>14} {'wall (ms)':>10} {'hit rate':>9}")

load, state = loader_factory()
t0 = time.perf_counter()
for key in requests:
    load(key)
no_cache_ms = (time.perf_counter() - t0) * 1000
print(f"{'no cache':<28} {state['loads']:>14} {no_cache_ms:>10.0f} {'-':>9}")

load, state = loader_factory()
cache = TTLCache(ttl=5.0, maxsize=256)
t0 = time.perf_counter()
for key in requests:
    cache.get_or_load(key, lambda k=key: load(k))
cached_ms = (time.perf_counter() - t0) * 1000
print(f"{'cache-aside (ttl 5s)':<28} {state['loads']:>14} {cached_ms:>10.0f} "
      f"{cache.stats.hit_rate:>9.2%}")

# stampede: the key expires and many requests arrive at once
print("\nstampede: 40 concurrent requests for one expired key (backend latency 20 ms)")


def stampede(single_flight):
    load, state = loader_factory(0.02)
    cache = TTLCache(ttl=10.0)
    cache.set("hot", "old-value")
    cache.delete("hot")
    barrier = threading.Barrier(40)
    results = []

    def worker():
        barrier.wait()
        results.append(cache.get_or_load("hot", lambda: load("hot"), single_flight=single_flight))

    threads = [threading.Thread(target=worker) for _ in range(40)]
    t0 = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return state["loads"], (time.perf_counter() - t0) * 1000, len(results)


for label, flag in (("single-flight off", False), ("single-flight on", True)):
    loads, ms, n = stampede(flag)
    print(f"  {label:<18} {loads:>3} backend loads for {n} requests, {ms:>5.0f} ms wall")

print("\nstats from the cache-aside run above:", cache.stats.as_dict())
