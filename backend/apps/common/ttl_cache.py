"""Process-local and cross-process TTL caches for upstream integration responses."""
import sys
import time
from pathlib import Path
from threading import Lock
from django.conf import settings
from django.core.cache.backends.filebased import FileBasedCache

_lock = Lock()
_store = {}
_file_cache = None


def _is_testing():
    return 'test' in sys.argv or bool(getattr(settings, 'TESTING', False))


def _get_shared_backend():
    global _file_cache
    if _is_testing() and not getattr(settings, 'ILYNC_SHARED_CACHE_IN_TESTS', False):
        return None
    if _file_cache is None:
        with _lock:
            if _file_cache is None:
                base_dir = Path(getattr(settings, 'BASE_DIR', Path(__file__).resolve().parents[2]))
                cache_dir = getattr(settings, 'ILYNC_SHARED_CACHE_DIR', base_dir / '.ilync_shared_cache')
                Path(cache_dir).mkdir(parents=True, exist_ok=True)
                _file_cache = FileBasedCache(
                    str(cache_dir),
                    {
                        'TIMEOUT': 300,
                        'OPTIONS': {'MAX_ENTRIES': 20000, 'CULL_FREQUENCY': 4},
                    },
                )
    return _file_cache


def ttl_get(key):
    now = time.time()
    with _lock:
        item = _store.get(key)
        if not item:
            return None
        value, expires_at = item
        if now >= expires_at:
            _store.pop(key, None)
            return None
        return value


def ttl_get_soft(key, soft_ttl_seconds=20, hard_ttl_seconds=120):
    """
    Return (value, is_fresh).
    - fresh: age < soft_ttl
    - stale: soft_ttl <= age < hard_ttl (caller may serve stale + refresh)
    - miss: None, False
    """
    now = time.time()
    with _lock:
        item = _store.get(key)
        if not item:
            return None, False
        value, expires_at = item
        hard = max(1, int(hard_ttl_seconds))
        soft = max(1, int(soft_ttl_seconds))
        created_at = expires_at - hard
        age = now - created_at
        if age >= hard:
            _store.pop(key, None)
            return None, False
        return value, age < soft


def ttl_set(key, value, ttl_seconds=20):
    with _lock:
        _store[key] = (value, time.time() + max(1, int(ttl_seconds)))


def ttl_delete(key):
    with _lock:
        _store.pop(key, None)


def shared_ttl_get(key):
    """Read from process-local cache first, then cross-worker shared FileBasedCache."""
    backend = _get_shared_backend()
    if backend is None:
        return None
    local = ttl_get(key)
    if local is not None:
        return local
    try:
        val = backend.get(key)
    except Exception:
        return None
    if val is not None:
        # Mirror briefly in-process so hot loops don't touch disk repeatedly
        ttl_set(key, val, ttl_seconds=15)
    return val


def shared_ttl_set(key, value, ttl_seconds=300):
    backend = _get_shared_backend()
    if backend is None:
        return
    ttl = max(1, int(ttl_seconds))
    ttl_set(key, value, ttl_seconds=min(ttl, 60))
    try:
        backend.set(key, value, timeout=ttl)
    except Exception:
        pass


def shared_ttl_delete(key):
    ttl_delete(key)
    backend = _get_shared_backend()
    if backend is not None:
        try:
            backend.delete(key)
        except Exception:
            pass


_rl_lock = Lock()


def shared_rate_limit_consume(bucket_prefix, limit, window_seconds, now_ts=None):
    """
    Fixed-window rate limit counter backed by shared cache across workers.
    Returns (allowed: bool, current_count: int, limit: int).
    """
    try:
        cap = int(limit or 0)
    except (TypeError, ValueError):
        cap = 0
    if cap <= 0:
        return True, 0, cap

    win = max(1, int(window_seconds))
    now = time.time() if now_ts is None else float(now_ts)
    slot = int(now // win)
    key = f"rl:{bucket_prefix}:{slot}"

    with _rl_lock:
        backend = _get_shared_backend()
        cur = 0
        if backend is not None:
            try:
                cur = int(backend.get(key) or 0)
            except Exception:
                cur = int(ttl_get(key) or 0)
        else:
            cur = int(ttl_get(key) or 0)

        if cur >= cap:
            return False, cur, cap

        nxt = cur + 1
        ttl = win + 15
        ttl_set(key, nxt, ttl_seconds=ttl)
        if backend is not None:
            try:
                backend.set(key, nxt, timeout=ttl)
            except Exception:
                pass
        return True, nxt, cap
