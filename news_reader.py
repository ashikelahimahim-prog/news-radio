#!/usr/bin/env python3
# NEWS RADIO VERSION 3 (11 Dec 2026)
"""
News Radio core: source map, fetching, freshness checks, full-article extraction, voice.

Each section has an English source and a Bangla source taken from the outlet's own
edition. Nothing is translated for Bangladeshi outlets. International outlets have
no Bangla edition, so their Bangla audio is machine translated and labelled.

    python news_reader.py --list            # section ids
    python news_reader.py --matrix [id|all] # JSON list for the workflow
"""

import asyncio
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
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

# ─────────────────────────────── Source map ───────────────────────────────

TBS, DS, DSB = "https://www.tbsnews.net", "https://www.thedailystar.net", "https://bangla.thedailystar.net"
BBN, BBE = "https://bonikbarta.com", "https://en.bonikbarta.com"
BB_PATH = {BBN: "00000000010000000001", BBE: "00000000010000000002"}


def sec(id, name, name_bn, en=None, bn=None, parent=None, stories=5, max_age=24):
    return dict(id=id, name=name, name_bn=name_bn, en=en, bn=bn, parent=parent,
                stories=stories, max_age=max_age)


def tbs_sub(slug, name, name_bn):
    return sec(f"tbs-{slug}", name, name_bn, parent="tbs-economy", stories=3, max_age=72,
               en=dict(pages=[f"{TBS}/economy/{slug}"], rss=[f"{TBS}/economy/{slug}/rss.xml"],
                       prefix=rf"^/economy/{slug}/"))


def bb_cat(slug, name, name_bn):
    return sec(f"bb-{slug}", name, name_bn, parent="bb-economy", stories=3, max_age=72,
               bn=dict(bb=BBN, cats=[slug]))


OUTLETS = [
    dict(id="tbs", group="bd", name="The Business Standard", name_bn="দ্য বিজনেস স্ট্যান্ডার্ড", sections=[
        sec("tbs-latest", "Latest", "সর্বশেষ",
            en=dict(pages=[f"{TBS}/"], rss=[f"{TBS}/top-news/rss.xml"], order="page"),
            bn=dict(pages=[f"{TBS}/bangla"], prefix=r"^/bangla/", order="page")),
        sec("tbs-bangladesh", "Bangladesh", "বাংলাদেশ",
            en=dict(pages=[f"{TBS}/bangladesh"], rss=[f"{TBS}/bangladesh/rss.xml"], prefix=r"^/bangladesh/"),
            bn=dict(pages=[f"{TBS}/bangla/bangladesh"], prefix=r"^/bangla/bangladesh/")),
        sec("tbs-economy", "Economy", "অর্থনীতি",
            en=dict(pages=[f"{TBS}/economy"], rss=[f"{TBS}/economy/rss.xml"], prefix=r"^/economy/"),
            bn=dict(pages=[f"{TBS}/bangla/Economy"], prefix=r"^/bangla/economy/")),
        tbs_sub("banking", "Banking", "ব্যাংকিং"),
        tbs_sub("stocks", "Stocks", "শেয়ারবাজার"),
        tbs_sub("industry", "Industry", "শিল্প"),
        tbs_sub("rmg", "RMG", "তৈরি পোশাক"),
        tbs_sub("energy", "Energy", "জ্বালানি"),
        tbs_sub("bazaar", "Bazaar", "বাজার"),
        tbs_sub("corporates", "Corporates", "কর্পোরেট"),
        tbs_sub("aviation", "Aviation", "এভিয়েশন"),
    ]),
    dict(id="dstar", group="bd", name="The Daily Star", name_bn="দ্য ডেইলি স্টার", sections=[
        sec("ds-top", "Top news", "শীর্ষ সংবাদ",
            en=dict(pages=[f"{DS}/"], rss=[f"{DS}/top-news/rss.xml"], order="page"),
            bn=dict(pages=[f"{DSB}/"], order="page")),
        sec("ds-bangladesh", "Bangladesh", "বাংলাদেশ",
            en=dict(pages=[f"{DS}/news/bangladesh"], prefix=r"^/news/bangladesh/"),
            bn=dict(pages=[f"{DSB}/news/bangladesh"], prefix=r"^/news/bangladesh/")),
        sec("ds-opinion", "Opinion", "মতামত", max_age=48,
            en=dict(pages=[f"{DS}/opinion"], prefix=r"^/opinion/"),
            bn=dict(pages=[f"{DSB}/opinion/views"], prefix=r"^/opinion/")),
        sec("ds-business", "Business", "বাণিজ্য",
            en=dict(pages=[f"{DS}/business"], rss=[f"{DS}/business/rss.xml"], prefix=r"^/business/"),
            bn=dict(pages=[f"{DSB}/business"], prefix=r"^/(business|economy)/")),
        sec("ds-economy", "Economy", "অর্থনীতি", parent="ds-business", stories=4, max_age=48,
            en=dict(pages=[f"{DS}/business/economy"], rss=[f"{DS}/business/economy/rss.xml"],
                    prefix=r"^/business/economy/"),
            bn=dict(pages=[f"{DSB}/economy"], prefix=r"^/economy/")),
        sec("ds-banks", "Banks", "ব্যাংক", parent="ds-business", stories=3, max_age=72,
            en=dict(pages=[f"{DS}/business/economy/banks"], rss=[f"{DS}/business/economy/banks/rss.xml"],
                    prefix=r"^/business/economy/banks/"),
            bn=dict(pages=[f"{DSB}/economy/bank", f"{DSB}/economy", f"{DSB}/business"],
                    rss=[f"{DSB}/economy/bank/rss.xml"], prefix=r"^/economy/bank/")),
        sec("ds-stocks", "Share market", "শেয়ারবাজার", parent="ds-business", stories=3, max_age=72,
            bn=dict(pages=[f"{DSB}/economy/share-market", f"{DSB}/economy", f"{DSB}/business"],
                    rss=[f"{DSB}/economy/share-market/rss.xml"], prefix=r"^/economy/share-market/")),
        sec("ds-global", "Global economy", "বিশ্ব অর্থনীতি", parent="ds-business", stories=3, max_age=72,
            en=dict(pages=[f"{DS}/business/global-economy"], rss=[f"{DS}/business/global-economy/rss.xml"],
                    prefix=r"^/business/global-economy/"),
            bn=dict(pages=[f"{DSB}/business/world-economy", f"{DSB}/business"],
                    prefix=r"^/business/world-economy/")),
        sec("ds-industries", "Industries", "শিল্প", parent="ds-business", stories=3, max_age=72,
            en=dict(pages=[f"{DS}/business/industries"], rss=[f"{DS}/business/industries/rss.xml"],
                    prefix=r"^/business/industries/")),
        sec("ds-agriculture", "Agriculture", "কৃষি", parent="ds-business", stories=3, max_age=72,
            en=dict(pages=[f"{DS}/business/agriculture"], rss=[f"{DS}/business/agriculture/rss.xml"],
                    prefix=r"^/business/agriculture/")),
        sec("ds-startups", "Startups", "স্টার্টআপ", parent="ds-business", stories=3, max_age=72,
            en=dict(pages=[f"{DS}/business/startups"], rss=[f"{DS}/business/startups/rss.xml"],
                    prefix=r"^/business/startups/")),
    ]),
    dict(id="bb", group="bd", name="Bonik Barta", name_bn="বণিক বার্তা", sections=[
        sec("bb-latest", "Latest", "সর্বশেষ",
            en=dict(bb=BBE, skip=["sports", "entertainment", "lifestyle"]),
            bn=dict(bb=BBN, skip=["sports", "entertainment", "lifestyle"])),
        sec("bb-economy", "Economy & business", "অর্থনীতি ও বাণিজ্য",
            en=dict(bb=BBE, segs=["business", "economy"]),
            bn=dict(bb=BBN, segs=["economy"])),
        bb_cat("bank", "Banks", "ব্যাংক"),
        bb_cat("share-market", "Share market", "শেয়ারবাজার"),
        bb_cat("industry-commerce", "Industry & commerce", "শিল্প-বাণিজ্য"),
        bb_cat("corporate", "Corporate", "কর্পোরেট"),
        bb_cat("commodity-market", "Commodity market", "পণ্যবাজার"),
        bb_cat("international-business", "International business", "আন্তর্জাতিক বাণিজ্য"),
        bb_cat("agriculture", "Agriculture", "কৃষি"),
    ]),
    dict(id="bbc", group="intl", name="BBC", name_bn="বিবিসি", sections=[
        sec("bbc-business", "Business", "ব্যবসা",
            en=dict(rss=["https://feeds.bbci.co.uk/news/business/rss.xml"]), bn=dict(translate=True)),
    ]),
    dict(id="guardian", group="intl", name="The Guardian", name_bn="দ্য গার্ডিয়ান", sections=[
        sec("guardian-business", "Business", "ব্যবসা",
            en=dict(guardian="business"), bn=dict(translate=True)),
    ]),
    dict(id="cnbc", group="intl", name="CNBC", name_bn="সিএনবিসি", sections=[
        sec("cnbc-economy", "Economy", "অর্থনীতি",
            en=dict(rss=["https://www.cnbc.com/id/20910258/device/rss/rss.html"]), bn=dict(translate=True)),
    ]),
]
GROUPS = [("bd", "Bangladesh", "বাংলাদেশ"), ("intl", "International", "আন্তর্জাতিক")]
SECTIONS = {s["id"]: dict(s, outlet=o["id"]) for o in OUTLETS for s in o["sections"]}

VOICES = {"en": "en-GB-SoniaNeural", "bn": "bn-BD-NabanitaNeural"}
SKIP_URL = re.compile(r"/(videos?|live|av|audio|podcasts?|gallery|galleries|pictures?|in-pictures|"
                      r"photos?|photo-feature|multimedia|star-multimedia|newsletters?|crossword|"
                      r"tags?|topics?|author|search|job|jobs)(/|$)", re.I)


# ─────────────────────────────── Fetching ────────────────────────────────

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


def norm(url):
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}{p.path.rstrip('/')}"


def parse_time(s):
    """ISO 8601 / RFC 822 → aware datetime, or None."""
    if not s:
        return None
    s = s.strip()
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00").replace(" ", "T", 1))
    except ValueError:
        try:
            d = parsedate_to_datetime(s)
        except Exception:
            return None
    return d if d.tzinfo else d.replace(tzinfo=DHAKA)


def art_id(url):
    m = re.search(r"(\d{5,})/?$", urlparse(url).path)
    return int(m.group(1)) if m else None


def parse_rss(xml_bytes):
    root = ET.fromstring(xml_bytes)
    items = []
    for it in root.iter("item"):
        t_el = it.find("title")
        title = clean("".join(t_el.itertext())) if t_el is not None else ""
        link = (it.findtext("link") or "").strip()
        if not link and t_el is not None:            # Daily Star puts <a href> inside <title>
            a = t_el.find("a")
            link = a.get("href", "") if a is not None else ""
        if title and link:
            items.append({"title": title, "link": link, "when": parse_time(it.findtext("pubDate"))})
    return items


def scrape_links(page_url):
    """Article links in page order (top of the page first)."""
    host = urlparse(page_url).netloc
    page = get(page_url).decode("utf-8", "ignore")
    page = re.sub(r"<(nav|footer)\b.*?</\1>", " ", page, flags=re.S | re.I)
    items = []
    for href, inner in re.findall(r'<a\b[^>]*?href="([^"#]+)"[^>]*>(.*?)</a>', page, re.S | re.I):
        url = urljoin(page_url, href)
        p = urlparse(url)
        if p.netloc != host:
            continue
        path = p.path.rstrip("/")
        if not (re.search(r"\d{5,}$", path) or re.search(r"/[A-Za-z0-9]{12,20}$", path)):
            continue
        items.append({"title": clean(inner), "link": url, "when": None})
    return items


# Bonik Barta: pages are built in the browser, so use its news sitemaps + category pages
_BB_ART = re.compile(r'href="(?:https://(?:en\.)?bonikbarta\.com)?(/[a-z\-]+/[A-Za-z0-9]{12,20})/?"')


def bb_items(src):
    host = src["bb"]
    today = datetime.now(DHAKA).date()
    recent = {}
    for d in (today, today - timedelta(days=1), today - timedelta(days=2)):
        url = f"{host}/sitemaps/sitemap-news-{d.isoformat()}.xml?path={BB_PATH[host]}"
        try:
            xml = get(url).decode("utf-8", "ignore")
        except Exception:
            continue
        for loc, mod in re.findall(r"<loc>\s*(.*?)\s*</loc>\s*<lastmod>\s*(.*?)\s*</lastmod>", xml, re.S):
            recent[norm(loc)] = parse_time(mod)
    seg = lambda u: urlparse(u).path.strip("/").split("/")[0]
    if src.get("cats"):
        links = []
        for c in src["cats"]:
            try:
                page = get(f"{host}/categories/{c}").decode("utf-8", "ignore")
            except Exception as e:
                print(f"  ! bonik barta category {c}: {e}")
                continue
            for path in _BB_ART.findall(page):
                u = host + path
                if u not in links:
                    links.append(u)
        return [{"title": "", "link": u, "when": recent.get(u)} for u in links]
    rows = [(u, w) for u, w in recent.items()
            if (not src.get("segs") or seg(u) in src["segs"]) and seg(u) not in src.get("skip", [])]
    rows.sort(key=lambda r: r[1] or datetime.min.replace(tzinfo=DHAKA), reverse=True)
    return [{"title": "", "link": u, "when": w} for u, w in rows]


def guardian_items(section):
    """The Guardian's open content API. Needs a free developer key in the GUARDIAN_API_KEY secret."""
    key = os.environ.get("GUARDIAN_API_KEY", "").strip()
    if not key:
        raise RuntimeError("no GUARDIAN_API_KEY secret set")
    url = (f"https://content.guardianapis.com/search?section={section}&order-by=newest&page-size=20"
           f"&show-fields=headline,bodyText&api-key={key}")
    data = json.loads(get(url))
    items = []
    for r in data.get("response", {}).get("results", []):
        f = r.get("fields", {})
        body = re.sub(r"\s+", " ", f.get("bodyText", "")).strip()
        sentences, out, total = re.split(r"(?<=[.!?])\s+", body), [], 0
        for snt in sentences:
            if total + len(snt) > 5500:
                break
            out.append(snt)
            total += len(snt)
        paras = [" ".join(out[i:i + 4]) for i in range(0, len(out), 4)]
        items.append({"title": clean(f.get("headline") or r.get("webTitle", "")), "link": r.get("webUrl", ""),
                      "when": parse_time(r.get("webPublicationDate")), "body": "\n".join(paras)})
    return items


def candidates(src):
    """Newest / most prominent first, de-duplicated, filtered to the section."""
    page_items, rss_items, errors = [], [], []
    if src.get("guardian"):
        try:
            return guardian_items(src["guardian"])
        except Exception as e:
            print(f"  ! guardian api: {e}")
            return []
    if src.get("bb"):
        try:
            page_items = bb_items(src)
        except Exception as e:
            errors.append(f"bonik barta: {e}")
    for url in src.get("pages", []):
        try:
            page_items += scrape_links(url)
        except Exception as e:
            errors.append(f"{url}: {e}")
    for url in src.get("rss", []):
        try:
            rss_items += parse_rss(get(url))
        except Exception as e:
            errors.append(f"{url}: {e}")
    for e in errors:
        print("  !", e)

    when = {norm(i["link"]): i["when"] for i in rss_items if i["when"]}
    titles = {norm(i["link"]): i["title"] for i in rss_items}
    pref = re.compile(src["prefix"], re.I) if src.get("prefix") else None
    seen, out = set(), []
    for i in page_items + rss_items:
        key = norm(i["link"])
        path = urlparse(key).path
        if key in seen or SKIP_URL.search(path) or (pref and not pref.search(path + "/")):
            continue
        seen.add(key)
        out.append({"title": titles.get(key) or i["title"], "link": i["link"],
                    "when": i["when"] or when.get(key)})

    if src.get("order") != "page" and not src.get("bb"):
        # Section pages: newest first. Article ids on TBS/Daily Star rise over time.
        def key(i):
            if i["when"]:
                return (1, i["when"].timestamp())
            aid = art_id(i["link"])
            return (0, aid or 0)
        if all(art_id(i["link"]) for i in out):
            out.sort(key=lambda i: art_id(i["link"]), reverse=True)
        else:
            out.sort(key=key, reverse=True)
    return out


# ───────────────────────────── Full articles ─────────────────────────────

_JUNK = re.compile(r"^(Photo|Photos|File photo|Image|Infographic|Read more|Also read|Read also|"
                   r"Follow us|Subscribe|Click here|Sign up|Representational image|ছবি|আরও পড়ুন|"
                   r"আরো পড়ুন|আরও পড়ুন|সংগৃহীত|প্রতীকী ছবি|ফাইল ছবি)\b", re.I)
_SUFFIX = re.compile(r"\s*[|–-]\s*(The Business Standard|The Daily Star( Bangla)?|দ্য ডেইলি স্টার( বাংলা)?|"
                     r"ডেইলি স্টার বাংলা|বণিক বার্তা|Bonik Barta|BBC News|The Guardian|CNBC|"
                     r"টিবিএস|TBS)\s*$", re.I)
_DATE_PATTERNS = [
    r'<meta[^>]+(?:property|name)="(?:article:published_time|og:published_time|publish-date|'
    r'pubdate|publishdate|date|dc\.date)"[^>]+content="([^"]+)"',
    r'<meta[^>]+content="([^"]+)"[^>]+(?:property|name)="(?:article:published_time|og:published_time)"',
    r'"datePublished"\s*:\s*"([^"]+)"',
    r'itemprop="datePublished"[^>]+(?:content|datetime)="([^"]+)"',
    r'<time[^>]+datetime="([^"]+)"',
]


def published(page):
    for pat in _DATE_PATTERNS:
        m = re.search(pat, page, re.I)
        if m:
            d = parse_time(m.group(1))
            if d:
                return d
    try:
        import trafilatura
        md = trafilatura.extract_metadata(page)
        if md and md.date:
            return parse_time(md.date + "T12:00:00+06:00")
    except Exception:
        pass
    return None


def fetch_article(url, max_chars=5500):
    """{'title', 'body', 'when'} — body '' if it can't be read."""
    empty = {"title": "", "body": "", "when": None}
    if not url.startswith("https://") or "news.google.com" in url:
        return empty
    try:
        page = get(url).decode("utf-8", "ignore")
    except Exception as e:
        print(f"  ! article fetch failed: {e}")
        return empty
    m = (re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"', page)
         or re.search(r'<meta[^>]+content="([^"]+)"[^>]+property="og:title"', page)
         or re.search(r"<title>(.*?)</title>", page, re.S))
    title = _SUFFIX.sub("", clean(m.group(1))) if m else ""
    text = ""
    try:
        import trafilatura
        text = trafilatura.extract(page, include_comments=False, include_tables=False,
                                   favor_precision=True) or ""
    except ImportError:
        pass
    if len(text) < 300:
        paras = [clean(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", page, re.S | re.I)]
        text = "\n".join(p for p in paras if len(p) > 50)
    out, total = [], 0
    for p in (x.strip() for x in text.split("\n")):
        if len(p) < 35 or _JUNK.match(p):
            continue
        if total + len(p) > max_chars:
            break
        out.append(p)
        total += len(p)
    return {"title": title, "body": "\n".join(out), "when": published(page)}


# ───────────────────── Translation (international outlets only) ─────────────────────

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


def translate_long(text, sl="en", tl="bn", chunk=3800):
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


# ───────────────────────────────── Voice ─────────────────────────────────

def audio_key(text, lang):
    return hashlib.sha1(f"{VOICES[lang]}|{text}".encode()).hexdigest()[:16]


def already_published(rel):
    """Reuse audio from the live site when the same text was voiced before."""
    site = os.environ.get("SITE_URL", "").rstrip("/")
    if not site:
        return False
    try:
        return requests.head(f"{site}/{rel}", timeout=10, allow_redirects=True).status_code == 200
    except Exception:
        return False


async def _speak(text, lang, path, sem):
    async with sem:
        tmp = path + ".raw.mp3"
        for attempt in range(3):
            try:
                import edge_tts
                await edge_tts.Communicate(text, VOICES[lang], rate="-4%").save(tmp)
                break
            except Exception as e:
                print(f"  ! edge-tts try {attempt + 1}: {e}")
                await asyncio.sleep(3 * (attempt + 1))
        else:
            from gtts import gTTS
            await asyncio.to_thread(lambda: gTTS(text, lang=lang).save(tmp))
        if shutil.which("ffmpeg"):           # 32 kbps mono: clear speech, ~1/3 smaller files
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-loglevel", "error", "-y", "-i", tmp, "-ac", "1", "-b:a", "32k", path)
            await proc.wait()
            if proc.returncode == 0:
                os.remove(tmp)
                return
        os.replace(tmp, path)


def synthesize_many(jobs, parallel=4):
    async def run():
        sem = asyncio.Semaphore(parallel)
        await asyncio.gather(*(_speak(t, l, p, sem) for t, l, p in jobs))
    asyncio.run(run())


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--matrix":
        want = sys.argv[2] if len(sys.argv) > 2 else "all"
        if want != "all" and want not in SECTIONS:
            sys.exit(f"Unknown section: {want}")
        print(json.dumps(list(SECTIONS) if want == "all" else [want]))
    else:
        print("\n".join(SECTIONS))
