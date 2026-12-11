#!/usr/bin/env python3
"""Build one section in both languages:  python build_feed.py <section-id>
Writes out/<id>/feed.json and only the audio that is new: out/<id>/audio/<lang>/<key>.mp3"""

import json
import os
import shutil
import sys
from datetime import datetime, timedelta

import news_reader as nr

HEADLINES = 8
BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")


def minutes(text, lang):
    return max(1, round(len(text.split()) / (140 if lang == "en" else 110)))


def briefing(titles, lang, outlet, section, has_stories):
    if lang == "bn":
        lines = [f"{outlet['name_bn']}, {section['name_bn']}। সর্বশেষ শিরোনাম।"]
        lines += [f"{str(n).translate(BN_DIGITS)}. {t.rstrip('.।')}।" for n, t in enumerate(titles, 1)]
        lines.append("এরপর বিস্তারিত খবর।" if has_stories else "শিরোনাম শেষ।")
    else:
        lines = [f"{outlet['name']}, {section['name']}. Here are the latest headlines."]
        lines += [f"{n}. {t.rstrip('.।')}." for n, t in enumerate(titles, 1)]
        lines.append("Full stories follow." if has_stories else "That's all for now.")
    return "\n".join(lines)


def collect(src, section, now):
    """Fresh stories from one edition: [{'title','link','body','when'}], newest/most prominent first."""
    cands = nr.candidates(src)
    print(f"  {len(cands)} candidates")
    limit = now - timedelta(hours=section["max_age"])
    fresh, tried = [], 0
    for c in cands:
        if len(fresh) >= max(section["stories"], HEADLINES) or tried >= section["stories"] * 3 + 6:
            break
        if c["when"] and c["when"] < limit:          # known to be old: skip without fetching
            continue
        tried += 1
        a = nr.fetch_article(c["link"])
        when = a["when"] or c["when"]
        if when and when < limit:
            print(f"  – old ({when:%d %b %H:%M}): {(a['title'] or c['title'])[:60]}")
            continue
        if when and when > now + timedelta(hours=2):   # bad clock / wrong field
            when = None
        title = a["title"] or c["title"]
        if not title:
            continue
        fresh.append({"title": title, "link": c["link"], "body": a["body"], "when": when})
        print(f"  ✓ {title[:70]}")
    return fresh


def build(sid):
    section = nr.SECTIONS[sid]
    outlet = next(o for o in nr.OUTLETS if o["id"] == section["outlet"])
    now = datetime.now(nr.DHAKA)
    out = os.path.join("out", sid)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    print(f"== {sid}")

    stories_by_lang, notes = {}, {}
    for lang in ("en", "bn"):
        src = section.get(lang)
        if not src or src.get("translate"):
            continue
        print(f"-- {lang}")
        stories_by_lang[lang] = collect(src, section, now)

    # International outlets: Bangla is machine-translated from the English edition
    bn = section.get("bn") or {}
    if bn.get("translate") and stories_by_lang.get("en"):
        print("-- bn (machine translated)")
        tr = []
        for s in stories_by_lang["en"]:
            t = nr.translate_long(s["title"])
            b = nr.translate_long(s["body"]) if s["body"] else ""
            if t and b is not None:
                tr.append(dict(s, title=t, body=b))
        stories_by_lang["bn"] = tr
        notes["bn"] = "mt"

    langs, jobs = {}, []
    for lang in ("en", "bn"):
        if lang not in stories_by_lang:
            langs[lang] = None                         # edition has no such section
            continue
        fresh = stories_by_lang[lang]
        full = [s for s in fresh if len(s["body"]) >= 400][:section["stories"]]
        heads = [s["title"] for s in fresh[:HEADLINES]]
        items = []
        if heads:
            brief = briefing(heads, lang, outlet, section, bool(full))
            items.append({"k": "brief", "t": "", "text": brief})
        for s in full:
            spoken = s["title"].rstrip(".।") + ("।\n" if lang == "bn" else ".\n") + s["body"]
            items.append({"k": "story", "t": s["title"], "u": s["link"], "text": spoken,
                          "p": s["when"].isoformat(timespec="minutes") if s["when"] else ""})
        for it in items:
            text = it.pop("text")
            rel = f"audio/{lang}/{nr.audio_key(text, lang)}.mp3"
            it["f"], it["m"] = rel, minutes(text, lang)
            if not nr.already_published(rel):
                os.makedirs(os.path.join(out, "audio", lang), exist_ok=True)
                jobs.append((text, lang, os.path.join(out, rel)))
        langs[lang] = {"items": items}
        if lang in notes:
            langs[lang]["note"] = notes[lang]
        print(f"  {lang}: {len(full)} full stories, {len(heads)} headlines")

    if not any(v and v["items"] for v in langs.values()):
        sys.exit("Nothing fresh in either edition — keeping the previous version.")

    print(f"  voicing {len(jobs)} new tracks (others reused)")
    nr.synthesize_many(jobs)
    with open(os.path.join(out, "feed.json"), "w", encoding="utf-8") as f:
        json.dump({"id": sid, "updated": now.isoformat(timespec="seconds"),
                   "max_age": section["max_age"], "langs": langs}, f, ensure_ascii=False)


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in nr.SECTIONS:
        sys.exit("Usage: python build_feed.py <" + "|".join(nr.SECTIONS) + ">")
    build(sys.argv[1])
