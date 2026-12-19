"""Lightweight thread-safe per-user/profile TTL cache for expensive read endpoints."""

from __future__ import annotations

import threading
import time
from typing import Any, Optional


class _TTLCache:
    def __init__(self, default_ttl: float = 45.0, max_entries: int = 512) -> None:
        self._ttl = default_ttl
        self._max_entries = max_entries
        self._lock = threading.Lock()
        self._data: dict[tuple[Any, ...], tuple[float, Any]] = {}

    def get(self, key: tuple[Any, ...]) -> Optional[Any]:
        now = time.monotonic()
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if now >= expires_at:
                self._data.pop(key, None)
                return None
            return value

    def set(self, key: tuple[Any, ...], value: Any, ttl: Optional[float] = None) -> None:
        now = time.monotonic()
        expires_at = now + (self._ttl if ttl is None else ttl)
        with self._lock:
            if len(self._data) >= self._max_entries:
                # Evict expired entries first, then oldest entry
                expired = [k for k, (exp, _) in self._data.items() if exp <= now]
                for k in expired:
                    self._data.pop(k, None)
                if len(self._data) >= self._max_entries:
                    oldest_key = min(self._data.items(), key=lambda item: item[1][0])[0]
                    self._data.pop(oldest_key, None)
            self._data[key] = (expires_at, value)

    def invalidate_profile(self, profile_id: Optional[int]) -> None:
        if profile_id is None:
            return
        with self._lock:
            to_del = [k for k in self._data if len(k) >= 2 and k[1] == profile_id]
            for k in to_del:
                self._data.pop(k, None)

    def invalidate_user(self, user_id: Optional[int]) -> None:
        if user_id is None:
            return
        with self._lock:
            to_del = [k for k in self._data if len(k) >= 1 and k[0] == user_id]
            for k in to_del:
                self._data.pop(k, None)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


response_cache = _TTLCache(default_ttl=45.0, max_entries=512)
