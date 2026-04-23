"""Group mentions by token, find co-mentioned tokens across accounts."""
from collections import defaultdict
from typing import List, Dict, Any, Tuple


# Fuzzy-merge thresholds for cashtags. Contract addresses are never fuzzy-matched
# (a single-hex-flip address is a different token). Tuned for the typo pattern
# where KOLs misspell long meme names ($ASTEROID / $ASTERIOD / $ATERROID).
#   - min len: avoids collapsing short legitimate pairs like $BTC/$BCH, $PEPE/$PEPU
#   - max dist: distance 2 catches transpositions + single insert/delete
FUZZY_MIN_LEN = 6
FUZZY_MAX_DIST = 2


class Mention:
    __slots__ = ("account", "kind", "value", "tweet_id", "url", "text", "created_at")

    def __init__(self, account: str, kind: str, value: str,
                 tweet_id: str, url: str, text: str, created_at: str):
        self.account = account
        self.kind = kind
        self.value = value
        self.tweet_id = tweet_id
        self.url = url
        self.text = text
        self.created_at = created_at


def _levenshtein_bounded(a: str, b: str, max_dist: int) -> int:
    """Levenshtein distance, but returns max_dist+1 as soon as it exceeds the bound.
    Cheap enough for the N~100 cashtag scale we run at."""
    if abs(len(a) - len(b)) > max_dist:
        return max_dist + 1
    if len(a) > len(b):
        a, b = b, a
    prev = list(range(len(a) + 1))
    for i, bc in enumerate(b, 1):
        cur = [i]
        row_min = i
        for j, ac in enumerate(a, 1):
            cur.append(min(
                cur[j - 1] + 1,
                prev[j] + 1,
                prev[j - 1] + (0 if ac == bc else 1),
            ))
            if cur[j] < row_min:
                row_min = cur[j]
        if row_min > max_dist:
            return max_dist + 1
        prev = cur
    return prev[-1]


def _fuzzy_merge_cashtags(
    by_token: Dict[Tuple[str, str], List[Mention]],
) -> Dict[Tuple[str, str], Tuple[List[Mention], List[str]]]:
    """Cluster near-duplicate cashtag spellings via union-find.
    Returns {canonical_key: (merged_mentions, sorted_variant_symbols)}.
    For non-cashtag and un-clustered cashtag entries, variants is []."""
    cashtag_keys = [k for k in by_token if k[0] == "cashtag"]
    eligible = [k for k in cashtag_keys if len(k[1]) >= FUZZY_MIN_LEN]

    parent = {k: k for k in cashtag_keys}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for i, ki in enumerate(eligible):
        for kj in eligible[i + 1:]:
            if _levenshtein_bounded(ki[1], kj[1], FUZZY_MAX_DIST) <= FUZZY_MAX_DIST:
                union(ki, kj)

    clusters: Dict[Tuple[str, str], List[Tuple[str, str]]] = defaultdict(list)
    for k in cashtag_keys:
        clusters[find(k)].append(k)

    merged: Dict[Tuple[str, str], Tuple[List[Mention], List[str]]] = {}

    # Pass-through non-cashtag entries
    for k, entries in by_token.items():
        if k[0] != "cashtag":
            merged[k] = (entries, [])

    def cluster_rank(k: Tuple[str, str]) -> tuple:
        entries = by_token[k]
        distinct = len({e.account for e in entries})
        return (-distinct, -len(entries), k[1])

    for members in clusters.values():
        if len(members) == 1:
            merged[members[0]] = (by_token[members[0]], [])
            continue
        canonical = min(members, key=cluster_rank)
        combined: List[Mention] = []
        for k in members:
            combined.extend(by_token[k])
        variants = sorted(k[1] for k in members if k != canonical)
        merged[canonical] = (combined, variants)

    return merged


def aggregate(
    mentions: List[Mention],
    co_mention_threshold: int = 2,
    fuzzy_merge: bool = True,
) -> Dict[str, List[Dict[str, Any]]]:
    """
    Group mentions by (kind, value). Split into:
      - co_mentioned: tokens mentioned by >= threshold distinct accounts
      - single: everything else (still useful for context, capped later by caller)
    With fuzzy_merge=True, cashtags within Levenshtein distance FUZZY_MAX_DIST
    (and both ≥ FUZZY_MIN_LEN chars) are collapsed under the most-mentioned spelling.
    """
    by_token: Dict[Tuple[str, str], List[Mention]] = defaultdict(list)
    for m in mentions:
        by_token[(m.kind, m.value)].append(m)

    if fuzzy_merge:
        grouped = _fuzzy_merge_cashtags(dict(by_token))
    else:
        grouped = {k: (v, []) for k, v in by_token.items()}

    co_mentioned: List[Dict[str, Any]] = []
    single: List[Dict[str, Any]] = []

    for (kind, value), (entries, variants) in grouped.items():
        distinct_accounts = sorted({e.account for e in entries})
        entries_sorted = sorted(entries, key=lambda e: e.created_at, reverse=True)

        item = {
            "kind": kind,
            "value": value,
            "variants": variants,
            "accounts": distinct_accounts,
            "account_count": len(distinct_accounts),
            "mention_count": len(entries),
            "mentions": [
                {
                    "account": e.account,
                    "tweet_id": e.tweet_id,
                    "url": e.url,
                    "text": e.text,
                    "created_at": e.created_at,
                }
                for e in entries_sorted
            ],
        }

        if len(distinct_accounts) >= co_mention_threshold:
            co_mentioned.append(item)
        else:
            single.append(item)

    # Sort: most distinct accounts first, then total mentions, then token value for stability
    co_mentioned.sort(key=lambda x: (-x["account_count"], -x["mention_count"], x["value"]))
    single.sort(key=lambda x: (-x["mention_count"], x["value"]))

    return {"co_mentioned": co_mentioned, "single_mentioned": single}
