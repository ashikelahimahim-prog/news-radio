#!/usr/bin/env python3
"""Build one feed:  python build_feed.py <feed-id>
Writes out/<feed-id>/feed.json + en/NN.mp3 + bn/NN.mp3
Track 00 = headline briefing, 01.. = full stories."""

import json
import os
import shutil
import sys
from datetime import datetime

import news_reader as nr

STORIES = int(os.environ.get("STORIES_PER_FEED", "5"))
HEADLINES = int(os.environ.get("HEADLINES_PER_FEED", "8"))
MAX_CHARS = int(os.environ.get("MAX_ARTICLE_CHARS", "6000"))
BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")


def minutes(text, lang):
    return max(1, round(len(text.split()) / (140 if lang == "en" else 110)))


def names(cfg):
    o = next(x for x in nr.OUTLETS if x[1] == cfg["outlet"])
    s = nr.SECTIONS[cfg["section"]]
    return {"en": (o[2], s[0]), "bn": (o[3], s[1])}


def briefing(titles, lang, nm, has_stories):
    outlet, section = nm[lang]
    if lang == "bn":
        lines = [f"{outlet}, {section}। সর্বশেষ শিরোনাম।"]
        lines += [f"{str(n).translate(BN_DIGITS)}. {t.rstrip('.।')}।" for n, t in enumerate(titles, 1)]
        lines.append("এরপর বিস্তারিত খবর।" if has_stories else "শিরোনাম শেষ।")
    else:
        lines = [f"{outlet}, {section}. Here are the latest headlines."]
        lines += [f"{n}. {t.rstrip('.।')}." for n, t in enumerate(titles, 1)]
        lines.append("Full stories follow." if has_stories else "That's all for now.")
    return "\n".join(lines)


def build(feed_id):
    cfg = nr.FEEDS[feed_id]
    L = cfg["lang"]
    O = "en" if L == "bn" else "bn"
    nm = names(cfg)
    print(f"== {feed_id} ({L})")

    cands = nr.fetch_items(cfg)
    print(f"  {len(cands)} candidates")
    if not cands:
        sys.exit("Nothing fetched — keeping the previous version of this feed.")

    stories, tried = [], 0
    for c in cands:
        if len(stories) >= STORIES or tried >= STORIES * 3:
            break
        tried += 1
        a = nr.fetch_article(c["link"], MAX_CHARS)
        c["title"] = c["title"] or a["title"]
        if c["title"] and len(a["body"]) >= 400:
            stories.append({"title": c["title"], "link": c["link"], "body": a["body"]})
            print(f"  ✓ {c['title'][:70]}")
    heads = [c for c in cands[:max(tried, HEADLINES)] if c["title"]][:HEADLINES]
    if not heads:
        sys.exit("No headlines — keeping the previous version of this feed.")

    # Text in both languages
    text = {L: {"heads": [h["title"] for h in heads],
                "titles": [s["title"] for s in stories],
                "bodies": [s["body"] for s in stories]}}
    print(f"  translating {L}→{O}")
    tr_bodies, fallback = [], []
    for b in text[L]["bodies"]:
        t = nr.translate_long(b, L, O)
        fallback.append(t is None)
        tr_bodies.append(t if t is not None else b)
    text[O] = {"heads": nr.translate_lines(text[L]["heads"], L, O),
               "titles": nr.translate_lines(text[L]["titles"], L, O),
               "bodies": tr_bodies}

    out = os.path.join("out", feed_id)
    shutil.rmtree(out, ignore_errors=True)
    jobs, tracks = [], {}
    for lang in ("en", "bn"):
        os.makedirs(os.path.join(out, lang), exist_ok=True)
        tx = text[lang]
        brief = briefing(tx["heads"], lang, nm, bool(stories))
        jobs.append((brief, lang, os.path.join(out, lang, "00.mp3")))
        lst = [{"t": "Headline briefing" if lang == "en" else "শিরোনাম সংক্ষেপ", "k": "brief",
                "f": f"{lang}/00.mp3", "m": minutes(brief, lang), "u": ""}]
        for n, (title, body, s) in enumerate(zip(tx["titles"], tx["bodies"], stories), 1):
            spoken = title.rstrip(".।") + ("।\n" if lang == "bn" else ".\n") + body
            f = f"{lang}/{n:02d}.mp3"
            jobs.append((spoken, lang, os.path.join(out, f)))
            item = {"t": title, "k": "story", "f": f, "m": minutes(spoken, lang), "u": s["link"]}
            if lang == O and fallback[n - 1]:
                item["x"] = 1          # translation unavailable; read in original language
            lst.append(item)
        tracks[lang] = lst

    print(f"  voicing {len(jobs)} tracks")
    nr.synthesize_many(jobs)

    now = datetime.now(nr.DHAKA)
    with open(os.path.join(out, "feed.json"), "w", encoding="utf-8") as f:
        json.dump({"id": feed_id, "updated": now.isoformat(timespec="seconds"),
                   "ver": now.strftime("%Y%m%d%H%M%S"), "tracks": tracks},
                  f, ensure_ascii=False)
    print(f"  done: {len(stories)} stories, {len(heads)} headlines")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in nr.FEEDS:
        sys.exit("Usage: python build_feed.py <" + "|".join(nr.FEEDS) + ">")
    build(sys.argv[1])
