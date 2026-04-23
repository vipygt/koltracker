"""Send the daily digest to Telegram. Splits long digests into multiple messages."""
import html
import time
import requests
from datetime import datetime
from typing import Dict, List, Any


TG_MAX = 4000  # Telegram's hard limit is 4096; leave headroom.
MAX_ATTEMPTS = 3
TIMEOUT = 60  # generous: local proxies / slow links on push side are common


class TelegramNotifier:
    def __init__(self, bot_token: str, chat_id: str, dry_run: bool = False):
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.api = f"https://api.telegram.org/bot{bot_token}"
        self.dry_run = dry_run

    def _send(self, text: str) -> None:
        if self.dry_run:
            print("─" * 60)
            print(text)
            print("─" * 60)
            return

        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        last_err: Exception | None = None
        for attempt in range(MAX_ATTEMPTS):
            try:
                resp = requests.post(
                    f"{self.api}/sendMessage",
                    json=payload,
                    timeout=TIMEOUT,
                )
                if resp.status_code == 429 or resp.status_code >= 500:
                    print(f"  ! telegram HTTP {resp.status_code} (attempt {attempt + 1}/{MAX_ATTEMPTS})")
                    if attempt < MAX_ATTEMPTS - 1:
                        time.sleep(2 ** attempt)
                        continue
                if not resp.ok:
                    print(f"  ! telegram error: {resp.status_code} {resp.text}")
                resp.raise_for_status()
                time.sleep(0.4)  # avoid hitting TG rate limits when we chunk
                return
            except requests.RequestException as e:
                last_err = e
                print(f"  ! telegram send failed (attempt {attempt + 1}/{MAX_ATTEMPTS}): {e}")
                if attempt < MAX_ATTEMPTS - 1:
                    time.sleep(2 ** attempt)
        raise RuntimeError(f"telegram send failed after {MAX_ATTEMPTS} attempts: {last_err}")

    def send_digest(
        self,
        aggregated: Dict[str, List[Dict[str, Any]]],
        window_start: datetime,
        window_end: datetime,
        accounts_tracked: int,
        top_co_n: int = 20,
        top_single_n: int = 10,
    ) -> None:
        co = aggregated["co_mentioned"]
        single = aggregated["single_mentioned"]

        header = (
            f"🪙 <b>Crypto KOL 日报</b>\n"
            f"<i>{window_start:%Y-%m-%d %H:%M} → {window_end:%Y-%m-%d %H:%M}</i>\n"
            f"追踪 <b>{accounts_tracked}</b> 个账号 · "
            f"共同信号 <b>{len(co)}</b> / 单独提及 <b>{len(single)}</b>"
        )

        if not co and not single:
            self._send(header + "\n\n📭 本时段无代币信号")
            return

        sections: List[str] = []

        if co:
            sections.append("\n🔥 <b>共同提及（多个账号同时发）</b>")
            for item in co[:top_co_n]:
                sections.append(_format_item(item, show_accounts=True))

        if single:
            sections.append("\n\n👤 <b>单账号高频提及</b>")
            for item in single[:top_single_n]:
                sections.append(_format_item(item, show_accounts=True))

        # Chunk messages to fit Telegram's limit
        self._send_chunked(header, sections)

    def _send_chunked(self, header: str, sections: List[str]) -> None:
        buf = header
        for section in sections:
            # Safeguard: a single section that already exceeds the limit (e.g. a token
            # with hundreds of accounts in some future expansion) must be truncated
            # or the send will fail outright.
            if len(section) > TG_MAX:
                section = section[: TG_MAX - 16] + "\n…(已截断)"
            piece = "\n" + section
            if len(buf) + len(piece) > TG_MAX:
                self._send(buf)
                buf = section  # start new message with the section (no header repeat)
            else:
                buf += piece
        if buf:
            self._send(buf)


def _format_item(item: Dict[str, Any], show_accounts: bool) -> str:
    kind = item["kind"]
    value = item["value"]

    if kind == "cashtag":
        display = f"${value}"
        link = f"https://x.com/search?q=%24{value}&src=cashtag_click"
        tag = "🏷️"
    elif kind == "evm":
        display = f"{value[:6]}…{value[-4:]}"
        link = f"https://dexscreener.com/search?q={value}"
        tag = "🟦 EVM"
    elif kind == "solana":
        display = f"{value[:6]}…{value[-4:]}"
        link = f"https://dexscreener.com/solana/{value}"
        tag = "🟪 SOL"
    else:
        display = html.escape(value)
        link = "#"
        tag = "•"

    lines: List[str] = []
    lines.append(
        f'\n{tag} <a href="{link}"><b>{html.escape(display)}</b></a> '
        f'— <b>{item["account_count"]}</b> 账号 / {item["mention_count"]} 推'
    )

    # Surface fuzzy-merged alternate spellings so the reader can see what was folded in
    variants = item.get("variants") or []
    if variants:
        variants_str = ", ".join(f"${html.escape(v)}" for v in variants)
        lines.append(f"  ✎ 含变体拼写: {variants_str}")

    if show_accounts and item["accounts"]:
        accounts_str = "  ".join(f"@{html.escape(a)}" for a in item["accounts"][:8])
        extra = "" if len(item["accounts"]) <= 8 else f" +{len(item['accounts']) - 8}"
        lines.append(f"  👥 {accounts_str}{extra}")

    # Attach the most recent tweet link as proof
    if item["mentions"]:
        first = item["mentions"][0]
        lines.append(
            f'  🔗 <a href="{first["url"]}">@{html.escape(first["account"])} 原推</a>'
        )

    # For contract addresses, also offer the raw address for quick copy
    if kind in ("evm", "solana"):
        lines.append(f"  <code>{html.escape(value)}</code>")

    return "\n".join(lines)
