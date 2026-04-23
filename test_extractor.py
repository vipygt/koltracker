"""Quick sanity-check for the extractor. Run: python test_extractor.py"""
from extractor import extract_tokens


TESTS = [
    (
        "Just aped $PEPE and $WIF. Feeling bullish on $SOL too.",
        {"PEPE", "WIF", "SOL"},
    ),
    (
        "New meme on Sol: 7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr looks promising",
        {"7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr"},
    ),
    (
        "Uniswap deployer just launched at 0xdAC17F958D2ee523a2206206994597C13D831ec7",
        {"0xdac17f958d2ee523a2206206994597c13d831ec7"},
    ),
    (
        # $100 should NOT match (numbers not allowed as first char after $).
        # $TICKER WILL match — any ALLCAPS $... is a valid cashtag shape.
        # Adding 'TICKER' to your blocklist is the fix if you want to ignore it.
        "I just spent $100 on a pizza. Not a $TICKER.",
        {"TICKER"},
    ),
    (
        "Stable $USDC and $USDT filtered by blocklist",
        set(),
    ),
    (
        # Multiple types in one tweet
        "$BONK pumping! Contract: DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263 on Solana",
        {"BONK", "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"},
    ),
    (
        # Lowercase / mixed-case cashtags should be caught and normalized to uppercase.
        "loaded up on $pepe and $Wif this morning",
        {"PEPE", "WIF"},
    ),
    (
        # Short base58-ish strings (tweet IDs, media hashes) must NOT match Solana.
        "checkout https://pbs.twimg.com/media/Gx9Kp2aW0AA1bZc look at this",
        set(),
    ),
]

BLOCKLIST = {"USD", "USDT", "USDC", "DAI"}


def main() -> int:
    passed = 0
    failed = 0
    for text, expected in TESTS:
        tokens = extract_tokens(text, BLOCKLIST)
        got = {t.value for t in tokens}
        if got == expected:
            print(f"✓  {text[:60]}...")
            passed += 1
        else:
            print(f"✗  {text[:60]}...")
            print(f"   expected: {expected}")
            print(f"   got:      {got}")
            failed += 1
    print(f"\n{passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
