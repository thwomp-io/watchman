"""The SerpAPI request seam every SerpAPI-backed provider shares.

`SerpApiSearch` owns the key check, the lazily imported SDK call and the count of live searches
spent (quota). `CachedSerpApiSearch` adds the on-disk response cache: a subclass names its engine
(`what`), its cache folder and how long a response stays fresh, and gets `search`, `is_cached` and
the hit counter. `_raw_search` is the one seam tests replace, so no unit test spends quota.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

from harness.cache import ResponseCache
from harness.paths import cache_file
from harness.travel.providers.base import ProviderError


class SerpApiSearch:
    what: ClassVar[str]  # the engine as a reader knows it, for the missing-key message

    def __init__(self, api_key: str | None) -> None:
        self._api_key = api_key
        self.search_count = 0  # live searches actually spent (quota)

    def _raw_search(self, params: dict[str, Any]) -> dict[str, Any]:
        if not self._api_key:
            raise ProviderError(f"SERPAPI_KEY is not set — cannot run a live {self.what} search.")
        import serpapi  # imported lazily so unit tests need no network or SDK auth

        client = serpapi.Client(api_key=self._api_key)
        self.search_count += 1
        return dict(client.search(params))


class CachedSerpApiSearch(SerpApiSearch):
    cache_subdir: ClassVar[str]  # under the cache directory, so a sealed run stays sealed
    default_ttl_s: ClassVar[int] = 24 * 3600

    def __init__(
        self, api_key: str | None, *, cache_dir: Path | None = None, ttl_s: int | None = None
    ) -> None:
        super().__init__(api_key)
        self.cache = ResponseCache(
            cache_dir or cache_file(self.cache_subdir), self.default_ttl_s if ttl_s is None else ttl_s
        )

    @property
    def cache_hits(self) -> int:
        return self.cache.hits

    def is_cached(self, params: dict[str, Any]) -> bool:
        """Would `params` be served from the cache (fresh, so zero quota)? Spends nothing — the
        dry-run pricing check."""
        return self.cache.has_fresh(params)

    def search(self, params: dict[str, Any], *, refresh: bool = False) -> tuple[dict[str, Any], bool]:
        """Any SerpAPI query through this provider's cache and counters: (raw, from_cache)."""
        return self._cached_or_search(params, refresh=refresh)

    def _cached_or_search(
        self, params: dict[str, Any], *, refresh: bool
    ) -> tuple[dict[str, Any], bool]:
        """Return (raw_response, from_cache). A fresh on-disk cache entry costs zero quota."""
        return self.cache.fetch(params, lambda p: self._raw_search(p), refresh=refresh)
