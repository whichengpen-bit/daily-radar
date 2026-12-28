# 每日早报 · 免费开源模板

每天早上自动给你整理一份中文早报。

它会自动去各网站抓最新消息，挑出重要的，翻成中文一句话，做成一页网页给你看。默认五类：**免费好康、AI、足球、币圈、时事热点**，想看什么类、盯哪些网站，都可以自己改。

不用买服务器，全部免费。懂一点电脑的人，照下面步骤十分钟能架好。

## 教学：一步一步来

先准备一个 GitHub 账号（没有就到 github.com 免费注册），然后照顺序做：

**第 1 步：把这个项目复制到你的账号**
打开本页右上角的 **Fork** 按钮，点下去，再点绿色的 **Create fork**。这样你的账号下就多了一份一模一样的项目，后面都在你自己那份里操作。

**第 2 步：打开自动排程（让它每天自己跑）**
在你复制好的项目里，点开 `daily-briefing.yml.example` 这个文件，点右上角铅笔图标（编辑），把最上面的文件名改成 `.github/workflows/daily-briefing.yml`，然后点绿色 **Commit changes** 保存。
改完之后，项目上方会出现 **Actions** 这一页，代表自动排程开好了。

**第 3 步：填一把免费钥匙（可选，不填也能跑）**
这把钥匙是让 AI 帮你把英文标题翻成中文摘要用的，免费申请：
1. 到 aistudio.google.com/apikey 用 Google 账号登录，点 Create API key（一串字母数字）。
2. 回到你的项目，点上方 **Settings**，左边菜单点 **Secrets and variables → Actions**。
3. 点 **New repository secret**，名字填 `LLM_API_KEY`，下面贴上刚才那串 key，点 **Add secret**。

不填这步也能跑，只是早报只有标题和链接、没有中文摘要。key 只填在这里，**不要写进任何文件里**。

**第 4 步：手动跑第一次**
点上方 **Actions**，左边点 **Daily Briefing**，右边点 **Run workflow**，再点绿色按钮确认。等一两分钟，出现绿色勾勾就是跑成功了。

**第 5 步：打开你的早报网页**
点 **Settings → Pages**，Source 选 **Deploy from a branch**，Branch 选 **gh-pages**，点 **Save**。
之后你的早报网址就是 `https://你的账号.github.io/daily-radar/`，每天北京时间中午 12:00 自动更新。

## 想改成你自己的

点开 `config.json`，点铅笔图标编辑，改完点 **Commit changes**：
- 想盯别的网站：改 `sources` 里的清单，`enabled: false` 表示这一条关掉。
- 想换主题：改 `categories`，每区最多几条、门槛多高都在这里。
- 页脚链接：改 `footer_links` 成你自己的。

不改也能直接跑，默认就是上面五类。

## 它能抓哪些地方

全部不用登录就能抓，某个网站抓不到只会跳过那一条，不会整份早报挂掉。

| 来源 | 说明 |
|---|---|
| RSS | 任何网站的订阅源，填网址就行 |
| Hacker News | 国外科技圈热帖，可按关键词或看首页热门 |
| GitHub | 近几天新建的高星开源项目 |
| Telegram | 公开频道，填频道名 |
| Bluesky | 公开账号，免登录 |
| Reddit | 默认关着：2026-12-29 实测被挡，你那边能抓再打开 |

**X（推特）不在里面**：X 没有免费公开的抓法，要付费服务或登录状态，这个模板不假装免费，所以没做。

## 推送到手机（可选）

在 `config.json` 的 `push` 段打开开关：
- **飞书 / 企业微信**：把群机器人的 webhook 网址填进 `webhook_url`，每天早报会直接发到群里。
- **Telegram**：`telegram` 改成 `true`，在 Secrets 里加 `TELEGRAM_BOT_TOKEN`，频道 id 填 `telegram_chat_id`。

## 换别的 AI 也可以

默认用 Gemini 免费额度。想换 Groq、DeepSeek 或 OpenAI，在 **Settings → Secrets and variables → Actions → Variables** 里加两项：`LLM_BASE_URL` 和 `LLM_MODEL`，填法如下：

| 供应商 | LLM_BASE_URL | LLM_MODEL 例子 |
|---|---|---|
| Groq（默认，免费） | `https://api.groq.com/openai/v1` | `openai/gpt-oss-20b` |
| Gemini | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-2.5-flash` |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |

AI 只根据标题和简介写一句话，不会自己编内容；AI 挂了就自动退回只有标题的模式。

## 文件说明

```
briefing.py                  主程序（抓消息、挑重点、翻中文、做网页、推送）
config.json                  你的设置（改这个）
config.example.json          设置范例
daily-briefing.yml.example   自动排程范例（启用方法见教学第 2 步）
output/                      每天产出的早报
```

## 说明

- 足球和币圈区只整理新闻，不构成推荐或交易建议。
- 页脚默认是作者的足球数据站 [Football Data Picks](https://footballdatapicks.com) 和免费 Telegram 频道 [@footballdatapicks](https://t.me/footballdatapicks)，复制后改成你自己的即可。

MIT 授权，随便用、随便改。
