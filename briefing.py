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


FETCHERS = {"rss": from_rss, "hackernews": from_hackernews,
            "github": from_github, "reddit": from_reddit,
            "telegram": from_telegram, "bluesky": from_bluesky,
            "wikipedia": from_wikipedia, "polymarket": from_polymarket}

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
            items.extend(fn(src))
        except Exception as e:
            errors.append(f"{src.get('name', src['type'])}: {type(e).__name__}")
    max_age = cfg.get("max_age_hours", 36) * 3600
    exclude = re.compile(cfg["exclude_pattern"], re.I) if cfg.get("exclude_pattern") else None
    out = []
    for it in items:
        if it.get("published") and NOW - it["published"] > max_age:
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
        cap = 99 if n_src < 2 else 3 if n_src == 2 else 2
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

def llm_summaries(cfg, flat):
    key = os.environ.get("LLM_API_KEY", "")
    if not key:
        return {}
    base = (os.environ.get("LLM_BASE_URL") or "").strip()
    if not base.startswith("https://") or not base.isascii():
        base = cfg.get("llm", {}).get("base_url", "https://api.groq.com/openai/v1")
    model = (os.environ.get("LLM_MODEL") or "").strip()
    if not model or model == "gemini-2.5-flash":
        model = cfg.get("llm", {}).get("model", "gemini-2.0-flash")
    lines = [f"{n}. [{it['category']}] {it['title']}"
             + (f" — {it['summary']}" if it.get("summary") else "")
             for n, it in enumerate(flat)]
    prompt = ("以下是今天的新闻标题与简介。为每一条写一句中文摘要（30 字内），"
              "只能根据给的文字，不得加入未提供的事实、数字或评价；"
              "免费好康若文字提到要绑卡或付费试用，摘要须明说。"
              "只回传 JSON 物件，键是编号字串，值是摘要，不要其他文字。\n\n"
              + "\n".join(lines))
    try:
        if "generativelanguage.googleapis.com" in base:
            # Gemini 原生介面（新版 key 走 OpenAI 相容路徑會 404）
            candidates = ["gemini-2.5-flash-lite", "gemini-3-flash-preview",
                          "gemini-flash-lite-latest", "gemini-2.5-flash",
                          "gemini-flash-latest", "gemma-4-31b-it"]
            last_err = None
            text = None
            for m in dict.fromkeys(candidates):
                url = ("https://generativelanguage.googleapis.com/v1beta/models/"
                       + m + ":generateContent")
                body = json.dumps({
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.2, "maxOutputTokens": 8192},
                }).encode()
                try:
                    raw = fetch(url, data=body, headers={
                        "x-goog-api-key": key,
                        "Content-Type": "application/json"}, timeout=180)
                    text = json.loads(raw)["candidates"][0]["content"]["parts"][0]["text"].strip()
                    break
                except Exception as e:
                    last_err = Exception(f"{m}: {e}")
            if text is None:
                try:
                    raw = fetch("https://generativelanguage.googleapis.com/v1beta/models",
                                headers={"x-goog-api-key": key}, timeout=60)
                    names = [m.get("name", "") for m in json.loads(raw).get("models", [])]
                    raise Exception(f"{last_err} | 可用模型: {names[:15]}")
                except Exception as e2:
                    raise Exception(f"{last_err} | 列模型也失敗: {e2}")
        else:
            body = json.dumps({
                "model": model, "temperature": 0.2, "max_tokens": 4096,
                "messages": [{"role": "user", "content": prompt}]}).encode()
            raw = fetch(base.strip().rstrip("`，,、 ").rstrip("/") + "/chat/completions",
                        data=body, headers={
                            "Authorization": f"Bearer {key}",
                            "Content-Type": "application/json"}, timeout=180)
            text = json.loads(raw)["choices"][0]["message"]["content"].strip()
        data = json.loads(text[text.find("{"):text.rfind("}") + 1])
        try:
            os.remove("output/model-status.txt")
        except OSError:
            pass
        return {int(k): str(v).strip() for k, v in data.items() if str(v).strip()}
    except Exception as e:
        msg = f"模型摘要失败，退回标题模式: {type(e).__name__}: {e} (base={base} model={model} key_len={len(key)})"
        print(msg, file=sys.stderr)
        os.makedirs("output", exist_ok=True)
        with open("output/model-status.txt", "w", encoding="utf-8") as f:
            f.write(msg + "\n")
        return {}


# ---------- 产出 ----------

def fmt_time(ts, tz):
    return datetime.fromtimestamp(ts, tz).strftime("%m/%d %H:%M") if ts else ""


def render_html(cfg, picked, now, tz, model_used):
    date_str = now.strftime("%Y 年 %m 月 %d 日")
    total = sum(len(v) for v in picked.values())
    sections = []
    for cat in cfg["categories"]:
        rows = []
        for it in picked[cat["id"]]:
            summ = f'<p class="sum">{html.escape(it["zh"])}</p>' if it.get("zh") else ""
            rows.append(
                f'<article class="item"><h3><a href="{html.escape(it["url"], quote=True)}" '
                f'target="_blank" rel="noopener">{html.escape(it["title"])}</a></h3>{summ}'
                f'<p class="meta">{html.escape(it["source"])}'
                f'{" · " + fmt_time(it.get("published"), tz) if it.get("published") else ""}</p></article>')
        if not rows:
            rows.append('<p class="empty">今天这个主题没有够好的素材，先空着，不灌水。</p>')
        sections.append(
            f'<section><div class="sec-head"><h2>{html.escape(cat["name"])}</h2>'
            f'<span class="note">{html.escape(cat.get("note", ""))}</span></div>'
            f'{"".join(rows)}</section>')
    links = "".join(
        f'<a href="{html.escape(l["url"], quote=True)}" target="_blank" '
        f'rel="noopener">{html.escape(l["name"])}</a>'
        for l in cfg.get("footer_links", []))
    return f"""<!DOCTYPE html>
<html lang="zh-Hans"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(cfg.get("title", "每日早报"))} · {date_str}</title>
<style>
:root{{--bg:#f8f7f4;--ink:#1f2937;--muted:#6b7280;--line:#e5e2da;--accent:#c8372d}}
*{{box-sizing:border-box;margin:0}}
body{{background:var(--bg);color:var(--ink);font-family:-apple-system,"Segoe UI",Roboto,"Noto Sans SC","PingFang SC","Noto Sans TC",sans-serif;line-height:1.6}}
main{{max-width:680px;margin:0 auto;padding:32px 16px 48px}}
header{{margin-bottom:32px}}
h1{{font-size:28px;line-height:1.25}}
.sub{{color:var(--muted);font-size:15px;margin-top:8px}}
section{{margin-top:32px}}
.sec-head{{display:flex;align-items:baseline;gap:12px;border-bottom:2px solid var(--ink);padding-bottom:8px;margin-bottom:8px}}
h2{{font-size:20px}} .note{{color:var(--muted);font-size:13px}}
.item{{padding:16px 0;border-bottom:1px solid var(--line)}}
.item:last-child{{border-bottom:none}}
h3{{font-size:17px;line-height:1.45;font-weight:600}}
h3 a{{color:var(--ink);text-decoration:none}} h3 a:hover{{color:var(--accent)}}
.sum{{font-size:15px;margin-top:8px}}
.meta{{color:var(--muted);font-size:13px;margin-top:8px}}
.empty{{color:var(--muted);font-size:15px;padding:16px 0}}
footer{{margin-top:48px;border-top:1px solid var(--line);padding-top:24px;font-size:14px;color:var(--muted)}}
footer a{{color:var(--accent);text-decoration:none;font-weight:600}}
.links{{display:flex;gap:24px;flex-wrap:wrap;margin-bottom:16px;font-size:15px}}
</style></head><body><main>
<header><h1>{html.escape(cfg.get("title", "每日早报"))}</h1>
<p class="sub">{date_str} · 更新于 {now.strftime("%H:%M")}（{html.escape(cfg.get("timezone_label", "UTC+8"))}）· 今日精选 {total} 条</p></header>
{"".join(sections)}
<footer>{f'<div class="links">{links}</div>' if links else ""}
<p>来源为配置的公开 RSS 与 API，自动抓取、去重、评分后精选{"，中文摘要由 AI 生成" if model_used else ""}。点标题看原文。内容只整理新闻，不构成推荐或交易建议。</p>
</footer></main></body></html>
"""


def render_markdown(cfg, picked, now, tz):
    lines = [f"# {cfg.get('title', '每日早报')} · {now.strftime('%Y-%m-%d')}", ""]
    for cat in cfg["categories"]:
        lines.append(f"## {cat['name']}")
        if not picked[cat["id"]]:
            lines.append("今天这个主题没有够好的素材，先空着，不灌水。")
        for it in picked[cat["id"]]:
            lines.append(f"- [{it['title']}]({it['url']})"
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
    summaries = {} if args.no_model else llm_summaries(cfg, flat)
    for n, it in enumerate(flat):
        it["zh"] = summaries.get(n, "")

    now = datetime.now(tz)
    out_dir = cfg.get("output_dir", "output")
    os.makedirs(out_dir, exist_ok=True)
    html_path = os.path.join(out_dir, "index.html")
    md_path = os.path.join(out_dir, f"{now.strftime('%Y-%m-%d')}.md")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(render_html(cfg, picked, now, tz, bool(summaries)))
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
                  "summaries": len(summaries), "picked_total": len(flat)}},
        ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
