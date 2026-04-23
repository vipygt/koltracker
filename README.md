# Crypto KOL Tracker

每天监控 X (Twitter) 上你关注的账号发了哪些 crypto 代币，**自动聚合共同提及**，通过 Telegram 推给你。

## 功能

- 批量拉取 N 个账号过去 24 小时的推文（通过 TwitterAPI.io，约为 X 官方 API 3% 的价格）
- 提取三类代币信号：
  - **$TICKER** 股票式符号（$BTC、$PEPE 等）
  - **EVM 合约地址**（`0x...`，40 位 hex）
  - **Solana 合约地址**（base58，32–44 位）
- **模糊合并拼写变体**：$ASTEROID / $ASTERIOD / $ATERROID 自动并成一个信号
- 聚合分析：哪些代币被 ≥N 个账号共同提到
- 生成 Telegram 摘要，每个代币附带：提到它的账号列表、最新原推链接、DexScreener 跳转
- 通过 **GitHub Actions** 免费定时运行

## 目录结构

```
crypto-kol-tracker/
├── tracker.py              # 主入口
├── twitter_client.py       # TwitterAPI.io 封装
├── extractor.py            # 代币提取（正则）
├── aggregator.py           # 共同提及聚合 + 模糊合并
├── notifier.py             # Telegram 推送
├── test_extractor.py       # 提取逻辑单元测试
├── config.yaml             # 账号列表 + 参数
├── requirements.txt
├── .env.example            # 密钥模板（复制成 .env 填真值）
├── .gitignore              # 排除 .env 等敏感文件
├── HANDOFF.md              # 接手说明（设计决策/坑/扩展路径）
└── .github/workflows/daily.yml   # 每日定时任务
```

## 前置准备

### 1. 注册 TwitterAPI.io 并拿 Key

访问 <https://twitterapi.io> → 注册 → 在 Dashboard 复制 API Key。
价格：$0.15 per 1,000 tweets（即 $0.00015 一条）。

**成本估算**：30 个账号 × 每天拉 40 条 × 每天跑 1 次 ≈ **每月 $5.4**。

### 2. 创建 Telegram Bot

1. 在 Telegram 里找 **@BotFather**，发 `/newbot`
2. 按提示命名，拿到形如 `123456789:AAH...` 的 **Bot Token**
3. **让 bot 有话可说**：先找到你自己的 Chat ID
   - 方法：给你的 Bot 随便发一条消息
   - 然后浏览器打开 `https://api.telegram.org/bot<你的bot_token>/getUpdates`
   - 返回的 JSON 里找 `chat.id` 字段，这就是你的 **Chat ID**

### 3. 编辑 `config.yaml`

配置分四段，改谁在哪一目了然：

```yaml
# --- 账号 ---
accounts:
  - someaccount
  - anotheraccount

# --- 抓取参数 ---
lookback_hours: 24              # 回看小时数，和定时间隔匹配
max_tweets_per_account: 20      # 每账号最多抓几条（3 账号小池用 20；30+ 账号用 40）
skip_retweets: true             # 跳过转推避免重复计数

# --- 信号参数 ---
co_mention_threshold: 2         # 几个账号同提才算"共同信号"
                                # 小池（<5 账号）用 2；大池（>20）建议 3
fuzzy_merge_cashtags: true      # 合并 cashtag 拼写变体（见下文 "模糊合并"）
blocklist:                      # 忽略的 cashtag（稳定币/法币已预置）
  - USD / USDT / USDC / DAI / BUSD
  - USDE / FDUSD / PYUSD / TUSD  # 现代常见稳定币
  - EUR / GBP / JPY / CNY        # 法币
  # 按需打开：BTC / ETH / SOL / WBTC / WETH / STETH

# --- 输出参数 ---
timezone: "Asia/Shanghai"       # 摘要头部时间戳时区
top_co_n: 20                    # 共同提及 section 展示多少个
top_single_n: 10                # 单账号 section 展示多少个
```

**调优提示：**
- 想要更精准信号：把 `co_mention_threshold` 调到 3 或 4
- 大盘币（$BTC / $ETH）霸占榜单：把它们加到 `blocklist`
- 成本控制：降 `max_tweets_per_account` 或把 `lookback_hours` 改成 12 并每 12 小时跑一次

### 模糊合并（拼写变体聚合）

KOL 发 meme 币经常手抖，同一个币会出现多种拼写，自然聚合会把它们拆成多条弱信号。`fuzzy_merge_cashtags: true` 会把"足够像"的 cashtag 并到一起：

- **触发条件**：两个 ticker 都 ≥ 6 个字符，且 Levenshtein 距离 ≤ 2
- **规范拼写**：选被最多账号提到的那个；其余作为"变体"显示
- **只对 cashtag 生效**：合约地址（EVM / Solana）永远严格比对

实例：`$ASTEROID` × 4 + `$ASTERIOD` × 2 + `$ATERROID` × 1 → 合并成 `$ASTEROID — 6 账号 / 7 推`，摘要里附带 `✎ 含变体拼写: $ASTERIOD, $ATERROID`。

短 ticker（`$BTC` / `$BCH`、`$ETH` / `$ETC`）因为 `min_len=6` 永远不会被错合。

阈值定义在 `aggregator.py` 顶部（`FUZZY_MIN_LEN`、`FUZZY_MAX_DIST`），想紧/松直接改常量：距离调到 1 更保守、min_len 降到 5 更激进。

## 本地测试

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 创建 .env
cp .env.example .env
# 编辑 .env，填三个密钥：
#   TWITTERAPI_IO_KEY
#   TELEGRAM_BOT_TOKEN
#   TELEGRAM_CHAT_ID

# 3. 跑提取器单测
python test_extractor.py

# 4. 干跑（抓取+聚合，但摘要只打印到终端、不发 TG）
#    dry-run 模式下 TG 凭据可以不填，适合调 blocklist / 阈值
python tracker.py --dry-run

# 5. 真跑一次（推送 TG）
python tracker.py
```

跑完末尾会打印一行**成本估算**：

```
▶  estimated cost: $0.0089 (59 × $0.00015)
```

方便实时看这一单花了多少。

### macOS 本地有代理（Clash / Surge 等）

如果本机跑 `Surge` / `ClashX` / `V2RayU` 之类，Python `requests` 会自动捡起系统代理，可能导致 Telegram 推送 SSL 握手超时。**解决：** 在 `.env` 里加两行告诉 requests 这两个域名直连即可：

```
NO_PROXY=api.telegram.org,api.twitterapi.io
no_proxy=api.telegram.org,api.twitterapi.io
```

（部署到 GitHub Actions 不需要这两行，但放着也不碍事。）

跑完你应该在 Telegram 收到一条形如：

```
🪙 Crypto KOL 日报
2026-04-18 08:00 → 2026-04-19 08:00
追踪 30 个账号 · 共同信号 5 / 单独提及 47

🔥 共同提及（多个账号同时发）

🏷️ $PEPE — 4 账号 / 7 推
  👥 @acc1  @acc2  @acc3  @acc4
  🔗 @acc1 原推

🏷️ $ASTEROID — 6 账号 / 8 推
  ✎ 含变体拼写: $ASTERIOD, $ATERROID
  👥 @acc1  @acc2  @acc3  @acc4  @acc5  @acc6
  🔗 @acc1 原推

🟪 SOL 7GCihg…W2hr — 3 账号 / 3 推
  👥 @acc5  @acc6  @acc7
  🔗 @acc5 原推
  7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr
...
```

## 部署到 GitHub Actions（推荐，免费）

1. 把这个项目 push 到一个 GitHub 仓库（**建议设为私有**，因为 config 里有你的账号列表）
2. 进 repo → Settings → Secrets and variables → Actions → **New repository secret**，添加三个：
   - `TWITTERAPI_IO_KEY`
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
3. 默认定时：**每天 UTC 23:00 = JST 08:00**。想改时间编辑 `.github/workflows/daily.yml` 里的 cron：
   ```yaml
   - cron: '0 23 * * *'   # 分 时 日 月 周（UTC）
   ```
4. 去 Actions tab → 点 "Daily Crypto KOL Digest" → "Run workflow" 手动触发一次测试

## 部署到 VPS（备选）

如果已有 VPS、不想账号列表上 GitHub、或准备后续加 SQLite 持久化，可以走这条路。脚本本身无状态跑完即退，挂定时即可。

```bash
# 1. 传代码（推荐 git，后续 git pull 更新方便；或 rsync/scp 整目录）
ssh user@your-vps
sudo apt install -y python3-venv git       # Debian/Ubuntu
git clone git@github.com:你/koltracker.git
cd ~/koltracker

# 2. 装依赖（venv，别污染系统 Python）
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 3. 放 .env（.env 不在 git 里，scp 从本机传，或 cp .env.example .env 后手填）
scp ~/cc/koltracker/.env user@your-vps:~/koltracker/.env
ssh user@your-vps "chmod 600 ~/koltracker/.env"

# 4. 手动 dry-run 验证
.venv/bin/python tracker.py --dry-run

# 5. 挂定时（cron 方式，简单够用）
crontab -e
# 加一行（UTC 23:00 = JST 08:00）：
# 0 23 * * * cd /home/你/koltracker && .venv/bin/python tracker.py >> run.log 2>&1
```

想要更好的日志和失败可见性可以改用 systemd timer，建 `koltracker.service`（`Type=oneshot`）+ `koltracker.timer`（`OnCalendar=*-*-* 23:00:00 UTC`、`Persistent=true`），`journalctl -u koltracker` 查日志。

**密钥安全底线**：`.env` 永远不进 git（`.gitignore` 已排除），只通过 scp / 手填方式放到目标机器。如果不小心泄漏，立刻去 TwitterAPI.io dashboard 轮换 key、BotFather `/revoke` 换 token。

## 常见微调

**调 config 前先干跑预览**：`python tracker.py --dry-run` 只打印摘要不推送 TG，可以反复调 `blocklist` 和 `co_mention_threshold` 看效果。

**想提高信号精度**：`co_mention_threshold: 3` 或 `4`（要更多账号同时发才推送）

**想追踪更多账号又担心成本**：把 `max_tweets_per_account` 调低到 25，或者把定时改成每 12 小时一次（`lookback_hours: 12`）

**想加黑名单**：`blocklist` 里加进去（例如某些你不关心的老 L1、meme 代币）

**发现合约地址误报**：extractor.py 里 `_looks_like_solana_mint` 函数可以加更严的规则

**模糊合并误合 / 漏合**：`aggregator.py` 顶部的 `FUZZY_MIN_LEN` / `FUZZY_MAX_DIST` 直接改；完全不合就在 config 里设 `fuzzy_merge_cashtags: false`

**想加多一个推送渠道（邮件 / Discord）**：拷贝一份 `notifier.py` 改写成对应的 webhook

## 架构和成本总结

| 项 | 值 |
|---|---|
| 数据源 | TwitterAPI.io（非官方，但稳定） |
| 每月成本 | ~$5–10（30–50 账号，每天跑 1 次） |
| 部署 | GitHub Actions（免费 2000 分钟/月，每次跑 < 2 分钟） |
| 依赖 | 只有 `requests`、`pyyaml`、`python-dotenv` |
| 数据存储 | 默认无状态，每次运行独立 |

## TODO

- [ ] **账号重要性 / 优先级加权**：当前所有 KOL 对"共同提及"贡献同等权重（每人 1 票）。想给不同账号设权重（历史准确率高的 KOL 算 2 票、新加的观察位算 0.5 票之类），让信号更反映"真正该关注谁"。
  - 算法待定，候选思路：手动在 config 里给每个账号标 `weight`；或根据历史数据自动打分（命中率 / 首发率 / 跟风率），需要先攒几周数据
  - 决定前先想清楚：评价一个 KOL 的"准确"定义是什么（代币后续涨幅？DEX 流动性增长？被更多 KOL 跟进？）

## 未来可扩展方向

- 加入 **SQLite** 持久化，跟踪"某代币被连续 N 天提到"趋势（GitHub Actions 里 DB 可以用 artifact 或 commit 回 repo 方式持久化）
- 结合 **DexScreener API** 把代币价格、流动性直接拉进摘要
- 加入 **AI 摘要**（用 Claude API）生成每个代币 2 句话的上下文评论
- 监控不仅推文还包括 KOL 的 **Retweet / Reply**（需要用 `advanced_search` 端点）

---

祝挖矿愉快 ⛏️
