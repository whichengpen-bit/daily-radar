# 每日早报 · 开源模板

把你关心的来源揉成一份中文早报：自动抓取、去重、打分精选、AI 生成一句中文摘要，每天定时产出静态网页（可挂 GitHub Pages），可选 webhook / Telegram 推送。**不用买服务器，挂 GitHub Actions 就能跑；模型 key 用你自己的免费额度。**

默认五主题：**免费好康、AI、足球、币圈、时事热点**。来源全部可改，主题可增删。

## 快速开始（完整步骤，一次讲完）

1. **Fork 这个仓库**到你的 GitHub 账号。
2. **改配置**：把 `config.example.json` 复制成 `config.json`（仓库里已附一份相同的 `config.json` 可直接改）。在里面改：
   - `sources`：你想盯的来源清单（类型见下表），`enabled: false` 是关闭。
   - `categories`：主题分区，`max_items` 每区条数上限，`min_score` 入选门槛。
   - `keywords`：每个主题的打分关键词（正则 + 分数），不改也能跑。
   - `footer_links`：页脚链接，改成你自己的。
3. **填模型 key（可选但推荐）**：到仓库 `Settings → Secrets and variables → Actions`：
   - Secrets 新增 `LLM_API_KEY`：你的模型 API key（Groq / Gemini / DeepSeek / OpenAI 任一，免费额度即可）。
   - Variables 可选新增 `LLM_BASE_URL`、`LLM_MODEL` 换供应商；不填默认用 Groq 免费版（`https://api.groq.com/openai/v1` + `openai/gpt-oss-20b`）。
   - **不填 key 也能跑**，自动退回「标题 + 连结」模式，没有 AI 摘要。
   - key 只放 Secrets，**永远不要写进 `config.json` 或任何档案**。
4. **启用自动排程**：把仓库根目录的 `daily-briefing.yml.example` 移动到 `.github/workflows/daily-briefing.yml`（在 GitHub 网页上点该文件 → 编辑 → 改檔名路径即可；或本地 `mkdir -p .github/workflows && git mv daily-briefing.yml.example .github/workflows/daily-briefing.yml` 后推送）。
5. **开 GitHub Pages**：`Settings → Pages → Build and deployment → Source` 选 `Deploy from a branch`，Branch 选 `gh-pages` / `(root)`。第一次要先让 workflow 跑完一次才会出现 `gh-pages` 分支。
6. **手动跑第一次**：`Actions → Daily Briefing → Run workflow`。跑完后你的早报在 `https://<你的账号>.github.io/<仓库名>/`。
7. 之后每天北京时间 07:30 自动更新（改时间：编辑 `.github/workflows/daily-briefing.yml` 里的 cron，注意 cron 用 UTC）。

本地试跑：`python3 briefing.py --config config.json`（Python 3.11+，无第三方依赖）。产出在 `output/index.html` 和 `output/<日期>.md`。

## 来源类型

全部免登录可抓；单一来源失败只跳过并记录，不会整份早报挂掉。同一来源在同一分区最多占 2 条。

| 类型 | 配置字段 | 说明 |
|---|---|---|
| `rss` | `url`，可选 `url_contains` 过滤 | 任何 RSS/Atom |
| `hackernews` | `queries` 关键词，或 `front_page: true` 首页热门 | Algolia 公开 API |
| `github` | `query`、`min_stars`、`days` | 近 N 天新建高星仓库 |
| `reddit` | `subreddits` | 公开 JSON；注意：2026-12-29 实测 reddit.com 回 403，默认关闭，你的环境能抓再开 |
| `telegram` | `channels` 公开频道名 | 抓 `t.me/s/<频道>` 网页版 |
| `bluesky` | `actors` 账号 handle | 公开 API，免登录 |

**X（Twitter）不在默认来源里**：X 没有免登录的公开抓取方式，需要 Apify 等付费服务或登入状态，本模板不假装免费，所以没做。Google News / GDELT 实测会回 503/429，配置里有范例但默认关闭。

时事热点区默认来源：BBC News RSS、Hacker News 热门、Bluesky。只做新闻摘要与连结，标题照原文、摘要中性，不加立场评论。

## 推送（可选）

在 `config.json` 的 `push` 段开关：

- **通用 webhook**：`webhook_url` 填飞书 / 企业微信 / 自建服务的 webhook，送出 JSON `{"text": 早报Markdown, "date": 日期}`。
- **Telegram**：`telegram: true`，Secrets 填 `TELEGRAM_BOT_TOKEN`，`telegram_chat_id` 填频道/群组 id（或 Variables `TELEGRAM_CHAT_ID`）。

## 模型供应商（OpenAI 相容介面）

| 供应商 | `LLM_BASE_URL` | `LLM_MODEL` 范例 |
|---|---|---|
| Groq（默认，免费额度） | `https://api.groq.com/openai/v1` | `openai/gpt-oss-20b` |
| Gemini | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-2.5-flash` |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |

摘要提示词要求模型只能根据标题与简介写一句、不得加入未提供的事实；免费好康若提到绑卡/付费试用须明说。模型失败自动退回标题模式，不编造。

## 档案结构

```
briefing.py                     主程式（抓取/打分/摘要/产出/推送）
config.example.json             范例配置（五主题）
config.json                     你的配置（从范例复制改）
daily-briefing.yml.example  自动排程範例（啟用方法見步驟 4）
output/                         产出的早报（index.html + 每日 Markdown）
```

## 说明

- 足球与币圈区只整理新闻，不构成推荐或交易建议。
- 破解/绕付费类专案默认被 `exclude_pattern` 剔除，可自行调整。
- 范例页脚链接是作者的足球数据站 [Football Data Picks](https://footballdatapicks.com) 与免费 Telegram 频道 [@footballdatapicks](https://t.me/footballdatapicks)，fork 后改成你自己的即可。

MIT License，随便用、随便改。
