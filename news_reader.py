#!/usr/bin/env python3
"""
News Radio core: sources, fetching, full-article extraction, EN<->BN translation, voice.

Local use (optional):
    python news_reader.py tbs-economy        # build one feed into out/tbs-economy
    python news_reader.py --list             # list feed ids
"""

import asyncio
import html
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urljoin, urlparse

import requests

DHAKA = timezone(timedelta(hours=6))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9,bn;q=0.8"}
TIMEOUT = 25

# ───────────────────────────── Catalogue ─────────────────────────────

GROUPS = [("bd", "Bangladesh", "বাংলাদেশ"), ("intl", "International", "আন্তর্জাতিক")]

OUTLETS = [  # group, id, name, name_bn
    ("bd", "tbs", "The Business Standard", "দ্য বিজনেস স্ট্যান্ডার্ড"),
    ("bd", "dstar", "The Daily Star", "দ্য ডেইলি স্টার"),
    ("bd", "bb", "Bonik Barta", "বণিক বার্তা"),
    ("intl", "bbc", "BBC", "বিবিসি"),
    ("intl", "guardian", "The Guardian", "দ্য গার্ডিয়ান"),
    ("intl", "cnbc", "CNBC", "সিএনবিসি"),
]

SECTIONS = {
    "top": ("Top news", "শীর্ষ সংবাদ"),
    "economy": ("Economy", "অর্থনীতি"),
    "business": ("Business", "ব্যবসা-বাণিজ্য"),
}

TBS, DS = "https://www.tbsnews.net", "https://www.thedailystar.net"
FEEDS = {
    "tbs-top": dict(outlet="tbs", section="top", lang="en",
                    rss=[f"{TBS}/top-news/rss.xml"], page=f"{TBS}/", gnews="site:tbsnews.net"),
    "tbs-economy": dict(outlet="tbs", section="economy", lang="en",
                        rss=[f"{TBS}/economy/rss.xml"], page=f"{TBS}/economy",
                        gnews="site:tbsnews.net/economy"),
    "tbs-business": dict(outlet="tbs", section="business", lang="en", merge=True,
                         rss=[f"{TBS}/economy/industry/rss.xml", f"{TBS}/economy/banking/rss.xml",
                              f"{TBS}/economy/stocks/rss.xml"],
                         page=f"{TBS}/economy/industry", gnews="site:tbsnews.net/economy"),
    "dstar-top": dict(outlet="dstar", section="top", lang="en",
                      rss=[f"{DS}/top-news/rss.xml"], page=f"{DS}/", gnews="site:thedailystar.net"),
    "dstar-economy": dict(outlet="dstar", section="economy", lang="en",
                          rss=[f"{DS}/business/economy/rss.xml"], page=f"{DS}/business/economy",
                          gnews="site:thedailystar.net/business/economy"),
    "dstar-business": dict(outlet="dstar", section="business", lang="en",
                           rss=[f"{DS}/business/rss.xml"], page=f"{DS}/business",
                           gnews="site:thedailystar.net/business"),
    "bb-top": dict(outlet="bb", section="top", lang="bn", method="bb", gnews="site:bonikbarta.com"),
    "bb-economy": dict(outlet="bb", section="economy", lang="bn", method="bb",
                       gnews="site:bonikbarta.com/economy"),
    "bb-business": dict(outlet="bb", section="business", lang="bn", method="bb",
                        gnews="site:bonikbarta.com/economy"),
    "bbc-business": dict(outlet="bbc", section="business", lang="en",
                         rss=["https://feeds.bbci.co.uk/news/business/rss.xml"],
                         page="https://www.bbc.com/business", gnews="site:bbc.com/news business"),
    "guardian-business": dict(outlet="guardian", section="business", lang="en",
                              rss=["https://www.theguardian.com/uk/business/rss"],
                              page="https://www.theguardian.com/uk/business",
                              gnews="site:theguardian.com/business"),
    "cnbc-economy": dict(outlet="cnbc", section="economy", lang="en",
                         rss=["https://www.cnbc.com/id/20910258/device/rss/rss.html"],
                         page="https://www.cnbc.com/economy/", gnews="site:cnbc.com economy"),
}

VOICES = {"en": "en-GB-SoniaNeural", "bn": "bn-BD-NabanitaNeural"}
SKIP_URL = re.compile(r"/(videos?|live|av|audio|podcasts?|gallery|galleries|pictures?|"
                      r"in-pictures|newsletters?|crossword)s?/", re.I)


# ───────────────────────────── Fetching ──────────────────────────────

def get(url, tries=2):
    last = None
    for n in range(tries):
        try:
            r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
            r.raise_for_status()
            return r.content
        except Exception as e:
            last = e
            time.sleep(2 * (n + 1))
    raise last


def clean(text):
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return re.sub(r"\s+", " ", text).strip()


def _ts(s):
    try:
        return parsedate_to_datetime(s).timestamp()
    except Exception:
        return 0


def parse_rss(xml_bytes, strip_suffix=None):
    root = ET.fromstring(xml_bytes)
    items = []
    for it in root.iter("item"):
        t_el = it.find("title")
        title = clean("".join(t_el.itertext())) if t_el is not None else ""
        link = (it.findtext("link") or "").strip()
        if not link and t_el is not None:        # Daily Star puts <a href> inside <title>
            a = t_el.find("a")
            link = a.get("href", "") if a is not None else ""
        if strip_suffix:
            title = re.sub(rf"\s*[-–|]\s*{re.escape(strip_suffix)}\s*$", "", title, flags=re.I)
        if title and link:
            items.append({"title": title, "link": link, "ts": _ts(it.findtext("pubDate") or "")})
    return items


def scrape_links(page_url):
    """Generic fallback: article-looking links on a section page."""
    host = urlparse(page_url).netloc
    page = get(page_url).decode("utf-8", "ignore")
    seen, items = set(), []
    for href, inner in re.findall(r'<a[^>]+href="([^"#]+)"[^>]*>(.*?)</a>', page, re.S | re.I):
        url = urljoin(page_url, href)
        p = urlparse(url)
        if p.netloc != host or url in seen:
            continue
        if not re.search(r"(\d{5,}|/[A-Za-z0-9]{12,20}$)", p.path):
            continue
        title = clean(inner)
        if len(title) < 20:
            continue
        seen.add(url)
        items.append({"title": title, "link": url, "ts": 0})
    return items


def google_news(query, lang):
    loc = "hl=bn&gl=BD&ceid=BD:bn" if lang == "bn" else "hl=en-US&gl=US&ceid=US:en"
    url = f"https://news.google.com/rss/search?q={quote('when:1d ' + query)}&{loc}"
    items = parse_rss(get(url))
    for i in items:
        i["title"] = re.sub(r"\s+[-–]\s+[^-–]{2,40}$", "", i["title"])
    return items


# ── Bonik Barta: no RSS; uses its daily news sitemap + category pages ──

BB = "https://bonikbarta.com"
BB_BUSINESS = ["corporate", "bank", "share-market", "industry-commerce",
               "commodity-market", "international-business", "entrepreneur"]
_BB_ART = re.compile(r'href="(?:https://bonikbarta\.com)?(/[a-z\-]+/[A-Za-z0-9]{12,20})"')


def _bb_sitemap():
    entries = []
    today = datetime.now(DHAKA).date()
    for d in (today, today - timedelta(days=1)):
        url = f"{BB}/sitemaps/sitemap-news-{d.isoformat()}.xml?path=00000000010000000001"
        try:
            xml = get(url).decode("utf-8", "ignore")
        except Exception:
            continue
        for loc, mod in re.findall(r"<loc>(.*?)</loc>\s*<lastmod>(.*?)</lastmod>", xml, re.S):
            entries.append((loc.strip(), mod.strip()))
    entries.sort(key=lambda e: e[1], reverse=True)
    out, seen = [], set()
    for loc, mod in entries:
        if loc not in seen:
            seen.add(loc)
            out.append(loc)
    return out


def _bb_category(slugs):
    links = []
    for s in slugs:
        try:
            page = get(f"{BB}/categories/{s}").decode("utf-8", "ignore")
        except Exception:
            continue
        for path in _BB_ART.findall(page):
            if BB + path not in links:
                links.append(BB + path)
    return links


def bb_items(section):
    recent = _bb_sitemap()
    seg = lambda u: urlparse(u).path.strip("/").split("/")[0]
    if section == "top":
        front = _bb_category(["front-page"])
        links = front or [u for u in recent if seg(u) == "bangladesh"]
    else:
        business = set(_bb_category(BB_BUSINESS))
        econ = [u for u in recent if seg(u) == "economy"]
        if section == "business":
            links = [u for u in econ if u in business] or list(business)
        else:
            links = [u for u in econ if u not in business] or econ
    return [{"title": "", "link": u, "ts": 0} for u in links]


def fetch_items(cfg):
    """Newest-first candidate stories for a feed, with fallbacks."""
    items, errors = [], []
    if cfg.get("method") == "bb":
        try:
            items = bb_items(cfg["section"])
        except Exception as e:
            errors.append(f"bonik barta: {e}")
    for url in cfg.get("rss", []):
        try:
            items += parse_rss(get(url))
            if not cfg.get("merge"):
                break
        except Exception as e:
            errors.append(f"{url}: {e}")
    if cfg.get("merge"):
        items.sort(key=lambda i: i["ts"], reverse=True)
    if not items and cfg.get("page"):
        try:
            items = scrape_links(cfg["page"])
        except Exception as e:
            errors.append(f"page: {e}")
    if not items and cfg.get("gnews"):
        try:
            items = google_news(cfg["gnews"], cfg["lang"])
        except Exception as e:
            errors.append(f"google news: {e}")
    seen, out = set(), []
    for i in items:
        if i["link"] in seen or SKIP_URL.search(urlparse(i["link"]).path):
            continue
        seen.add(i["link"])
        out.append(i)
    for e in errors:
        print("  !", e)
    return out


# ─────────────────────────── Full articles ───────────────────────────

_JUNK = re.compile(r"^(Photo|Photos|File photo|Image|Infographic|Read more|Also read|Read also|"
                   r"Follow us|Subscribe|Click here|Sign up|Representational image|ছবি|আরও পড়ুন|"
                   r"আরো পড়ুন|সংগৃহীত|প্রতীকী ছবি)\b", re.I)


def fetch_article(url, max_chars=6000):
    """Return {'title', 'body'} ('' body if it can't be read)."""
    if not url.startswith("https://") or "news.google.com" in url:
        return {"title": "", "body": ""}
    try:
        page = get(url).decode("utf-8", "ignore")
    except Exception as e:
        print(f"  ! article fetch failed: {e}")
        return {"title": "", "body": ""}
    m = (re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"', page)
         or re.search(r'<meta[^>]+content="([^"]+)"[^>]+property="og:title"', page)
         or re.search(r"<title>(.*?)</title>", page, re.S))
    title = clean(m.group(1)) if m else ""
    title = re.sub(r"\s*[|–-]\s*(The Business Standard|The Daily Star|বণিক বার্তা|Bonik Barta|"
                   r"BBC News|The Guardian|CNBC)\s*$", "", title)
    text = ""
    try:
        import trafilatura
        text = trafilatura.extract(page, include_comments=False, include_tables=False,
                                   favor_precision=True) or ""
    except ImportError:
        pass
    if len(text) < 300:
        paras = [clean(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", page, re.S | re.I)]
        text = "\n".join(p for p in paras if len(p) > 60)
    out, total = [], 0
    for p in (x.strip() for x in text.split("\n")):
        if len(p) < 40 or _JUNK.match(p):
            continue
        if total + len(p) > max_chars:
            break
        out.append(p)
        total += len(p)
    return {"title": title, "body": "\n".join(out)}


# ──────────────────────────── Translation ────────────────────────────

def _gtx(text, sl, tl):
    r = requests.post("https://translate.googleapis.com/translate_a/single",
                      params={"client": "gtx", "sl": sl, "tl": tl, "dt": "t"},
                      data={"q": text}, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    return "".join(seg[0] for seg in r.json()[0] if seg[0])


def _deep(text, sl, tl):
    from deep_translator import GoogleTranslator
    return GoogleTranslator(source=sl, target=tl).translate(text)


def _translate_once(text, sl, tl):
    for attempt in range(4):
        for engine in (_gtx, _deep):
            try:
                out = engine(text, sl, tl)
                if out:
                    return out
            except Exception as e:
                print(f"  ! translate {engine.__name__} try {attempt + 1}: {e}")
        time.sleep(5 * (attempt + 1))
    return None


def translate_lines(texts, sl, tl):
    """Translate a list of short strings in one request. Falls back to originals."""
    idx = [n for n, t in enumerate(texts) if t]
    if not idx:
        return list(texts)
    joined = "\n".join(texts[n].replace("\n", " ") for n in idx)
    res = _translate_once(joined, sl, tl)
    out = list(texts)
    if res:
        parts = [p.strip() for p in res.split("\n")]
        if len(parts) == len(idx):
            for n, p in zip(idx, parts):
                out[n] = p or texts[n]
            return out
        for n in idx:                                  # line count drifted: one by one
            out[n] = _translate_once(texts[n], sl, tl) or texts[n]
            time.sleep(1)
    return out


def translate_long(text, sl, tl, chunk=3800):
    """Paragraph-aligned chunks. Returns None if any chunk fails."""
    chunks, cur = [], ""
    for p in text.split("\n"):
        if cur and len(cur) + len(p) + 1 > chunk:
            chunks.append(cur)
            cur = p
        else:
            cur = f"{cur}\n{p}" if cur else p
    if cur:
        chunks.append(cur)
    out = []
    for c in chunks:
        res = _translate_once(c, sl, tl)
        if not res:
            return None
        out.append(res)
        time.sleep(1.2)
    return "\n".join(out)


# ─────────────────────────────── Voice ───────────────────────────────

async def _speak(text, lang, path, sem):
    async with sem:
        for attempt in range(3):
            try:
                import edge_tts
                await edge_tts.Communicate(text, VOICES[lang], rate="-4%").save(path)
                return
            except Exception as e:
                print(f"  ! edge-tts try {attempt + 1} ({path}): {e}")
                await asyncio.sleep(3 * (attempt + 1))
        from gtts import gTTS
        await asyncio.to_thread(lambda: gTTS(text, lang=lang).save(path))


def synthesize_many(jobs, parallel=4):
    """jobs: [(text, lang, path)] — voiced concurrently."""
    async def run():
        sem = asyncio.Semaphore(parallel)
        await asyncio.gather(*(_speak(t, l, p, sem) for t, l, p in jobs))
    asyncio.run(run())


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] == "--list":
        print("\n".join(FEEDS))
    else:
        import build_feed
        build_feed.build(sys.argv[1])
