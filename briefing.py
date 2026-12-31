#!/usr/bin/env python3
"""每日早报 · 开源模板

抓取你自己配置的来源（RSS / Hacker News / GitHub / Reddit /
Telegram 公开频道 / Bluesky），去重、打分、精选，用你自己的模型
API key 生成中文一句摘要，产出静态 HTML + Markdown 早报，
可选 webhook / Telegram 推送。

无第三方依赖，Python 3.11+ 标准库即可。
用法: python3 briefing.py [--config config.json] [--no-model]
模型 key 只从环境变量读（LLM_API_KEY），绝不写进配置文件。
"""
import argparse, hashlib, html, json, os, re, sys, time
import urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

UA = {"User-Agent": "Mozilla/5.0 (compatible; daily-briefing/1.0)"}
NOW = time.time()


def fetch(url, timeout=20, data=None, headers=None):
    h = dict(UA)
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h, data=data)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def parse_date(s):
    if not s:
        return None
    s = str(s).strip()
    try:
        return parsedate_to_datetime(s).timestamp()
    except Exception:
        pass
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def strip_ns(tag):
    return tag.rsplit("}", 1)[-1]


def clean(text, limit=400):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()[:limit]


# ---------- 来源抓取（全部免登录；X 不在此列，见 README） ----------

def from_rss(src):
    items = []
    root = ET.fromstring(fetch(src["url"]))
    for el in root.iter():
        if strip_ns(el.tag) not in ("item", "entry"):
            continue
        d = {}
        for child in el:
            name = strip_ns(child.tag)
            if name == "link":
                d["link"] = child.get("href") or (child.text or "").strip()
            elif name in ("title", "pubDate", "published", "updated",
                          "description", "summary", "content"):
                d[name] = (child.text or "").strip()
        if d.get("title") and d.get("link"):
            if src.get("url_contains") and src["url_contains"] not in d["link"]:
                continue
            items.append({
                "title": clean(d["title"], 300), "url": d["link"],
                "published": parse_date(d.get("pubDate") or d.get("published")
                                        or d.get("updated")),
                "summary": clean(d.get("description") or d.get("summary")
                                 or d.get("content") or ""),
                "source": src["name"], "category": src["category"]})
    return items[:40]


def from_hackernews(src):
    items = []
    queries = src.get("queries", [])
    if src.get("front_page"):
        queries = [None] + queries
    for q in queries:
        if q is None:  # 首页热门
            u = ("https://hn.algolia.com/api/v1/search?"
                 + urllib.parse.urlencode({"tags": "front_page", "hitsPerPage": 20}))
        else:
            u = "https://hn.algolia.com/api/v1/search_by_date?" + urllib.parse.urlencode(
                {"query": q, "tags": "story", "hitsPerPage": 20})
        for h in json.loads(fetch(u)).get("hits", []):
            if not h.get("title"):
                continue
            pts = h.get("points") or 0
            items.append({
                "title": h["title"][:300],
                "url": h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}",
                "published": h.get("created_at_i"),
                "summary": clean(h.get("story_text") or ""),
                "source": src.get("name", "Hacker News"),
                "category": src["category"],
                "extra": 25 if pts >= 100 else 12 if pts >= 30 else 0})
    return items


def from_github(src):
    since = (datetime.now(timezone.utc)
             - timedelta(days=src.get("days", 2))).strftime("%Y-%m-%d")
    u = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(
        {"q": f"created:>{since} {src.get('query', '(ai OR llm OR agent)')}",
         "sort": "stars", "order": "desc", "per_page": 20})
    items = []
    for repo in json.loads(fetch(u)).get("items", []):
        stars = repo.get("stargazers_count") or 0
        if stars < src.get("min_stars", 50):
            continue
        items.append({
            "title": f"{repo['full_name']} ({stars}★)",
            "url": repo.get("html_url", ""),
            "published": parse_date(repo.get("created_at")),
            "summary": clean(repo.get("description") or ""),
            "source": src.get("name", "GitHub"), "category": src["category"],
            "extra": 25 if stars >= 500 else 12})
    return items


def from_reddit(src):
    items = []
    for sub in src.get("subreddits", []):
        u = f"https://www.reddit.com/r/{sub}/hot.json?limit=25"
        data = json.loads(fetch(u))
        for child in data.get("data", {}).get("children", []):
            p = child.get("data", {})
            if not p.get("title") or p.get("stickied"):
                continue
            items.append({
                "title": p["title"][:300],
                "url": "https://www.reddit.com" + p.get("permalink", ""),
                "published": p.get("created_utc"),
                "summary": clean(p.get("selftext") or ""),
                "source": f"Reddit r/{sub}", "category": src["category"],
                "extra": 25 if (p.get("score") or 0) >= 500
                         else 12 if (p.get("score") or 0) >= 100 else 0})
    return items


def from_telegram(src):
    """公开频道网页版 t.me/s/<channel>，免登录。"""
    items = []
    for ch in src.get("channels", []):
        page = fetch(f"https://t.me/s/{ch}").decode("utf-8", "ignore")
        for block in re.findall(
                r'tgme_widget_message_text[^>]*>(.*?)</div>', page, re.S):
            text = clean(block, 300)
            if len(text) < 10:
                continue
            items.append({
                "title": text[:120], "url": f"https://t.me/s/{ch}",
                "published": None, "summary": text,
                "source": f"Telegram @{ch}", "category": src["category"]})
    return items[-20:]


def from_bluesky(src):
    items = []
    for actor in src.get("actors", []):
        u = ("https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?"
             + urllib.parse.urlencode({"actor": actor, "limit": 20}))
        for entry in json.loads(fetch(u)).get("feed", []):
            post = entry.get("post", {})
            text = clean(post.get("record", {}).get("text", ""), 300)
            if not text:
                continue
            handle = post.get("author", {}).get("handle", actor)
            rkey = post.get("uri", "").rsplit("/", 1)[-1]
            items.append({
                "title": text[:120],
                "url": f"https://bsky.app/profile/{handle}/post/{rkey}",
                "published": parse_date(post.get("record", {}).get("createdAt")),
                "summary": text, "source": f"Bluesky @{handle}",
                "category": src["category"]})
    return items


def from_wikipedia(src):
    u = ("https://en.wikipedia.org/w/api.php?action=query&list=mostviewed"
         "&pvipmetric=pageviews&format=json")
    items = []
    for i, p in enumerate(json.loads(fetch(u)).get("query", {}).get("mostviewed", [])):
        title = p.get("title", "")
        low = title.lower()
        blocked = (".xxx", "porn", "featured pictures", "featured lists",
                   "wikipedia:", "category:", "portal:", "help:", "file:")
        if not title or title.startswith(("Main Page", "Special:")) or any(b in low for b in blocked):
            continue
        items.append({
            "title": f"Wikipedia 热门 #{i + 1}: {title}",
            "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
            "published": NOW, "summary": f"全世界正在看的维基条目第 {i + 1} 名",
            "source": src.get("name", "Wikipedia"), "category": src["category"],
            "extra": max(0, 30 - i * 3)})
    return items[:10]


def from_polymarket(src):
    u = ("https://gamma-api.polymarket.com/markets?limit=10&active=true"
         "&closed=false&order=volume24hr&ascending=false")
    items = []
    for m in json.loads(fetch(u)):
        q = m.get("question", "")
        if not q:
            continue
        try:
            prices = json.loads(m.get("outcomePrices") or "[]")
            pct = f"{float(prices[0]) * 100:.0f}%" if prices else "?"
        except Exception:
            pct = "?"
        items.append({
            "title": f"Polymarket: {q}（Yes {pct}）",
            "url": "https://polymarket.com/event/" + (m.get("slug") or ""),
            "published": NOW,
            "summary": f"预测市场对这件事的当前机率 Yes {pct}，24 小时交易量排序靠前",
            "source": src.get("name", "Polymarket"), "category": src["category"],
            "extra": 20})
    return items


def from_xtrends(src):
    page = fetch("https://trends24.in/").decode("utf-8", "ignore")
    pat = re.compile(r'href="https://twitter\.com/search\?q=([^"]+)" class=trend-link>([^<]+)</a>'
                     r'(?:<span class=tweet-count data-count=(\d+)>)?')
    items, seen = [], set()
    for q, name, count in pat.findall(page):
        name = html.unescape(name).strip()
        if not name or name in seen:
            continue
        seen.add(name)
        vol = f"，{int(count):,} 帖" if count else ""
        items.append({
            "title": f"X 热门 #{len(items) + 1}: {name}",
            "url": "https://x.com/search?q=" + q,
            "published": NOW,
            "summary": f"X 全球趋势榜第 {len(items) + 1} 名{vol}",
            "source": src.get("name", "X 热门"), "category": src["category"],
            "extra": max(0, 30 - len(items) * 3)})
        if len(items) >= 5:
            break
    return items


def from_arxiv(src):
    """arXiv 每日 AI 論文精選：Hugging Face daily papers 榜（arXiv 論文，
    社群投票排序，免 key），取投票前 5。標題摘要走翻譯管線。"""
    data = json.loads(fetch("https://huggingface.co/api/daily_papers"))
    papers = []
    for entry in data:
        p = entry.get("paper") or {}
        if not p.get("title") or not p.get("id"):
            continue
        papers.append((p.get("upvotes") or 0, entry, p))
    papers.sort(key=lambda x: -x[0])
    items = []
    for rank, (votes, entry, p) in enumerate(papers[:5]):
        items.append({
            "title": clean(p["title"], 300),
            "url": f"https://arxiv.org/abs/{p['id']}",
            "published": parse_date(entry.get("publishedAt")),
            "summary": clean(p.get("summary") or "", 400),
            "source": src.get("name", "arXiv 热门论文"),
            "category": src["category"],
            "extra": max(0, 30 - rank * 5)})
    return items


def from_producthunt(src):
    """Product Hunt 今日產品：官方 Atom feed，免 key。feed 無票數，
    按發布時間取最新，不冒充排名。"""
    root = ET.fromstring(fetch("https://www.producthunt.com/feed"))
    items = []
    for el in root.iter():
        if strip_ns(el.tag) != "entry":
            continue
        d = {}
        for child in el:
            name = strip_ns(child.tag)
            if name == "link":
                d["link"] = child.get("href") or (child.text or "").strip()
            elif name in ("title", "published", "updated", "content", "summary"):
                d[name] = (child.text or "").strip()
        if not d.get("title") or not d.get("link"):
            continue
        items.append({
            "title": clean(d["title"], 300), "url": d["link"],
            "published": parse_date(d.get("published") or d.get("updated")),
            "summary": clean(d.get("content") or d.get("summary") or ""),
            "source": src.get("name", "Product Hunt"),
            "category": src["category"], "extra": 15})
    items.sort(key=lambda i: -(i.get("published") or 0))
    return items[:10]


def from_weibo(src):
    """微博热搜：官方入口被访客系统挡，改用免费聚合 uapis（主）
    与 xxapi（备），免 key。每小时 1 次。取前 5。"""
    rows = []
    try:
        data = json.loads(fetch("https://uapis.cn/api/v1/misc/hotboard?type=weibo"))
        rows = [(r.get("title"), r.get("url"), r.get("hot_value"))
                for r in data.get("list", [])]
    except Exception:
        rows = []
    if not rows:
        data = json.loads(fetch("https://v2.xxapi.cn/api/weibohot"))
        rows = [(r.get("title"), r.get("url"), r.get("hot"))
                for r in data.get("data", [])]
    items = []
    for rank, (title, url, hot) in enumerate(rows[:5]):
        if not title:
            continue
        items.append({
            "title": f"微博热搜 #{rank + 1}: {clean(title, 200)}",
            "url": url or "https://s.weibo.com/weibo?q=" + urllib.parse.quote(title),
            "published": NOW,
            "summary": f"微博热搜第 {rank + 1} 名" + (f"，热度 {hot}" if hot else ""),
            "source": src.get("name", "微博热搜"), "category": src["category"],
            "extra": max(0, 50 - rank * 2)})
    return items


def from_bilibili(src):
    """B站热门：官方 popular 接口，免 key，取前 5。"""
    data = json.loads(fetch(
        "https://api.bilibili.com/x/web-interface/popular?ps=5&pn=1",
        headers={"Referer": "https://www.bilibili.com/"}))
    items = []
    for rank, v in enumerate((data.get("data") or {}).get("list", [])[:5]):
        views = (v.get("stat") or {}).get("view") or 0
        items.append({
            "title": f"B站热门 #{rank + 1}: {clean(v.get('title') or '', 200)}",
            "url": v.get("short_link_v2") or f"https://www.bilibili.com/video/{v.get('bvid', '')}",
            "published": NOW,
            "summary": f"B站热门第 {rank + 1} 名，UP主 {(v.get('owner') or {}).get('name', '')}，播放 {views:,}",
            "source": src.get("name", "B站热门"), "category": src["category"],
            "extra": max(0, 50 - rank * 2)})
    return items


def from_zhihu(src):
    """知乎热榜：官方 api.zhihu.com 热榜接口，免 key，取前 5。"""
    data = json.loads(fetch("https://api.zhihu.com/topstory/hot-list?limit=5"))
    items = []
    for rank, entry in enumerate(data.get("data", [])[:5]):
        t = entry.get("target") or {}
        if not t.get("title"):
            continue
        items.append({
            "title": f"知乎热榜 #{rank + 1}: {clean(t['title'], 200)}",
            "url": f"https://www.zhihu.com/question/{t.get('id', '')}",
            "published": NOW,
            "summary": f"知乎热榜第 {rank + 1} 名，{entry.get('detail_text', '')}",
            "source": src.get("name", "知乎热榜"), "category": src["category"],
            "extra": max(0, 50 - rank * 2)})
    return items


def from_reddit_hot(src):
    """Reddit 热门：Monid 免费端点 maxCost 0，key 只从环境变量
    MONID_API_KEY 读（GitHub Actions secret）。无 key 或端点
    不可用时回空，不挡整页。取 r/popular hot 前 5。"""
    key = os.environ.get("MONID_API_KEY", "").strip()
    if not key:
        return []
    body = json.dumps({
        "provider": "sft", "endpoint": "/free/reddit/subreddit-posts",
        "input": {"body": {"subreddit": "popular", "sort": "hot", "limit": 10}},
        "maxCost": 0}).encode()
    try:
        data = json.loads(fetch(
            "https://api.monid.ai/v1/run", timeout=60, data=body,
            headers={"Authorization": "Bearer " + key,
                     "Content-Type": "application/json"}))
    except Exception:
        return []
    out = data.get("output") or {}
    rows = out.get("posts") or out.get("items") or out.get("results") or []
    if isinstance(out, list):
        rows = out
    items = []
    for rank, p in enumerate(rows[:5]):
        if not isinstance(p, dict) or not p.get("title"):
            continue
        url = p.get("url") or p.get("permalink") or ""
        if url.startswith("/"):
            url = "https://www.reddit.com" + url
        likes = p.get("likes") or p.get("score") or 0
        items.append({
            "title": f"Reddit热门 #{rank + 1}: {clean(p['title'], 200)}",
            "url": url, "published": NOW,
            "summary": f"Reddit 热门第 {rank + 1} 名，赞 {likes}",
            "source": src.get("name", "Reddit热门"),
            "category": src["category"],
            "extra": max(0, 50 - rank * 2)})
    return items


FETCHERS = {"rss": from_rss, "hackernews": from_hackernews,
            "github": from_github, "reddit": from_reddit,
            "telegram": from_telegram, "bluesky": from_bluesky,
            "wikipedia": from_wikipedia, "polymarket": from_polymarket,
            "xtrends": from_xtrends, "arxiv": from_arxiv,
            "producthunt": from_producthunt, "weibo": from_weibo,
            "bilibili": from_bilibili, "zhihu": from_zhihu,
            "reddit_hot": from_reddit_hot}

# ---------- 打分精选 ----------

def score_item(keywords, category, title, summary, extra=0):
    text = f"{title} {summary}".lower()
    score = extra
    for pattern, pts in keywords.get(category, []):
        if re.search(pattern, text):
            score += pts
    if re.search(r"injury time|digest|roundup|what happened .* today", text):
        score -= 40
    if category != "free" and re.search(
            r"free (credits?|tier|plan|api)|免费|白嫖|限免", text):
        score += 25
    return score


def collect(cfg):
    items, errors = [], []
    for src in cfg["sources"]:
        if not src.get("enabled", True):
            continue
        fn = FETCHERS.get(src["type"])
        if not fn:
            errors.append(f"{src.get('name', src['type'])}: 未知来源类型")
            continue
        try:
            got = fn(src)
            for it in got:
                if src.get("max_age_hours"):
                    it["max_age_hours"] = src["max_age_hours"]
            items.extend(got)
        except Exception as e:
            errors.append(f"{src.get('name', src['type'])}: {type(e).__name__}")
    max_age = cfg.get("max_age_hours", 36) * 3600
    exclude = re.compile(cfg["exclude_pattern"], re.I) if cfg.get("exclude_pattern") else None
    out = []
    for it in items:
        age_limit = it.pop("max_age_hours", None)
        age_limit = age_limit * 3600 if age_limit else max_age
        if it.get("published") and NOW - it["published"] > age_limit:
            continue
        if exclude and exclude.search(it["title"]):
            continue
        it["score"] = score_item(cfg.get("keywords", {}), it["category"],
                                 it["title"], it.get("summary", ""),
                                 it.pop("extra", 0))
        it["id"] = hashlib.sha1(
            (it["url"] or it["title"]).strip().lower().encode()).hexdigest()[:16]
        out.append(it)
    best = {}
    for it in out:
        if it["id"] not in best or it["score"] > best[it["id"]]["score"]:
            best[it["id"]] = it
    return sorted(best.values(), key=lambda x: -x["score"]), errors


def select(cfg, items):
    picked = {}
    for cat in cfg["categories"]:
        sub = [i for i in items if i["category"] == cat["id"]
               and i["score"] >= cat.get("min_score", 0) and i.get("url")]
        sub.sort(key=lambda i: (-i["score"], -(i.get("published") or 0)))
        # 来源够多时同一来源最多 2 条，避免占满分区；来源少则不设限
        n_src = len({i["source"] for i in sub})
        cap = cat.get("per_source_cap") or (99 if n_src < 2 else 3 if n_src == 2 else 2)
        chosen, per_source = [], {}
        for it in sub:
            if per_source.get(it["source"], 0) >= cap:
                continue
            chosen.append(it)
            per_source[it["source"]] = per_source.get(it["source"], 0) + 1
            if len(chosen) >= cat.get("max_items", 5):
                break
        picked[cat["id"]] = chosen
    return picked


# ---------- 模型摘要（OpenAI 相容介面，key 走环境变量） ----------

def has_zh(text):
    return len(re.findall(r"[\u4e00-\u9fff]", text or "")) >= 4


def llm_enrich(cfg, flat, out_dir):
    """标题翻简体中文 + 一句摘要。快取在 output/translation-cache.json，
    同标题只翻一次；失败回退英文标题，不挡发布。回传统计 dict。"""
    cache_path = os.path.join(out_dir, "translation-cache.json")
    cache = {}
    try:
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)
    except Exception:
        cache = {}
    keys = [hashlib.sha1(it["title"].strip().lower().encode()).hexdigest()[:16]
            for it in flat]
    stats = {"total": len(flat), "cache_hits": 0, "translated": 0,
             "model": "", "zh_titles": 0}
    todo = []
    for it, k in zip(flat, keys):
        hit = cache.get(k)
        if hit and hit.get("t"):
            it["title_zh"], it["zh"] = hit["t"], hit.get("s", "")
            stats["cache_hits"] += 1
        else:
            todo.append((it, k))
    key = os.environ.get("LLM_API_KEY", "")
    if todo and key:
        base = (os.environ.get("LLM_BASE_URL") or "").strip()
        if not base.startswith("https://") or not base.isascii():
            base = cfg.get("llm", {}).get("base_url", "https://api.groq.com/openai/v1")
        model = (os.environ.get("LLM_MODEL") or "").strip()
        if not model or model == "gemini-2.5-flash":
            model = cfg.get("llm", {}).get("model", "gemini-2.0-flash")
        lines = [f"{n}. [{it['category']}] {it['title']}"
                 + (f" — {it['summary'][:200]}" if it.get("summary") else "")
                 for n, (it, k) in enumerate(todo)]
        prompt = ("以下是新闻标题与简介。为每一条做两件事："
                  "t = 标题的简体中文翻译，必须是中文句子，禁止照抄英文原标题；"
                  "只有专有名词、队名、人名、品牌保留英文，数字与价格照原文；"
                  "原标题已是中文则 t 照抄原标题；"
                  "s = 一句简体中文摘要（30 字内），只能根据给的文字，"
                  "不得加入未提供的事实、数字或评价；"
                  "免费好康若文字提到要绑卡或付费试用，摘要须明说。"
                  "只回传 JSON 物件，键是编号字串，值是 {\"t\": 标题, \"s\": 摘要}，"
                  "不要其他文字。\n\n" + "\n".join(lines))
        try:
            if "generativelanguage.googleapis.com" in base:
                candidates = ["gemini-2.5-flash-lite", "gemini-flash-lite-latest",
                              "gemini-2.5-flash", "gemini-flash-latest",
                              "gemini-3-flash-preview", "gemma-4-31b-it"]
                last_err, text = None, None
                for m in dict.fromkeys(candidates):
                    url = ("https://generativelanguage.googleapis.com/v1beta/models/"
                           + m + ":generateContent")
                    body = json.dumps({
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0.2,
                                             "maxOutputTokens": 8192,
                                             "responseMimeType": "application/json"},
                    }).encode()
                    try:
                        raw = fetch(url, data=body, headers={
                            "x-goog-api-key": key,
                            "Content-Type": "application/json"}, timeout=180)
                        text = json.loads(raw)["candidates"][0]["content"]["parts"][0]["text"].strip()
                        if text:
                            stats["model"] = m
                            break
                        last_err = Exception(f"{m}: 空回應")
                    except Exception as e:
                        last_err = Exception(f"{m}: {e}")
                if not text:
                    raise Exception(str(last_err))
            else:
                body = json.dumps({
                    "model": model, "temperature": 0.2, "max_tokens": 8192,
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": prompt}]}).encode()
                raw = fetch(base.strip().rstrip("`，,、 ").rstrip("/") + "/chat/completions",
                            data=body, headers={
                                "Authorization": f"Bearer {key}",
                                "Content-Type": "application/json"}, timeout=180)
                text = json.loads(raw)["choices"][0]["message"]["content"].strip()
                stats["model"] = model
            text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
            data = json.loads(text[text.find("{"):text.rfind("}") + 1])
            for n, (it, k) in enumerate(todo):
                v = data.get(str(n)) or {}
                if isinstance(v, str):
                    v = {"t": "", "s": v}
                t = str(v.get("t", "")).strip()
                s = str(v.get("s", "")).strip()
                if t and (has_zh(t) or has_zh(it["title"])):
                    it["title_zh"], it["zh"] = t, s
                    cache[k] = {"t": t, "s": s, "ts": int(NOW)}
                    stats["translated"] += 1
                elif s:
                    it["zh"] = s  # 译文不合格不进快取，下轮重翻；摘要先用
            try:
                os.remove(os.path.join(out_dir, "model-status.txt"))
            except OSError:
                pass
        except Exception as e:
            msg = (f"模型翻译/摘要失败，退回英文标题: {type(e).__name__}: {e} "
                   f"(base={base} model={model} key_len={len(key)})")
            print(msg, file=sys.stderr)
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "model-status.txt"), "w",
                      encoding="utf-8") as f:
                f.write(msg + "\n")
    # 快取修剪：14 天外或超过 2000 条删旧
    cutoff = NOW - 14 * 86400
    cache = {k: v for k, v in cache.items() if v.get("ts", 0) >= cutoff}
    if len(cache) > 2000:
        cache = dict(sorted(cache.items(), key=lambda kv: -kv[1].get("ts", 0))[:2000])
    os.makedirs(out_dir, exist_ok=True)
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)
    stats["zh_titles"] = sum(1 for it in flat
                             if has_zh(it.get("title_zh") or it["title"]))
    return stats


# ---------- 产出 ----------

def fmt_time(ts, tz):
    return datetime.fromtimestamp(ts, tz).strftime("%m/%d %H:%M") if ts else ""


def render_html(cfg, picked, now, tz, model_used):
    date_str = now.strftime("%Y 年 %m 月 %d 日")
    title = cfg.get("title", "每日早报")
    # 免费好康永远置底，不受 config 分类顺序影响
    cats = sorted(cfg["categories"], key=lambda c: c["id"] == "free")
    total = sum(len(picked.get(c["id"], [])) for c in cats)
    sections, index = [], []
    for no, cat in enumerate(cats, 1):
        items = picked.get(cat["id"], [])
        index.append(
            f'<a href="#s{no}">{html.escape(cat["name"])}'
            f'<span>{len(items)}</span></a>')
        rows = []
        for it in items:
            summ = f'<p class="sum">{html.escape(it["zh"])}</p>' if it.get("zh") else ""
            disp = it.get("title_zh") or it["title"]
            orig = (f'<p class="orig">原文：{html.escape(it["title"])}</p>'
                    if disp != it["title"] else "")
            url = html.escape(it["url"], quote=True)
            meta = html.escape(it["source"]) + (
                " · " + fmt_time(it.get("published"), tz)
                if it.get("published") else "")
            rows.append(
                f'<article class="entry"><div class="meta">{meta}</div>'
                f'<div class="body"><h3><a href="{url}" target="_blank" '
                f'rel="noopener">{html.escape(disp)}</a></h3>{orig}{summ}</div>'
                f'<a class="go" href="{url}" target="_blank" rel="noopener" '
                f'aria-label="看原文">↗</a></article>')
        if not rows:
            rows.append('<p class="empty">今天这个主题没有够好的素材，先空着，不灌水。</p>')
        sections.append(
            f'<section id="s{no}"><div class="sec-head">'
            f'<span class="sec-no">{no:02d}</span>'
            f'<h2>{html.escape(cat["name"])}</h2>'
            f'<span class="note">{html.escape(cat.get("note", ""))}</span></div>'
            f'{"".join(rows)}</section>')
    links = "".join(
        f'<a href="{html.escape(l["url"], quote=True)}" target="_blank" '
        f'rel="noopener">{html.escape(l["name"])}</a>'
        for l in cfg.get("footer_links", []))
    links_html = f'<div class="links">{links}</div>' if links else ""
    ai_note = "，中文标题与摘要由 AI 翻译生成" if model_used else ""
    return f"""<!DOCTYPE html>
<html lang="zh-Hans"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} · {date_str}</title>
<style>
/* daily-radar briefing — matches swosfkn redesign */
:root{{
  color-scheme:light dark;
  --bg:#f4f1ea;--surface:#fffdf8;--surface-2:#f7f3ea;
  --ink:#171a16;--ink-2:#3c423a;--muted:#6d7268;
  --line:#e2dccf;--line-strong:#cfc6b4;
  --accent:#0e6b4f;--accent-ink:#0a523c;--accent-soft:#e3f1ea;
  --hero:#10231c;--hero-ink:#f4f1e8;--hero-muted:#b9c7bd;--hero-accent:#9be3bf;
  --shadow:0 1px 0 rgba(23,26,22,.03),0 10px 30px -18px rgba(23,26,22,.28);
  --shadow-hover:0 1px 0 rgba(23,26,22,.04),0 18px 40px -20px rgba(14,107,79,.45);
  --sans:"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans SC","Noto Sans CJK SC","Noto Sans TC",system-ui,-apple-system,"Segoe UI",sans-serif;
  --serif:"Songti SC","STSong","Noto Serif SC","Noto Serif CJK SC","Source Han Serif SC",Georgia,serif;
}}
@media (prefers-color-scheme:dark){{
  :root{{
    --bg:#0e1110;--surface:#171c19;--surface-2:#1d2320;
    --ink:#f1efe8;--ink-2:#cfd3cb;--muted:#9aa198;
    --line:#2a312d;--line-strong:#3a433e;
    --accent:#6fd6a8;--accent-ink:#9be3bf;--accent-soft:#173328;
    --hero:#0b1a14;
    --shadow:0 1px 0 rgba(0,0,0,.3),0 12px 32px -18px rgba(0,0,0,.8);
    --shadow-hover:0 1px 0 rgba(0,0,0,.3),0 18px 40px -18px rgba(0,0,0,.9);
  }}
}}
*{{box-sizing:border-box}}
html{{scroll-behavior:smooth;-webkit-text-size-adjust:100%}}
body{{
  margin:0;color:var(--ink);font-family:var(--sans);font-size:16px;line-height:1.7;
  background:radial-gradient(1200px 500px at 85% -10%,color-mix(in srgb,var(--accent) 10%,transparent),transparent 60%),var(--bg);
  -webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility;
}}
:focus-visible{{outline:2px solid var(--accent);outline-offset:3px;border-radius:6px}}

.top{{
  position:sticky;top:0;z-index:20;
  display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;
  padding:12px 20px;
  background:color-mix(in srgb,var(--bg) 82%,transparent);
  -webkit-backdrop-filter:saturate(1.4) blur(14px);backdrop-filter:saturate(1.4) blur(14px);
  border-bottom:1px solid var(--line);
  font-size:13px;letter-spacing:.04em;color:var(--muted);
}}
.top>span:first-child{{font-weight:600;color:var(--ink);letter-spacing:.02em}}
.top>span:first-child::before{{
  content:"";display:inline-block;width:8px;height:8px;border-radius:50%;
  background:var(--accent);margin-right:8px;vertical-align:1px;
  box-shadow:0 0 0 4px color-mix(in srgb,var(--accent) 18%,transparent);
}}

.wrap{{max-width:1160px;margin:0 auto;padding:20px 16px 64px;display:grid;grid-template-columns:1fr;gap:18px}}
.rail,main{{min-width:0}}
@media (min-width:920px){{
  .wrap{{grid-template-columns:290px minmax(0,1fr);gap:32px;padding:36px 24px 80px}}
  .rail{{position:sticky;top:76px;align-self:start;max-height:calc(100vh - 96px);overflow:auto}}
}}

.rail{{
  position:relative;overflow:hidden;
  background:
    radial-gradient(420px 220px at 110% -20%,rgba(155,227,191,.28),transparent 65%),
    radial-gradient(300px 200px at -20% 120%,rgba(240,178,122,.16),transparent 70%),
    var(--hero);
  color:var(--hero-ink);border-radius:24px;padding:24px 22px 22px;box-shadow:var(--shadow);
}}
.rail::after{{
  content:"";position:absolute;right:-40px;bottom:-60px;width:180px;height:180px;border-radius:50%;
  border:1px solid rgba(244,241,232,.12);pointer-events:none;
}}
.kicker{{display:inline-flex;align-items:center;gap:8px;font-size:12px;font-weight:700;letter-spacing:.16em;color:var(--hero-accent)}}
.kicker::before{{content:"";width:18px;height:1px;background:currentColor;opacity:.8}}
h1{{font-family:var(--serif);font-weight:700;font-size:44px;line-height:1.15;letter-spacing:.01em;margin:14px 0 12px;overflow-wrap:anywhere}}
.lede{{margin:0;color:var(--hero-muted);font-size:14.5px;line-height:1.75}}
.facts{{
  border-top:1px solid rgba(244,241,232,.16);border-bottom:1px solid rgba(244,241,232,.16);
  padding:10px 0;margin:18px 0 16px;font-size:13.5px;line-height:2;color:var(--hero-muted);
}}
.facts b{{font-family:var(--serif);font-size:26px;font-weight:700;color:var(--hero-ink);display:inline-block;min-width:1.8em;font-variant-numeric:tabular-nums}}
.index{{display:flex;flex-wrap:wrap;gap:8px;position:relative;z-index:1}}
.index a{{
  min-height:38px;display:inline-flex;align-items:center;gap:8px;padding:6px 8px 6px 13px;
  border:1px solid rgba(244,241,232,.22);border-radius:999px;background:rgba(244,241,232,.04);
  color:var(--hero-ink);text-decoration:none;font-size:13.5px;
  transition:background .18s ease,border-color .18s ease,transform .18s ease;
}}
.index a span{{
  display:inline-flex;align-items:center;justify-content:center;min-width:22px;height:22px;padding:0 6px;
  border-radius:999px;background:rgba(155,227,191,.16);color:var(--hero-accent);font-size:12px;font-weight:700;font-variant-numeric:tabular-nums;
}}
.index a:hover,.index a:focus-visible{{border-color:var(--hero-accent);background:rgba(155,227,191,.12);transform:translateY(-1px)}}

section{{margin:0 0 34px;scroll-margin-top:70px}}
.sec-head{{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:0 2px 14px}}
.sec-no{{
  font-family:var(--serif);font-weight:700;font-size:14px;color:var(--accent-ink);
  background:var(--accent-soft);border-radius:10px;padding:3px 9px;font-variant-numeric:tabular-nums;
}}
h2{{font-family:var(--serif);font-size:28px;line-height:1.25;margin:0;font-weight:700;letter-spacing:.01em}}
.note{{color:var(--muted);font-size:13px}}

.entry{{
  position:relative;
  display:grid;grid-template-columns:minmax(0,1fr) 44px;gap:6px 14px;align-items:start;
  background:var(--surface);border:1px solid var(--line);border-radius:18px;
  padding:16px 16px 15px 18px;margin:0 0 10px;box-shadow:var(--shadow);
  transition:transform .2s ease,box-shadow .2s ease,border-color .2s ease;
}}
.entry:hover{{transform:translateY(-2px);box-shadow:var(--shadow-hover);border-color:var(--line-strong)}}
.meta{{grid-column:1/-1;font-size:12.5px;line-height:1.6;color:var(--muted);overflow-wrap:anywhere}}
.meta::before{{content:"";display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--accent);margin-right:7px;vertical-align:1px;opacity:.8}}
.body{{min-width:0}}
h3{{font-size:17.5px;line-height:1.5;margin:0;font-weight:650;overflow-wrap:anywhere}}
h3 a{{color:var(--ink);text-decoration:none;transition:color .15s ease}}
h3 a:hover{{color:var(--accent-ink)}}
.sum{{font-size:15px;line-height:1.75;color:var(--ink-2);margin:7px 0 0}}
.orig{{color:var(--muted);font-size:13px;line-height:1.6;margin:5px 0 0;overflow-wrap:anywhere}}
.go{{
  grid-column:2;grid-row:2;align-self:start;
  width:44px;height:44px;display:flex;align-items:center;justify-content:center;
  color:var(--accent-ink);text-decoration:none;background:var(--accent-soft);border-radius:50%;font-size:17px;
  transition:background .18s ease,color .18s ease,transform .18s ease;
}}
.go:hover,.go:focus-visible{{background:var(--accent);color:#fff;transform:translate(1px,-1px)}}
@media (prefers-color-scheme:dark){{.go:hover,.go:focus-visible{{color:#0b1a14}}}}
@media (min-width:700px){{
  .entry{{grid-template-columns:150px minmax(0,1fr) 44px;gap:8px 22px;padding:18px 18px 17px 20px}}
  .meta{{grid-column:1;grid-row:1;padding-top:3px}}
  .meta::before{{display:none}}
  .body{{grid-column:2;grid-row:1}}
  .go{{grid-column:3;grid-row:1}}
}}
.empty{{
  color:var(--muted);font-size:15px;line-height:1.7;margin:0;padding:18px 20px;
  border:1px dashed var(--line-strong);border-radius:18px;background:var(--surface-2);
}}

footer{{margin-top:10px;padding-top:18px;border-top:1px solid var(--line);color:var(--muted);font-size:13.5px;line-height:1.8}}
footer p{{margin:0}}
footer a{{color:var(--accent-ink);font-weight:700;text-decoration:none;border-bottom:1px solid color-mix(in srgb,var(--accent) 50%,transparent)}}
footer a:hover{{border-bottom-color:var(--accent)}}
.links{{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:12px}}
.links a{{display:inline-flex;align-items:center;min-height:38px;padding:6px 14px;border-radius:999px;border:1px solid var(--line);background:var(--surface);border-bottom-width:1px}}
.links a:hover{{border-color:var(--accent)}}

@media (max-width:480px){{
  h1{{font-size:38px}}
  h2{{font-size:24px}}
  .top{{padding:10px 14px}}
  .rail{{padding:22px 18px 18px}}
}}
@media (prefers-reduced-motion:reduce){{
  *{{transition:none!important;scroll-behavior:auto}}
  html{{scroll-behavior:auto}}
}}
</style></head><body>
<div class="top"><span>{html.escape(title)} · Daily Briefing</span><span>{date_str}</span></div>
<div class="wrap"><aside class="rail">
<div class="kicker">{html.escape(title)} · 自动精选</div>
<h1>{html.escape(title)}</h1>
<p class="lede">{date_str} · 更新于 {now.strftime("%H:%M")}（{html.escape(cfg.get("timezone_label", "UTC+8"))}）。来源为配置的公开 RSS 与 API，自动抓取、去重、评分后精选{ai_note}，点标题看原文。</p>
<div class="facts"><b>{total}</b> 今日精选<br><b>{len(cats)}</b> 个栏目</div>
<nav class="index" aria-label="栏目索引">{"".join(index)}</nav>
</aside>
<main>
{"".join(sections)}
<footer>{links_html}
<p>来源为配置的公开 RSS 与 API，自动抓取、去重、评分后精选{ai_note}。点标题看原文。内容只整理新闻，不构成推荐或交易建议。</p>
</footer></main></div></body></html>
"""


def render_markdown(cfg, picked, now, tz):
    lines = [f"# {cfg.get('title', '每日早报')} · {now.strftime('%Y-%m-%d')}", ""]
    for cat in cfg["categories"]:
        lines.append(f"## {cat['name']}")
        if not picked[cat["id"]]:
            lines.append("今天这个主题没有够好的素材，先空着，不灌水。")
        for it in picked[cat["id"]]:
            disp = it.get("title_zh") or it["title"]
            lines.append(f"- [{disp}]({it['url']})"
                         + (f"（原文：{it['title']}）" if disp != it["title"] else "")
                         + (f" — {it['zh']}" if it.get("zh") else "")
                         + f"（{it['source']}）")
        lines.append("")
    return "\n".join(lines)


def push(cfg, markdown, now):
    """通用 webhook + Telegram。开关在 config 的 push 段，密钥走环境变量。"""
    p = cfg.get("push", {})
    results = []
    if p.get("webhook_url"):
        try:
            fetch(p["webhook_url"], data=json.dumps(
                {"text": markdown, "date": now.strftime("%Y-%m-%d")}).encode(),
                headers={"Content-Type": "application/json"})
            results.append("webhook ok")
        except Exception as e:
            results.append(f"webhook {type(e).__name__}")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = p.get("telegram_chat_id") or os.environ.get("TELEGRAM_CHAT_ID", "")
    if p.get("telegram") and token and chat_id:
        try:
            fetch(f"https://api.telegram.org/bot{token}/sendMessage",
                  data=urllib.parse.urlencode(
                      {"chat_id": chat_id, "text": markdown[:4000],
                       "disable_web_page_preview": "true"}).encode())
            results.append("telegram ok")
        except Exception as e:
            results.append(f"telegram {type(e).__name__}")
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--no-model", action="store_true")
    args = ap.parse_args()
    with open(args.config, encoding="utf-8") as f:
        cfg = json.load(f)
    tz = timezone(timedelta(hours=cfg.get("timezone_offset", 8)))

    items, errors = collect(cfg)
    picked = select(cfg, items)
    flat = [it for cat in cfg["categories"] for it in picked[cat["id"]]]
    out_dir = cfg.get("output_dir", "output")
    stats = ({"total": len(flat), "cache_hits": 0, "translated": 0,
              "model": "", "zh_titles": 0} if args.no_model
             else llm_enrich(cfg, flat, out_dir))

    now = datetime.now(tz)
    os.makedirs(out_dir, exist_ok=True)
    html_path = os.path.join(out_dir, "index.html")
    md_path = os.path.join(out_dir, f"{now.strftime('%Y-%m-%d')}.md")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(render_html(cfg, picked, now, tz, bool(stats["translated"] or stats["cache_hits"])))
    markdown = render_markdown(cfg, picked, now, tz)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(markdown)
    pushed = push(cfg, markdown, now)
    print(json.dumps({
        "html": html_path, "markdown": md_path, "push": pushed,
        "stats": {"fetched": len(items), "errors": errors,
                  "by_category": {c["id"]: sum(1 for i in items
                                                if i["category"] == c["id"])
                                  for c in cfg["categories"]},
                  "picked": {c["id"]: len(picked[c["id"]])
                             for c in cfg["categories"]},
                  "translation": stats, "picked_total": len(flat)}},
        ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
