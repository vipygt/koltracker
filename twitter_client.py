"""Thin wrapper around TwitterAPI.io. Handles pagination, retries, and basic error recovery."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import List, Dict, Any

import requests


def parse_tweet_date(s: str) -> datetime | None:
    """TwitterAPI.io returns createdAt in a couple of possible formats. Return None on failure."""
    if not s:
        return None
    try:
        return datetime.strptime(s, "%a %b %d %H:%M:%S %z %Y")
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        pass
    return None


class TwitterAPIClient:
    BASE = "https://api.twitterapi.io"
    MAX_ATTEMPTS = 3

    def __init__(self, api_key: str, timeout: int = 30):
        self.api_key = api_key
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"X-API-Key": api_key})

    def _get_with_retry(self, username: str, params: Dict[str, Any]) -> Dict[str, Any] | None:
        """GET with exponential backoff on 429 / 5xx / network errors."""
        for attempt in range(self.MAX_ATTEMPTS):
            try:
                resp = self.session.get(
                    f"{self.BASE}/twitter/user/last_tweets",
                    params=params,
                    timeout=self.timeout,
                )
                if resp.status_code == 429 or resp.status_code >= 500:
                    if attempt == self.MAX_ATTEMPTS - 1:
                        print(f"  ! @{username} fetch failed: HTTP {resp.status_code} after {self.MAX_ATTEMPTS} attempts")
                        return None
                    time.sleep(2 ** attempt)
                    continue
                resp.raise_for_status()
                return resp.json()
            except requests.RequestException as e:
                if attempt == self.MAX_ATTEMPTS - 1:
                    print(f"  ! @{username} fetch failed after {self.MAX_ATTEMPTS} attempts: {e}")
                    return None
                time.sleep(2 ** attempt)
        return None

    def get_user_tweets(
        self,
        username: str,
        max_tweets: int = 40,
        stop_before: datetime | None = None,
    ) -> List[Dict[str, Any]]:
        """
        Fetch recent tweets for one user, newest first.
        TwitterAPI.io returns 20 tweets per page. We page until we hit max_tweets.

        If stop_before is given, pagination stops once a page ends with a tweet
        older than stop_before — the endpoint is newest-first so there can be no
        in-window tweets past that point.
        """
        collected: List[Dict[str, Any]] = []
        cursor: str | None = None
        page_limit = 5  # hard cap to prevent runaway cost

        for _ in range(page_limit):
            if len(collected) >= max_tweets:
                break

            params: Dict[str, Any] = {"userName": username}
            if cursor:
                params["cursor"] = cursor

            data = self._get_with_retry(username, params)
            if data is None:
                break

            # The API wraps tweets under `data.tweets` or sometimes directly `tweets`.
            # Be defensive about both shapes.
            page = (
                data.get("tweets")
                or (data.get("data") or {}).get("tweets")
                or []
            )
            if not page:
                break

            collected.extend(page)

            # Early stop: if the oldest tweet on this page is already outside the
            # window, further pages can only be older. Saves API quota.
            if stop_before is not None:
                last_dt = parse_tweet_date(page[-1].get("createdAt", ""))
                if last_dt is not None and last_dt < stop_before:
                    break

            cursor = data.get("next_cursor") or data.get("cursor")
            has_next = data.get("has_next_page")
            if not cursor or has_next is False:
                break

            time.sleep(0.3)  # polite pacing

        return collected[:max_tweets]
