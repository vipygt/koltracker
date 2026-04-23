#!/usr/bin/env python3
"""
Daily Crypto KOL Tracker.

Fetches recent tweets from each configured account, extracts crypto token mentions
($TICKERs + EVM / Solana contract addresses), finds tokens mentioned by multiple
accounts, and pushes a digest to Telegram.

Run: python tracker.py
Env: TWITTERAPI_IO_KEY, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone, timedelta
from typing import List
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv

from twitter_client import TwitterAPIClient, parse_tweet_date
from extractor import extract_tokens
from aggregator import Mention, aggregate
from notifier import TelegramNotifier

# TwitterAPI.io 单价：$0.00015 / tweet（2026 年 Q2 实际计费，和 README 一致）
COST_PER_TWEET_USD = 0.00015


def load_config(path: str = "config.yaml") -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def require_env(name: str) -> str:
    v = os.environ.get(name)
    if not v:
        print(f"ERROR: missing required env var {name}", file=sys.stderr)
        sys.exit(1)
    return v


def main() -> int:
    parser = argparse.ArgumentParser(description="Daily crypto KOL tracker")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="抓取+聚合照常做，但摘要只打印到终端、不发 Telegram。调参/测试用。",
    )
    args = parser.parse_args()

    load_dotenv()
    config = load_config(os.environ.get("CONFIG_PATH", "config.yaml"))

    api_key = require_env("TWITTERAPI_IO_KEY")
    if args.dry_run:
        bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    else:
        bot_token = require_env("TELEGRAM_BOT_TOKEN")
        chat_id = require_env("TELEGRAM_CHAT_ID")

    accounts: List[str] = config["accounts"]
    lookback_hours = int(config.get("lookback_hours", 24))
    blocklist = {s.upper() for s in config.get("blocklist", [])}
    tz = ZoneInfo(config.get("timezone", "UTC"))
    max_per_account = int(config.get("max_tweets_per_account", 40))
    threshold = int(config.get("co_mention_threshold", 2))

    now_utc = datetime.now(timezone.utc)
    window_start = now_utc - timedelta(hours=lookback_hours)

    print(f"▶  window: {window_start.isoformat()} → {now_utc.isoformat()}")
    print(f"▶  accounts: {len(accounts)}")

    client = TwitterAPIClient(api_key)
    mentions: List[Mention] = []

    total_tweets = 0
    total_in_window = 0
    total_tokens = 0
    total_unparseable = 0

    for account in accounts:
        tweets = client.get_user_tweets(
            account,
            max_tweets=max_per_account,
            stop_before=window_start,
        )
        total_tweets += len(tweets)

        in_window = 0
        extracted_for_this_account = 0

        for tw in tweets:
            text = tw.get("text", "") or ""
            tweet_id = str(tw.get("id", ""))
            url = tw.get("url") or f"https://x.com/{account}/status/{tweet_id}"
            created = parse_tweet_date(tw.get("createdAt", ""))

            if created is None:
                total_unparseable += 1
                continue
            if created < window_start:
                continue
            in_window += 1

            # Skip pure retweets (optional): retweets often quote another account's
            # content verbatim, which would over-count. Toggle via config.
            if config.get("skip_retweets", False):
                if text.startswith("RT @") or tw.get("retweeted_tweet"):
                    continue

            tokens = extract_tokens(text, blocklist)
            for tok in tokens:
                mentions.append(Mention(
                    account=account,
                    kind=tok.kind,
                    value=tok.value,
                    tweet_id=tweet_id,
                    url=url,
                    text=text[:500],
                    created_at=created.isoformat(),
                ))
                extracted_for_this_account += 1

        total_in_window += in_window
        total_tokens += extracted_for_this_account
        print(f"  @{account:<20} {len(tweets):>3} fetched · {in_window:>3} in window · {extracted_for_this_account:>3} tokens")

    estimated_cost = total_tweets * COST_PER_TWEET_USD
    print(f"▶  totals: {total_tweets} tweets, {total_in_window} in window, {total_tokens} token mentions")
    print(f"▶  estimated cost: ${estimated_cost:.4f} ({total_tweets} × ${COST_PER_TWEET_USD})")
    if total_unparseable:
        print(f"▶  warning: {total_unparseable} tweets had unparseable timestamps (skipped)")

    fuzzy_merge = bool(config.get("fuzzy_merge_cashtags", True))
    agg = aggregate(mentions, co_mention_threshold=threshold, fuzzy_merge=fuzzy_merge)
    print(f"▶  co-mentioned tokens: {len(agg['co_mentioned'])}")
    print(f"▶  single-mentioned tokens: {len(agg['single_mentioned'])}")

    notifier = TelegramNotifier(bot_token, chat_id, dry_run=args.dry_run)
    notifier.send_digest(
        aggregated=agg,
        window_start=window_start.astimezone(tz),
        window_end=now_utc.astimezone(tz),
        accounts_tracked=len(accounts),
        top_co_n=int(config.get("top_co_n", 20)),
        top_single_n=int(config.get("top_single_n", 10)),
    )
    print("✓  digest printed (dry-run)" if args.dry_run else "✓  digest sent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
