"""Extract crypto token mentions ($TICKER, EVM addresses, Solana addresses) from tweet text."""
import re
from dataclasses import dataclass
from typing import List, Set

# $TICKER: starts with $, then 2-10 alphanumerics (case-insensitive), leading char must be a letter.
# KOLs commonly write $pepe / $Wif in addition to $PEPE — all are normalized to uppercase later.
CASHTAG_RE = re.compile(r'(?<![A-Za-z0-9])\$([A-Za-z][A-Za-z0-9]{1,9})(?![A-Za-z0-9])')

# EVM (Ethereum/BSC/Base/Arbitrum/etc) address: 0x + 40 hex chars
EVM_RE = re.compile(r'\b(0x[a-fA-F0-9]{40})\b')

# Solana base58 address: alphabet excludes 0, O, I, l. Real mints are 43-44 chars;
# we accept 40-44 as a safety margin. Shorter base58-ish strings are almost always
# tweet IDs, media hashes, or JWT fragments — filtered out here.
SOLANA_RE = re.compile(r'(?<![A-Za-z0-9])([1-9A-HJ-NP-Za-km-z]{40,44})(?![A-Za-z0-9])')


@dataclass(frozen=True)
class Token:
    kind: str   # 'cashtag' | 'evm' | 'solana'
    value: str  # normalized: cashtag uppercase; addresses lowercase for EVM, original case for Solana

    def display(self) -> str:
        if self.kind == 'cashtag':
            return f'${self.value}'
        return f'{self.value[:6]}…{self.value[-4:]}'

    def link(self) -> str:
        if self.kind == 'cashtag':
            return f'https://x.com/search?q=%24{self.value}&src=cashtag_click'
        if self.kind == 'evm':
            return f'https://dexscreener.com/search?q={self.value}'
        if self.kind == 'solana':
            return f'https://dexscreener.com/solana/{self.value}'
        return '#'


def _looks_like_solana_mint(s: str) -> bool:
    """Heuristic: real mints mix upper, lower, and digits. Filters out plain-text false positives."""
    has_upper = any(c.isupper() for c in s)
    has_lower = any(c.islower() for c in s)
    has_digit = any(c.isdigit() for c in s)
    # Require at least two of three character classes (real addrs have all three).
    return sum([has_upper, has_lower, has_digit]) >= 2


def extract_tokens(text: str, blocklist: Set[str] | None = None) -> List[Token]:
    """Pull distinct tokens out of a tweet. blocklist is a set of UPPERCASE cashtag symbols to skip."""
    if blocklist is None:
        blocklist = set()

    found: List[Token] = []
    seen = set()  # (kind, value) dedupe within one tweet

    # Strip t.co URLs first — they often contain short alphanumeric paths that shouldn't match Solana regex.
    # We still want to scan them for cashtags/addresses though, so only strip the "https://t.co/xxxx" shell.
    scan_text = re.sub(r'https?://t\.co/\w+', ' ', text)

    # 1. Cashtags
    for m in CASHTAG_RE.finditer(scan_text):
        sym = m.group(1).upper()
        if sym in blocklist:
            continue
        key = ('cashtag', sym)
        if key in seen:
            continue
        seen.add(key)
        found.append(Token('cashtag', sym))

    # 2. EVM addresses (do before Solana so we can remove them from scan_text to avoid collision)
    evm_cleaned = scan_text
    for m in EVM_RE.finditer(scan_text):
        addr = m.group(1).lower()
        key = ('evm', addr)
        if key not in seen:
            seen.add(key)
            found.append(Token('evm', addr))
        evm_cleaned = evm_cleaned.replace(m.group(1), ' ')

    # 3. Solana addresses
    for m in SOLANA_RE.finditer(evm_cleaned):
        candidate = m.group(1)
        if not _looks_like_solana_mint(candidate):
            continue
        key = ('solana', candidate)
        if key in seen:
            continue
        seen.add(key)
        found.append(Token('solana', candidate))

    return found
