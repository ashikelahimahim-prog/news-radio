#!/usr/bin/env python3
"""
News Reader: The Business Standard (tbsnews.net) + Reuters
Fetches current front-page headlines and reads them aloud in English or Bangla.

Usage:
    python news_reader.py                       # interactive prompts
    python news_reader.py -s tbs -l bn          # TBS headlines in Bangla
    python news_reader.py -s reuters -l en -n 8 # 8 Reuters headlines in English
    python news_reader.py -s all -l bn --summary --no-play

Install:
    pip install requests edge-tts deep-translator
    (optional fallback voice: pip install gTTS)
"""

import argparse
import asyncio
import html
import os
import platform
import re
import shutil
import subprocess
import time
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from urllib.parse import quote

try:
    import requests
except ImportError:
    sys.exit("Missing dependency: pip install requests")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
TIMEOUT = 20

SOURCES = {
    "tbs": {
        "name": "The Business Standard",
        "name_bn": "দ্য বিজনেস স্ট্যান্ডার্ড",
        "feeds": ["https://www.tbsnews.net/top-news/rss.xml",
                  "https://tbsnews.net/top-news/rss.xml"],
        "home": "https://www.tbsnews.net/",
        "gnews_site": "tbsnews.net",
    },
    "tbs_eco": {
        "name": "TBS Economy",
        "name_bn": "টিবিএস অর্থনীতি",
        "feeds": ["https://www.tbsnews.net/economy/rss.xml",
                  "https://tbsnews.net/economy/rss.xml"],
        "home": "https://www.tbsnews.net/economy",
        "gnews_site": "tbsnews.net/economy",
    },
    "reuters": {
        "name": "Reuters",
        "name_bn": "রয়টার্স",
        # Reuters has no public RSS and blocks scrapers; Google News mirrors its latest stories.
        "feeds": [],
        "home": None,
        "gnews_site": "reuters.com",
    },
}

VOICES = {
    "en": "en-GB-SoniaNeural",
    "bn": "bn-BD-NabanitaNeural",   # male alternative: bn-BD-PradeepNeural
}


# ───────────────────────────── Fetching ─────────────────────────────

def _get(url):
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    return r.content


def _clean(text):
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return re.sub(r"\s+", " ", text).strip()


def parse_rss(xml_bytes, strip_suffix=None):
    root = ET.fromstring(xml_bytes)
    items = []
    for it in root.iter("item"):
        title = _clean(it.findtext("title"))
        if strip_suffix:
            title = re.sub(rf"\s*[-–|]\s*{re.escape(strip_suffix)}\s*$", "", title, flags=re.I)
        desc = _clean(it.findtext("description"))
        link = (it.findtext("link") or "").strip()
        if title:
            items.append({"title": title, "summary": desc if desc != title else "", "link": link})
    return items


def scrape_tbs_home(url):
    """Fallback: pull headline links straight from the TBS homepage."""
    page = _get(url).decode("utf-8", "ignore")
    seen, items = set(), []
    pattern = re.compile(
        r'<a[^>]+href="(/[a-z0-9\-/]+-\d{5,})"[^>]*>(.*?)</a>', re.I | re.S)
    for href, inner in pattern.findall(page):
        title = _clean(inner)
        if len(title) < 25 or href in seen:
            continue
        seen.add(href)
        items.append({"title": title, "summary": "", "link": "https://www.tbsnews.net" + href})
    return items


def google_news(site, suffix):
    url = ("https://news.google.com/rss/search?q="
           + quote(f"when:1d site:{site}") + "&hl=en-US&gl=US&ceid=US:en")
    items = parse_rss(_get(url), strip_suffix=suffix)
    for i in items:          # Google News descriptions just repeat the headline
        i["summary"] = ""
    return items


def fetch(source_key, count):
    src = SOURCES[source_key]
    errors = []
    for feed in src["feeds"]:
        try:
            items = parse_rss(_get(feed))
            if items:
                return items[:count]
        except Exception as e:
            errors.append(f"{feed}: {e}")
    if src["home"]:
        try:
            items = scrape_tbs_home(src["home"])
            if items:
                return items[:count]
        except Exception as e:
            errors.append(f"homepage: {e}")
    try:
        suffix = "The Business Standard" if source_key.startswith("tbs") else "Reuters"
        items = google_news(src["gnews_site"], suffix)
        if items:
            return items[:count]
    except Exception as e:
        errors.append(f"Google News: {e}")
    print(f"  ! Could not fetch {src['name']}:\n    " + "\n    ".join(errors))
    return []


# ─────────────────────────── Full articles ──────────────────────────

_JUNK = re.compile(r"(^Photo:|^File photo|^Infographic|^Read more|^Also read|"
                   r"^Follow us|^Subscribe|^Click here|^Representational image)", re.I)


def fetch_article(url, max_chars=7000):
    """Return the article body as clean paragraphs ('' if it can't be read)."""
    if not url.startswith("https://") or "news.google.com" in url:
        return ""
    try:
        page = _get(url).decode("utf-8", "ignore")
    except Exception as e:
        print(f"  ! article fetch failed: {e}")
        return ""
    text = ""
    try:
        import trafilatura
        text = trafilatura.extract(page, include_comments=False, include_tables=False,
                                   favor_precision=True) or ""
    except ImportError:
        pass
    if len(text) < 300:  # fallback: plain <p> tags
        paras = [_clean(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", page, re.S | re.I)]
        text = "\n".join(p for p in paras if len(p) > 60)
    paras = [p.strip() for p in text.split("\n") if len(p.strip()) > 40 and not _JUNK.match(p.strip())]
    out, total = [], 0
    for p in paras:
        if total + len(p) > max_chars:
            break
        out.append(p)
        total += len(p)
    return "\n".join(out)


# ──────────────────────────── Translation ───────────────────────────

def _gtx(text):
    r = requests.post(
        "https://translate.googleapis.com/translate_a/single",
        params={"client": "gtx", "sl": "en", "tl": "bn", "dt": "t"},
        data={"q": text}, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    return "".join(seg[0] for seg in r.json()[0] if seg[0])


def _deep(text):
    from deep_translator import GoogleTranslator
    return GoogleTranslator(source="en", target="bn").translate(text)


def translate_bn(texts):
    """Translate a list of strings to Bangla in ONE request (avoids rate limits).
    Retries with back-off; if translation is unavailable, keeps English instead of failing."""
    idx = [n for n, t in enumerate(texts) if t]
    if not idx:
        return texts
    joined = "\n".join(texts[n].replace("\n", " ") for n in idx)

    for attempt in range(4):
        for engine in (_gtx, _deep):
            try:
                parts = [p.strip() for p in engine(joined).split("\n")]
                if len(parts) == len(idx):
                    out = list(texts)
                    for n, p in zip(idx, parts):
                        out[n] = p or texts[n]
                    return out
            except Exception as e:
                print(f"  ! translate ({engine.__name__}) attempt {attempt + 1}: {e}")
        time.sleep(5 * (attempt + 1))

    print("  ! Bangla translation unavailable — keeping English headlines.")
    return list(texts)


def translate_long_bn(text, chunk=4000):
    """Translate a long article in paragraph-aligned chunks. Returns None on failure."""
    paras, chunks, cur = text.split("\n"), [], ""
    for p in paras:
        if cur and len(cur) + len(p) + 1 > chunk:
            chunks.append(cur)
            cur = p
        else:
            cur = f"{cur}\n{p}" if cur else p
    if cur:
        chunks.append(cur)
    out = []
    for c in chunks:
        done = None
        for attempt in range(4):
            for engine in (_gtx, _deep):
                try:
                    done = engine(c)
                    break
                except Exception as e:
                    print(f"  ! translate chunk ({engine.__name__}) attempt {attempt + 1}: {e}")
            if done:
                break
            time.sleep(5 * (attempt + 1))
        if not done:
            return None
        out.append(done)
        time.sleep(1.5)
    return "\n".join(out)


# ───────────────────────────── Script ───────────────────────────────

BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")


def build_script(bundle, lang, with_summary):
    """bundle = [(source_key, items)] → (spoken_text, printable_text)"""
    now = datetime.now()
    lines = []
    if lang == "bn":
        lines.append(f"আজকের শীর্ষ সংবাদ। {now.strftime('%d/%m/%Y').translate(BN_DIGITS)}।")
    else:
        lines.append(f"Here are today's top headlines, {now.strftime('%A, %d %B')}.")

    for key, items in bundle:
        if not items:
            continue
        src = SOURCES[key]
        lines.append(f"{src['name_bn']} থেকে।" if lang == "bn" else f"From {src['name']}.")
        for n, it in enumerate(items, 1):
            num = str(n).translate(BN_DIGITS) if lang == "bn" else str(n)
            body = it["title"].rstrip(".।") + ("।" if lang == "bn" else ".")
            if with_summary and it["summary"]:
                body += " " + it["summary"]
            lines.append(f"{num}. {body}")

    lines.append("সংবাদ শেষ।" if lang == "bn" else "That's all for now.")
    return "\n".join(lines)


# ─────────────────────────────── Speech ─────────────────────────────

async def _edge_tts(text, voice, path):
    import edge_tts
    await edge_tts.Communicate(text, voice, rate="-5%").save(path)


def synthesize(text, lang, path):
    try:
        asyncio.run(_edge_tts(text, VOICES[lang], path))
        return "edge-tts"
    except ImportError:
        pass
    except Exception as e:
        print(f"  ! edge-tts failed ({e}); trying gTTS…")
    try:
        from gtts import gTTS
        gTTS(text, lang=lang).save(path)
        return "gTTS"
    except ImportError:
        sys.exit("No voice engine installed: pip install edge-tts  (or gTTS)")


def play(path):
    system = platform.system()
    if "com.termux" in os.environ.get("PREFIX", "") and shutil.which("termux-media-player"):
        subprocess.run(["termux-media-player", "play", path])
        return
    if system == "Windows":
        os.startfile(path)  # noqa: opens default media player
        return
    if system == "Darwin":
        subprocess.run(["afplay", path])
        return
    for player in (["mpv", "--no-video"], ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"],
                   ["mpg123", "-q"], ["xdg-open"]):
        if shutil.which(player[0]):
            subprocess.run(player + [path])
            return
    print(f"  (No audio player found — open {path} manually.)")


# ──────────────────────────────── Main ──────────────────────────────

def ask(prompt, options, default):
    ans = input(f"{prompt} [{'/'.join(options)}] (default {default}): ").strip().lower()
    return ans if ans in options else default


def main():
    p = argparse.ArgumentParser(description="Read TBS / Reuters headlines aloud.")
    p.add_argument("-s", "--source", choices=["tbs", "economy", "reuters", "all"])
    p.add_argument("-l", "--lang", choices=["en", "bn"])
    p.add_argument("-n", "--count", type=int, default=10, help="headlines per source")
    p.add_argument("--summary", action="store_true", help="also read the standfirst (TBS)")
    p.add_argument("--no-play", action="store_true", help="save the MP3 without playing")
    p.add_argument("-o", "--outdir", default="news_audio")
    a = p.parse_args()

    if not a.source:
        a.source = ask("Source", ["tbs", "economy", "reuters", "all"], "all")
    if not a.lang:
        a.lang = ask("Language", ["en", "bn"], "en")

    keys = {"all": ["tbs", "tbs_eco", "reuters"], "economy": ["tbs_eco"]}.get(a.source, [a.source])
    bundle = []
    for k in keys:
        print(f"→ Fetching {SOURCES[k]['name']}…")
        items = fetch(k, a.count)
        print(f"  {len(items)} headlines")
        bundle.append((k, items))

    if not any(items for _, items in bundle):
        sys.exit("Nothing fetched — check your internet connection.")

    if a.lang == "bn":
        print("→ Translating to Bangla…")
        for _, items in bundle:
            titles = translate_bn([i["title"] for i in items])
            sums = translate_bn([i["summary"] for i in items]) if a.summary else [""] * len(items)
            for i, t, s in zip(items, titles, sums):
                i["title"], i["summary"] = t, s

    script = build_script(bundle, a.lang, a.summary)
    print("\n" + "─" * 60 + "\n" + script + "\n" + "─" * 60 + "\n")

    os.makedirs(a.outdir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    base = os.path.join(a.outdir, f"headlines_{a.source}_{a.lang}_{stamp}")
    with open(base + ".txt", "w", encoding="utf-8") as f:
        f.write(script + "\n\nLinks:\n")
        for k, items in bundle:
            for it in items:
                f.write(f"[{SOURCES[k]['name']}] {it['link']}\n")

    print("→ Generating voice…")
    engine = synthesize(script, a.lang, base + ".mp3")
    print(f"  Saved {base}.mp3 ({engine})")
    if not a.no_play:
        print("→ Playing…")
        play(base + ".mp3")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
