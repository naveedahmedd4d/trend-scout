#!/usr/bin/env python3
"""trend-scout: daily trends for YouTube and two blogs.

Sources
  search side  Google Trends daily RSS (US, IN, PK, GB) + Wikipedia top pages / spikes
  video side   YouTube "mostPopular" charts (US, IN, PK, GB x Entertainment, Music,
               Film, Sports). Needs the YOUTUBE_API_KEY environment variable;
               without it the YouTube section is skipped.

Report sections
  1. COMMON       trending on YouTube AND in search  -> video + article
  2. YOUTUBE ONLY trending videos that name a real person/topic -> video only
  3a. HOT TOPICS  entertainment/pop-culture search trends -> hottopicsmagazine.com
  3b. RELIGIONS   people with a religion on Wikipedia -> whatreligionisinfo.com + Shorts

Writes reports/YYYY-MM-DD.md, reports/YYYY-MM-DD.json and latest.md (and .json).
Standard library only. Usage: python3 scout.py [--top 150]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "reports"
UA = {"User-Agent": "trend-scout/1.0 (daily research script)"}
GEOS = {"US": "us", "GB": "us", "IN": "asia", "PK": "asia"}
YT_CATEGORIES = {"24": "Entertainment", "10": "Music", "1": "Film", "17": "Sports"}
SPIKE_RATIO = 3.0
HT = "{https://trends.google.com/trending/rss}"

PERSON = re.compile(
    r"\b(born \d{4}|\d{4}\s*[–-]\s*\d{4}|actor|actress|singer|rapper|musician|politician|"
    r"footballer|cricketer|player|businessman|businesswoman|entrepreneur|presenter|"
    r"television host|comedian|model|director|filmmaker|athlete|boxer|wrestler|journalist|"
    r"influencer|youtuber|official|lawyer|author|writer|coach|golfer|racing driver|"
    r"president|prime minister|minister|senator|governor|mayor|royal|prince|princess|king|queen)\b",
    re.I,
)
NOT_PERSON = re.compile(r"\b(film|series|album|song|episode|season|game|novel|band|company|team|club)\b", re.I)
ENTERTAINMENT = re.compile(
    r"\b(film|movie|television|tv series|web series|drama|sitcom|reality|album|song|single|"
    r"band|music|concert|tour|award|festival|video game|anime|manga|streaming|show|"
    r"actor|actress|singer|rapper|musician|comedian|model|influencer|youtuber|presenter|"
    r"television host|director|filmmaker|celebrity|socialite)\b",
    re.I,
)
POLITICS_SPORT = re.compile(r"\b(politician|president|minister|senator|governor|mayor|footballer|cricketer|player|athlete|boxer|wrestler|golfer|racing driver|coach)\b", re.I)
RELIGION_CAT = re.compile(
    r"(Catholic|Jewish|Jews|Muslim|Islam|Hindu|Sikh|Buddhis|Baptist|Methodist|Presbyterian|Lutheran|"
    r"Episcopal|Anglican|Evangelical|Pentecostal|Latter Day Saints|Mormon|Christian|atheist|agnostic|"
    r"Orthodox|Converts to|Scientolog|Jain|Zoroastrian|Parsi|Ahmadi|Shia|Sunni)",
    re.I,
)
NOT_FAITH = re.compile(r"(relations|critics? of|criticism|antisemit|islamophob|persecution|conspiracy|descent|alumni|schools?\b|universit|organizations)", re.I)
RED_FLAG = re.compile(
    r"\b(died|death of|killed|killing|murder\w*|convicted|arrested|indicted|charged with|"
    r"sentenced|impeach\w*|scandal|accused|shooting|suicide|overdose|assassinat\w*)\b",
    re.I,
)
SCRIPT_WIKI = [(r"[\u0900-\u097F]", "hi"), (r"[\u0B80-\u0BFF]", "ta"), (r"[\u0980-\u09FF]", "bn"),
               (r"[\u0D00-\u0D7F]", "ml"), (r"[\u0C00-\u0C7F]", "te"), (r"[\u0600-\u06FF]", "ur")]
ASIA_HINT = re.compile(r"\b(Indian|Pakistani|Bangladeshi|Bollywood|Tamil|Telugu|Punjabi|Sri Lankan)\b", re.I)


# ---------------------------------------------------------------- http
def get(url: str, as_json: bool = True, tries: int = 6):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=25) as r:
                data = r.read()
            return json.loads(data) if as_json else data
        except urllib.error.HTTPError as e:
            if e.code in (429, 503) and i < tries - 1:
                wait = int(e.headers.get("Retry-After") or 0) or 15 * (i + 1)
                time.sleep(min(wait, 120))
                continue
            if e.code in (400, 403, 404):
                return None
            raise
    return None


def squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _tokens(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", s.lower()) if len(w) > 2}


# ---------------------------------------------------------------- sources
def google_trends() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for geo in GEOS:
        try:
            raw = get(f"https://trends.google.com/trending/rss?geo={geo}", as_json=False)
        except Exception as e:  # blocked from some cloud IPs
            print(f"GOOGLE_TRENDS_BLOCKED {geo}: {e}")
            raw = None
        if not raw:
            continue
        for item in ET.fromstring(raw).iter("item"):
            term = (item.findtext("title") or "").strip()
            if not term:
                continue
            rec = out.setdefault(term.lower(), {"term": term, "geos": [], "traffic": "", "news": ""})
            rec["geos"].append(geo)
            rec["traffic"] = rec["traffic"] or (item.findtext(f"{HT}approx_traffic") or "")
            news = item.find(f"{HT}news_item")
            if news is not None and not rec["news"]:
                rec["news"] = (news.findtext(f"{HT}news_item_title") or "").strip()
    return out


def wiki_top(day: dt.date, top: int) -> dict[str, int]:
    url = f"https://wikimedia.org/api/rest_v1/metrics/pageviews/top/en.wikipedia/all-access/{day:%Y/%m/%d}"
    data = get(url)
    if not data:
        return {}
    arts = data["items"][0]["articles"][: top + 20]
    return {a["article"].replace("_", " "): a["views"] for a in arts
            if ":" not in a["article"] and a["article"] != "Main_Page"}


def youtube_charts() -> list[dict]:
    key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if not key:
        print("YOUTUBE_SKIPPED: no YOUTUBE_API_KEY in the environment")
        return []
    videos: dict[str, dict] = {}
    for geo in GEOS:
        for cat, cat_name in YT_CATEGORIES.items():
            url = ("https://www.googleapis.com/youtube/v3/videos?part=snippet,statistics"
                   f"&chart=mostPopular&regionCode={geo}&videoCategoryId={cat}&maxResults=25&key={key}")
            try:
                data = get(url)
            except Exception as e:
                print(f"YOUTUBE_ERROR {geo}/{cat_name}: {e}")
                data = None
            for rank, v in enumerate((data or {}).get("items", []), 1):
                s = v["snippet"]
                rec = videos.setdefault(v["id"], {
                    "id": v["id"], "title": s.get("title", ""), "channel": s.get("channelTitle", ""),
                    "tags": s.get("tags", [])[:15], "views": int(v.get("statistics", {}).get("viewCount", 0) or 0),
                    "published": s.get("publishedAt", "")[:10], "charts": [],
                })
                rec["charts"].append(f"{geo}/{cat_name}#{rank}")
            time.sleep(0.2)
    return sorted(videos.values(), key=lambda x: -x["views"])


# ---------------------------------------------------------------- wikipedia
def wiki_resolve(term: str) -> str | None:
    """Search term -> English Wikipedia title, only when the names really match."""
    lang = next((code for pat, code in SCRIPT_WIKI if re.search(pat, term)), "en")
    data = get(f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search"
               f"&srsearch={urllib.parse.quote(term)}&srlimit=1&format=json")
    time.sleep(0.4)
    hits = (data or {}).get("query", {}).get("search", [])
    if not hits:
        return None
    title = hits[0]["title"]
    if lang != "en":
        if title.replace(" ", "") != term.replace(" ", ""):
            return None
        ll = get(f"https://{lang}.wikipedia.org/w/api.php?action=query&prop=langlinks&lllang=en"
                 f"&titles={urllib.parse.quote(title)}&format=json")
        time.sleep(0.4)
        page = next(iter(((ll or {}).get("query", {}).get("pages", {}) or {"x": {}}).values()))
        links = page.get("langlinks", [])
        return links[0]["*"] if links else None
    t, tt = _tokens(term), _tokens(title.split("(")[0])
    return title if t and t == tt else None  # exact names only


def wiki_details(titles: list[str]) -> dict[str, dict]:
    info: dict[str, dict] = {}
    for i in range(0, len(titles), 20):
        chunk = titles[i: i + 20]
        params = {"action": "query", "format": "json", "redirects": "1",
                  "prop": "description|extracts|categories", "exintro": "1", "explaintext": "1",
                  "exlimit": "20", "cllimit": "max", "clshow": "!hidden", "titles": "|".join(chunk)}
        data = get("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params))
        time.sleep(0.8)
        q = (data or {}).get("query", {})
        redirect = {r["from"]: r["to"] for r in q.get("redirects", []) + q.get("normalized", [])}
        pages = {p.get("title"): p for p in q.get("pages", {}).values()}
        for t in chunk:
            p = pages.get(redirect.get(t, t), {})
            cats = [c["title"].removeprefix("Category:") for c in p.get("categories", [])]
            info[t] = {
                "title": p.get("title", t), "desc": p.get("description", ""),
                "lead": p.get("extract", "")[:1500],
                "religion": [c for c in cats if RELIGION_CAT.search(c) and not NOT_FAITH.search(c)],
                "heritage": [c for c in cats if RELIGION_CAT.search(c) and "descent" in c.lower()],
            }
    return info


def spike(title: str, day: dt.date) -> tuple[int, float]:
    start = day - dt.timedelta(days=8)
    t = urllib.parse.quote(title.replace(" ", "_"), safe="")
    url = ("https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/"
           f"all-access/user/{t}/daily/{start:%Y%m%d}00/{day:%Y%m%d}00")
    try:
        data = get(url)
    except Exception:
        data = None
    time.sleep(0.5)
    views = [x["views"] for x in (data or {}).get("items", [])]
    if not views:
        return 0, 0.0
    base = max(statistics.median(views[:-1] or [1]), 50)
    return views[-1], round(views[-1] / base, 1)


def blog_article(site: str, name: str) -> str:
    try:
        hits = get(f"https://{site}/wp-json/wp/v2/search?per_page=5&search={urllib.parse.quote(name)}") or []
    except Exception:
        return "?"
    words = [w for w in re.findall(r"[a-z]+", name.split(" (")[0].lower()) if w not in ("jr", "sr")]
    for h in hits:
        slug = h.get("url", "").rstrip("/").split("/")[-1]
        parts = set(slug.split("-"))
        if words and all(w in parts for w in words):  # every name word is a whole slug word
            return slug
    return ""


# ---------------------------------------------------------------- scoring
def kind_of(desc: str) -> str:
    head = desc.split("(")[0]
    if PERSON.search(desc) and not NOT_PERSON.search(head):
        return "person"
    if ENTERTAINMENT.search(desc):
        return "entertainment"
    return ""


def topic_category(d: dict) -> str:
    desc = d["desc"]
    if POLITICS_SPORT.search(desc) and not ENTERTAINMENT.search(desc):
        return "politics/sport"
    return "entertainment" if ENTERTAINMENT.search(desc) else "other"


def match_youtube(name: str, videos: list[dict]) -> list[dict]:
    key = squash(name)
    if len(key) < 6:
        return []
    out = []
    for v in videos:
        hay = squash(v["title"] + " " + v["channel"] + " " + " ".join(v["tags"]))
        if key in hay:
            out.append(v)
    return out


def build(top: int) -> dict:
    day = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1)
    top_pages = wiki_top(day, top)
    if not top_pages:
        day -= dt.timedelta(days=1)
        top_pages = wiki_top(day, top)
    trends = google_trends()
    videos = youtube_charts()

    term_title: dict[str, str | None] = {}
    for k, v in trends.items():
        try:
            term_title[k] = wiki_resolve(v["term"])
        except Exception:
            term_title[k] = None
    # music charts: the channel is usually the artist
    channel_title: dict[str, str | None] = {}
    for v in videos:
        if any("/Music#" in c for c in v["charts"]) and v["channel"] not in channel_title:
            ch = re.sub(r"\s*(VEVO|- Topic|Official)$", "", v["channel"], flags=re.I).strip()
            try:
                channel_title[v["channel"]] = wiki_resolve(ch)
            except Exception:
                channel_title[v["channel"]] = None

    titles = sorted(set(list(top_pages)[:top]) | {t for t in term_title.values() if t}
                    | {t for t in channel_title.values() if t})
    details = wiki_details(titles)

    topics: dict[str, dict] = {}
    for title in titles:
        d = details.get(title)
        if not d:
            continue
        kind = kind_of(d["desc"])
        if not kind:
            continue
        topics.setdefault(d["title"], {**d, "kind": kind, "trends": None})
    for k, title in term_title.items():
        d = details.get(title or "")
        if d and d["title"] in topics:
            topics[d["title"]]["trends"] = trends[k]

    rows = []
    for title, d in topics.items():
        views, ratio = spike(title, day)
        on_trends = d["trends"] is not None
        yt = match_youtube(title.split(" (")[0], videos)
        search_score = "HOT" if on_trends and ratio >= SPIKE_RATIO else ("WARM" if on_trends or ratio >= SPIKE_RATIO else "")
        if not search_score and not yt:
            continue
        news = (d["trends"] or {}).get("news", "")
        flags = sorted({m.lower() for m in RED_FLAG.findall(d["lead"] + " " + news)})
        geos = (d["trends"] or {}).get("geos", [])
        asia = any(GEOS[g] == "asia" for g in geos) or bool(ASIA_HINT.search(d["desc"] + d["lead"][:300]))
        rows.append({
            "name": title, "kind": d["kind"], "category": topic_category(d), "desc": d["desc"],
            "search": search_score, "wiki_views": views, "wiki_ratio": ratio,
            "trends_geos": geos, "trends_traffic": (d["trends"] or {}).get("traffic", ""), "news": news,
            "youtube": [{"id": v["id"], "title": v["title"], "views": v["views"], "charts": v["charts"]} for v in yt[:3]],
            "flags": flags, "religion": d["religion"][:3], "heritage": d["heritage"][:1],
            "slot": "Asia 14:00 UTC" if asia else "US 23:00 UTC",
        })

    for r in rows:
        r["section"] = ("common" if r["search"] and r["youtube"] else "youtube" if r["youtube"] else "search")
        r["religion_article"] = ""
        if r["kind"] == "person" and r["religion"] and not r["flags"]:
            r["religion_article"] = blog_article("whatreligionisinfo.com", r["name"])
            time.sleep(0.3)
        r["religion_verdict"] = religion_verdict(r)

    matched = {v["id"] for r in rows for v in r["youtube"]}
    yt_unmatched = [v for v in videos if v["id"] not in matched][:60]
    order = {"HOT": 0, "WARM": 1, "": 2}
    rows.sort(key=lambda r: (order[r["search"]], -len(r["youtube"]), -r["wiki_ratio"]))
    return {"generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
            "wiki_day": day.isoformat(), "google_trends_ok": bool(trends), "youtube_ok": bool(videos),
            "topics": rows, "youtube_unmatched": yt_unmatched}


def religion_verdict(r: dict) -> str:
    if r["kind"] != "person":
        return ""
    if r["flags"]:
        return "SKIP (red flag)"
    if not r["religion"]:
        return "HERITAGE ONLY" if r["heritage"] else "NO RELIGION ON RECORD"
    return "READY" if r["religion_article"] else "NEEDS ARTICLE"


# ---------------------------------------------------------------- report
def _yt(r: dict) -> str:
    if not r["youtube"]:
        return "–"
    v = r["youtube"][0]
    return f"{v['views']:,} views · {v['charts'][0]}"


def _row(r: dict) -> str:
    gt = f"{'/'.join(r['trends_geos'])} {r['trends_traffic']}".strip() or "–"
    flags = f" ⚠ {', '.join(r['flags'])}" if r["flags"] else ""
    why = (r["news"][:80].replace("|", "/") or "–") + flags
    return (f"| {r['search'] or '–'} | {r['name']} | {r['desc'][:45]} | {r['wiki_views']:,} ({r['wiki_ratio']}×) "
            f"| {gt} | {_yt(r)} | {why} |")


HEAD = "| Search | Topic | What | Wikipedia (×normal) | Google Trends | YouTube | Why trending |\n|---|---|---|---|---|---|---|"


def render(rep: dict) -> str:
    t = rep["topics"]
    common = [r for r in t if r["section"] == "common"]
    yt_only = [r for r in t if r["section"] == "youtube"]
    hot = [r for r in t if r["section"] == "search" and r["category"] == "entertainment"]
    rel = [r for r in t if r["kind"] == "person" and r["religion_verdict"] in ("READY", "NEEDS ARTICLE")]
    lines = [
        f"# Trend report · {rep['generated_utc'][:10]}",
        "",
        f"Sources: Google Trends US/GB/IN/PK ({'ok' if rep['google_trends_ok'] else 'BLOCKED'}) · "
        f"Wikipedia top pages for {rep['wiki_day']} · YouTube charts ({'ok' if rep['youtube_ok'] else 'skipped: no key'}).",
        "Search HOT = Google Trends AND Wikipedia ≥3× normal. WARM = one of the two.",
        "",
        "<!-- PICKS -->",
        "",
        "## 1. Common: trending on YouTube AND in search → video + article",
        "", HEAD, *([_row(r) for r in common] or ["| – | none today | | | | | |"]), "",
        "## 2. YouTube only → video",
        "", HEAD, *([_row(r) for r in yt_only] or ["| – | none matched | | | | | |"]), "",
        "### Top trending videos with no matched topic (read for names the script missed)",
        "",
        *[f"- {v['views']:,} · {v['charts'][0]} · {v['title'][:90]} — {v['channel']}" for v in rep["youtube_unmatched"][:25]],
        "",
        "## 3a. Blog only: Hot Topics Magazine (entertainment and pop culture search trends)",
        "", HEAD, *([_row(r) for r in hot[:25]] or ["| – | none today | | | | | |"]), "",
        "## 3b. Blog only: whatreligionisinfo.com (people with a religion on Wikipedia)",
        "",
        "| Verdict | Topic | Religion (Wikipedia categories) | Article | Slot | Section |",
        "|---|---|---|---|---|---|",
        *([f"| {r['religion_verdict']} | {r['name']} | {'; '.join(r['religion'])} | {r['religion_article'] or '–'} | {r['slot']} | {r['section']} |"
           for r in rel] or ["| – | none today | | | | |"]),
        "",
        "Religion comes from Wikipedia categories: read the cited sentence before writing or filming. Never guess.",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=150, help="Wikipedia top pages to scan")
    args = ap.parse_args()
    rep = build(args.top)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = rep["generated_utc"][:10]
    md = render(rep)
    (OUT_DIR / f"{stamp}.md").write_text(md)
    (OUT_DIR / f"{stamp}.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    (ROOT / "latest.md").write_text(md)
    (ROOT / "latest.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    n = {s: sum(r["section"] == s for r in rep["topics"]) for s in ("common", "youtube", "search")}
    print(f"wrote reports/{stamp}.md  common={n['common']} youtube_only={n['youtube']} search_only={n['search']} "
          f"google={'ok' if rep['google_trends_ok'] else 'BLOCKED'} youtube={'ok' if rep['youtube_ok'] else 'skipped'}")


if __name__ == "__main__":
    main()
