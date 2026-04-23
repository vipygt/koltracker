# HANDOFF — Crypto KOL Tracker

> 本文档是给**接手这个项目的人**（或未来的自己）看的快速上手指南，不是使用说明。
> 使用说明见 `README.md`。

代码量：~560 行 Python，专注 1 小时可完整理解。

---

## 1. 项目定位

**是什么**：每天自动扫描 X 上一批指定账号，提取他们提到的 crypto 代币信号（$TICKER + EVM/Solana 合约地址），重点标出**被多个账号共同提到**的代币，通过 Telegram 推送摘要。

**不是什么**：
- 不是 KOL 钱包追踪器（没有链上数据）
- 不是实时推送（每天批量跑一次）
- 不是情感分析（只做提取+去重+计数）
- 不是多链 DEX 聚合器

**核心价值假设**：共同提及 = 信号集中度高。单个 KOL 喊单易被操纵，但多个独立 KOL 在短时间内同时提到同一代币，更值得关注。

---

## 2. 架构与数据流

```
┌───────────────────┐
│ config.yaml       │  账号列表、阈值、黑名单
└─────────┬─────────┘
          │
          ▼
┌───────────────────┐   per account       ┌─────────────────────┐
│ tracker.py (main) ├────────────────────▶│ twitter_client.py   │
│                   │                     │ TwitterAPI.io REST  │
│                   │◀────────────────────┤                     │
└─────────┬─────────┘   {tweets: [...]}   └─────────────────────┘
          │
          │ raw tweet text
          ▼
┌───────────────────┐
│ extractor.py      │   3 正则: cashtag / EVM / Solana
│                   │   → List[Token]
└─────────┬─────────┘
          │
          │ Mention 对象列表（内存里）
          ▼
┌───────────────────┐
│ aggregator.py     │   group by (kind, value)
│                   │   → co_mentioned / single_mentioned
└─────────┬─────────┘
          │
          ▼
┌───────────────────┐
│ notifier.py       │   HTML 格式化 + 4000 字分块
│ Telegram          │
└───────────────────┘
```

**单向线性、完全无状态**：每次运行独立完成，不依赖上次结果。这是有意为之（见 §5 Q2）。

---

## 3. 模块职责

| 文件 | 职责 | 依赖 |
|---|---|---|
| `tracker.py` | 主入口，加载 config/env，驱动整个 pipeline | 所有其他模块 |
| `twitter_client.py` | 唯一和 TwitterAPI.io 通信的地方 | `requests` |
| `extractor.py` | 纯函数：文本 → `List[Token]` | 仅 `re` |
| `aggregator.py` | 纯函数：mentions → 分组聚合 + cashtag 拼写变体模糊合并（union-find + Levenshtein） | 无 |
| `notifier.py` | Telegram HTML 构造 + 发送 | `requests` |
| `test_extractor.py` | extractor 单测 | 仅 extractor |

**窄腰原则**：模块间只传标准 Python 数据结构（list、dict、dataclass）。换掉任一模块不影响其他。

---

## 4. 关键数据结构

### `Token` (extractor.py)
```python
@dataclass(frozen=True)
class Token:
    kind: str   # 'cashtag' | 'evm' | 'solana'
    value: str  # 归一化：cashtag 大写，EVM 小写，Solana 原大小写
```

### `Mention` (aggregator.py)
一次"某账号在某推中提到某 token"的事实：
```python
class Mention:
    account: str
    kind: str
    value: str
    tweet_id: str
    url: str
    text: str         # 截断到 500 字
    created_at: str   # ISO 8601 字符串
```

### `aggregate()` 的返回
```python
{
    "co_mentioned": [
        {
            "kind": "cashtag",
            "value": "PEPE",
            "variants": [],                         # 模糊合并进来的其他拼写；未合并时为 []
            "accounts": ["acc1", "acc2", "acc3"],   # 排序后的 distinct 账号
            "account_count": 3,
            "mention_count": 5,                     # 总提及次数
            "mentions": [...]                       # 完整 Mention 字典列表
        },
        ...
    ],
    "single_mentioned": [ ... ]  # 同样的结构
}
```

排序规则：`co_mentioned` 按 `account_count DESC, mention_count DESC`；`single_mentioned` 按 `mention_count DESC`。

---

## 5. 关键设计决策（FAQ 形式）

### Q1：为什么不用 X 官方 API？
2026 年 X 改成按量计费，每读一条推约 $0.01。30 账号 × 40 推 × 30 天 ≈ **$360/月**。TwitterAPI.io $0.00015/推，同等用量 ≈ **$5.4/月**。差 60 倍。对于个人项目这个价差决定性。

### Q2：为什么不做持久化？
初版 MVP 刻意无状态，理由：
- 每日摘要只需要当次拉的数据，用不到历史
- GitHub Actions 里持久化 SQLite 要折腾 cache/artifact/commit-back，明显增加复杂度
- 一旦需要历史趋势（"连续 N 天被提"），再加不晚。扩展路径见 §8

### Q3：为什么 `max_tweets_per_account` 默认 40？
TwitterAPI.io 一页 20 条。顶级 crypto KOL（如 gainzy, CryptoKaleo）一天能发 30+ 条。20 条不够覆盖 24 小时窗口。40 = 2 页 API 调用，足够安全；成本还是可控。

### Q4：为什么默认跳过 retweet？
如果 @A 转了 @B 的推，且 @A @B 都在追踪名单里，那条 RT 的 cashtag 会被两个账号同时记录 → 假的"共同提及"。跳过 RT 解决这个。代价：纯转推型 KOL 的表态会丢失。在 config 里可切换。

### Q5：Solana 正则为什么加启发式过滤？
base58 字母表较宽（除 `0OIl` 外全部字母+数字）。长度 32 字符的随机子串在普通文本里偶尔会意外匹配（某些 URL 路径、base64 片段）。`_looks_like_solana_mint` 要求混合至少两类字符（大写/小写/数字），短于 40 字符的要求三类都有。实测能砍掉绝大多数误报，真实 mint 地址稳定通过。

### Q6：共同提及阈值为什么默认 2？
最小"有效共识"。账号名单规模小（10-20）时，3 可能太严导致空摘要。名单 50+ 可以调到 3。

### Q7：为什么用 HTML 不用 Markdown 格式发 Telegram？
Telegram Markdown 对特殊字符很挑剔（`_`, `*`, `[` 在合约地址里很常见）转义麻烦。HTML 只需要 escape `<`, `>`, `&`，用 `html.escape()` 一把搞定。

### Q8：为什么不用 AsyncIO 并发拉账号？
账号 30-50 个，串行总耗时 <60s，完全可接受。并发会让调试和限流控制变复杂，没必要。

### Q9：模糊合并为什么放在 aggregator 不是 extractor？
Extractor 处理单条推文，看不到全局 —— 无法判断 `$ASTERIOD` 是拼错还是别的币。只有在全量收集完成后才能说"6 个账号用拼写 A，1 个用拼写 B，大概率是同一个币、选 A 做规范"。所以合并逻辑天然属于聚合阶段。

阈值选择（`FUZZY_MIN_LEN=6`、`FUZZY_MAX_DIST=2`，定义在 `aggregator.py` 顶部）：
- **min_len=6**：短 ticker 空间挤（$BTC/$BCH、$ETH/$ETC 都是合法独立币），字母差 1-2 个几乎肯定是不同项目，不碰
- **max_dist=2**：覆盖最常见的手抖模式（单字符换位、单字符插/删）。到 3 就会误伤真正的独立项目
- **union-find**：拼写簇可以传递扩展（A-B 距离 2，B-C 距离 2 也合并进同一簇），规范拼写按"账号数最多"选，保证主流写法胜出

如果 meme 币取名越来越魔怔（9+ 字符、拼写无边界），考虑把 `FUZZY_MAX_DIST` 提到 3 —— 但最好先攒几天数据看误合率。合约地址永远不走这条路径（hex 哪怕差 1 位就是完全不同的合约）。

---

## 6. 外部依赖 & 它们的脾气

### TwitterAPI.io
- **端点**：`GET /twitter/user/last_tweets?userName={name}`
- **文档**：<https://docs.twitterapi.io>
- **响应**：`{tweets: [...], next_cursor, has_next_page}`，tweet 对象字段：`id`, `text`, `url`, `createdAt`, `author`, 等
- **坑 A**：`createdAt` 有两种格式。老 Twitter 格式 `Wed Oct 10 20:19:24 +0000 2018` 和 ISO 8601。`parse_tweet_date` 做了双格式兼容
- **坑 B**：某些账号 `url` 字段可能缺失。`tracker.py` 里做了 fallback：`https://x.com/{account}/status/{id}`
- **坑 C**：分页 cursor 的字段名可能因 API 版本变化。`twitter_client.py` 容错两种命名
- **风险**：TwitterAPI.io 是爬 X 数据的第三方。X 如果加强反爬，可能临时断服。换源只需要改 `twitter_client.py` 一个文件，备选：Apify Twitter scraper、SociaVault、Data365

### Telegram Bot API
- **端点**：`POST https://api.telegram.org/bot{token}/sendMessage`
- **HTML 模式**：正文里 `<`, `>`, `&` 必须 escape（已做）
- **单条长度上限**：4096 字符。我们设 4000 留 buffer
- **坑 A**：太密集发会 429 rate limit。`notifier._send` 每次 sleep 0.4s
- **坑 B**：bot 必须被用户**先主动 /start**，否则 sendMessage 会报 "chat not found"
- **坑 C**：`disable_web_page_preview: true` 很重要，否则 dexscreener 链接会触发预览卡片，每条消息都一大截预览图很丑

### GitHub Actions
- 私有 repo 每月 3000 分钟免费额度。本 job 每次 <2 分钟，每月用量 <60 分钟
- Secrets 对 workflow 只读；我们代码也不打印 token
- **坑**：如果 repo 超过 60 天没活动，scheduled workflow 会自动 disable。手动跑一次即可恢复
- 日志里能看到 tracker.py 的 stdout，调试方便

---

## 7. 已知限制 & 坑

1. **无历史状态**：一个 token 连续 5 天被提到，看不出来。→ 见 §8 扩展
2. **转推归因粗糙**：`skip_retweets` 是 boolean，没有"只跳被追踪账号之间互转"的细粒度逻辑
3. **图片里的合约识别不了**：很多 meme 账号发图片卡片（CA 写图上）。需 OCR/视觉模型
4. **Quoted tweet 内容未处理**：A 引用 B 的推并评论，当前只看 A 自己的文字。B 推文里的 cashtag 丢失。可以用 `tw.get('quoted_tweet', {}).get('text')` 补
5. **多链混淆**：同一个 EVM 地址可能在 ETH/BSC/Base/Arbitrum 上部署不同合约。DexScreener search 会列出所有，但我们没做链路推断
6. **Cashtag 语义歧义**：`$LOVE`, `$HOPE` 既可能是真 meme 币也可能是普通英文表达。没有价格数据无法判断。依赖 blocklist 人工维护
7. **rate limit 在极端情况下可能触发**：如果账号列表调到 100+，串行拉加上 0.3s pacing 可能跑 1 分钟+。TwitterAPI.io 单账号限流没查到明确数字，遇到 429 可以加指数退避
8. **时区假设**：digest 头部时间戳用 config 里的 `timezone`，但 `lookback_hours` 始终基于 UTC "现在" 往回数。如果 GitHub Actions cron 和 config timezone 不匹配，窗口会和用户直觉差几小时

---

## 8. 扩展指南：常见需求 → 改哪儿

### 8.1 加 SQLite 持久化 + 跨天趋势
1. 新建 `database.py`：
   ```python
   # 表: mentions (account, kind, value, tweet_id, url, text, created_at)
   #     有 UNIQUE(account, kind, value, tweet_id) 避免重复
   ```
2. `tracker.py` 里 `mentions.append(...)` 之后加 `db.insert(...)`
3. 新加 `trend_analysis(db, days=7)`：查 mentions 表，按天 group，找出连续出现的 token
4. GitHub Actions 持久化 DB 有三条路：
   - **artifact 方式**：workflow 结束上传 `mentions.db` 为 artifact，下次开头下载。90 天自动过期
   - **cache 方式**：用 `actions/cache` + 日期 key。有点 hack
   - **commit back**：workflow 里 `git add mentions.db && git commit && git push`。最简单但 repo 会膨胀。需要 `permissions: contents: write`

### 8.2 接入 DexScreener 价格数据
DexScreener 免费 API：`GET https://api.dexscreener.com/latest/dex/tokens/{address}`
- 在 `notifier.py` 的 `_format_item` 里，对 EVM/Solana token 多调一次，把价格/24h 涨跌/流动性塞进输出
- 限流：60 req/min，一次 digest 几十个 token 不会触发
- 对 cashtag 无效（DexScreener 不按 ticker 查）

### 8.3 加 AI 点评（用 Claude API）
在 `notifier.py` 发送前，对 top N co-mentioned token 调 Claude API：
- 新加 env `ANTHROPIC_API_KEY`
- 把该 token 的所有原文（`item['mentions'][*]['text']`）拼接送进去
- Prompt: "以下是多个 KOL 关于同一代币的推文，用一句中文总结他们关注它的共同原因"
- 只对 `co_mentioned[:5-10]` 跑以控制成本

### 8.4 多渠道推送
复制 `notifier.py` 成 `notifier_discord.py` / `notifier_email.py`：
- Discord webhook：`POST https://discord.com/api/webhooks/{id}/{token}`，JSON body `{"content": "..."}`
- 邮件：用 SMTP 或 SendGrid/Resend
- `tracker.py` 里全部调一遍

### 8.5 支持 X List 代替手动账号名单
TwitterAPI.io 有端点拉 List members：`/twitter/list/members?listId=xxx`
- config 改成 `list_id: "1234567890"` 代替 `accounts: []`
- `tracker.py` 开头先拉 list members 填进 `accounts`

### 8.6 改成实时监控
超出当前架构。TwitterAPI.io 有 WebSocket 流式端点 `/twitter-stream`，可订阅账号实时新推。要求：
- 常驻进程（Fly.io free tier / Railway / VPS）
- 不能再用 GitHub Actions（它是定时不是长连接）
- 共同提及逻辑要改成滑动窗口（比如过去 6 小时）

---

## 9. 调试指南

### Telegram 收不到消息
1. `https://api.telegram.org/bot<token>/getMe` → 看 `ok: true`
2. `https://api.telegram.org/bot<token>/getUpdates` → 能看到你发给 bot 的消息、`chat.id` 对得上
3. **最常见原因**：你必须**主动先**给 bot 发过消息，否则 "chat not found"

### TwitterAPI.io 返回空
1. 账号名对吗？`https://x.com/{username}` 验证
2. 账号是否被 X 限流/保护/封号？第三方工具拿不到
3. API key 余额用完？twitterapi.io 后台 dashboard 看

### 提取结果不对
最快：
```bash
python test_extractor.py  # 跑预置 case
# 或写一次性脚本：
python -c "from extractor import extract_tokens; print(extract_tokens('你的文本', set()))"
```

### GitHub Actions 跑失败
Actions tab → 点进失败的 run → 展开 "Run tracker" 步骤，看 stdout。top 3 常见：
- `missing required env var` → Secret 没设或名字拼错
- `401/403` → TwitterAPI.io key 错或余额 0
- `400 chat not found` → Telegram chat_id 错

---

## 10. 运维 & 成本

### 当前用量（30 账号）
- TwitterAPI.io: ~1200 推/天 × $0.00015 ≈ **$5.4/月**
- Telegram: 免费
- GitHub Actions: 免费额度的 2%

### 扩到 60 账号
- 成本近似线性到 **~$11/月**
- GitHub Actions 单次运行 3-4 分钟

### 紧急 kill switch
GitHub repo → Actions → 选 "Daily Crypto KOL Digest" → 右上角 "..." → Disable workflow

### 监控自己
目前没有"脚本跑失败时告警"的机制。简单做法：
- GitHub Actions 有失败时自动发邮件到 repo owner（默认开启）
- 想要更实时可以在 tracker.py 外层包 try/except，失败时直接给 Telegram 发错误消息

---

## 11. TODO / 未来工作

按优先级：

- [ ] **告警机制**：脚本失败时主动通知，而不是静默
- [ ] **SQLite 持久化**：跨天趋势（"连续 N 天被提"是强信号）
- [ ] **引用推文内容提取**：quoted_tweet 里的 cashtag / CA
- [ ] **DexScreener 价格/流动性**：在摘要里直接看到当前状态
- [ ] **Claude API 点评**：top co-mention 自动生成 1 句中文解读
- [ ] **X List 支持**：从 list id 动态拉账号，不用手动维护
- [ ] **图片 OCR**：提取 meme 卡片里的合约地址
- [ ] **Web dashboard**：Cloudflare Pages + D1 存历史

---

## 12. 上下文记录（Why context）

- **用户**：Tokyo 的 crypto 个人投资者，关注几十个 X 账号
- **原始需求**：每天想知道这些人发了什么代币，尤其共同提及的
- **预算**：愿意每月花 $5-10
- **推送渠道选型**：选 Telegram（手机方便 + 支持 HTML 链接）
- **拒绝的方案**：
  - Kaito/Cookie.fun 等现成平台（账号名单是他们的，不能自定义）
  - X 官方 API（贵 60 倍）

---

## 13. 紧急联系 & 恢复

### Dependencies 都挂了怎么办
1. TwitterAPI.io 挂：改 `twitter_client.py` 换成 Apify actor 或 SociaVault。API 形状类似
2. Telegram 挂：临时改 notifier 往 Discord webhook / email 发
3. GitHub Actions 挂：本地 cron 或者 VPS 临时跑

### Secrets 泄露了怎么办
1. TwitterAPI.io dashboard → rotate API key
2. Telegram: @BotFather → `/revoke` 老 token → 新 token
3. GitHub repo → Settings → Secrets → 更新所有三个

---

*本文档 ≈ 代码的"操作手册 + 设计笔记"。每次重大改动时同步更新相关章节。保持和代码同步的文档比完美但过时的文档更有价值。*
