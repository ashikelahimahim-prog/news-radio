#!/usr/bin/env python3
# NEWS RADIO VERSION 3 (11 Dec 2026)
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


BACKUP_DAYS = 7   # quiet sections: fall back to the newest stories of the past week, clearly dated


def collect(src, section, now):
    """Returns (stories, stale, n_candidates). Stories are newest / most prominent first.
    stale=True means nothing was published within the section's window, so the newest
    stories of the past week are used instead (each one shows its date in the app)."""
    cands = nr.candidates(src)
    print(f"  {len(cands)} candidates")
    limit = now - timedelta(hours=section["max_age"])
    oldest = now - timedelta(days=BACKUP_DAYS)
    want = max(section["stories"], HEADLINES)
    fresh, backup, tried = [], [], 0

    def read(c):
        if c.get("body") is not None:                 # API sources include the text
            return {"title": c["title"], "body": c["body"], "when": c["when"]}
        return nr.fetch_article(c["link"])

    for c in cands:
        if len(fresh) >= want or tried >= section["stories"] * 3 + 6:
            break
        if c["when"] and c["when"] < limit:            # known to be old from the feed: don't fetch yet
            if c["when"] >= oldest:
                backup.append((c, None))
            continue
        tried += 1
        a = read(c)
        when = a["when"] or c["when"]
        if when and when > now + timedelta(hours=2):   # wrong field / clock
            when = None
        title = a["title"] or c["title"]
        if not title:
            continue
        story = {"title": title, "link": c["link"], "body": a["body"], "when": when}
        if when and when < limit:
            print(f"  – older than {section['max_age']} h ({when:%d %b %H:%M}): {title[:60]}")
            if when >= oldest:
                backup.append((c, story))
            continue
        fresh.append(story)
        print(f"  ✓ {title[:70]}")

    if fresh or not backup:
        return fresh, False, len(cands)

    print(f"  nothing within {section['max_age']} h — using the newest stories of the past {BACKUP_DAYS} days")
    backup.sort(key=lambda b: (b[1] or {}).get("when") or b[0]["when"], reverse=True)
    out = []
    for c, story in backup[:section["stories"] + 3]:
        if story is None:
            a = read(c)
            story = {"title": a["title"] or c["title"], "link": c["link"], "body": a["body"],
                     "when": a["when"] or c["when"]}
        if story["title"] and story["when"] and story["when"] >= oldest:
            out.append(story)
            print(f"  ~ {story['when']:%d %b}: {story['title'][:60]}")
    return out, bool(out), len(cands)


def build(sid):
    section = nr.SECTIONS[sid]
    outlet = next(o for o in nr.OUTLETS if o["id"] == section["outlet"])
    now = datetime.now(nr.DHAKA)
    out = os.path.join("out", sid)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    print(f"== {sid}")

    if (section.get("en") or {}).get("guardian") and not os.environ.get("GUARDIAN_API_KEY", "").strip():
        print("Skipped: add a free Guardian API key as the GUARDIAN_API_KEY repository secret to enable this section.")
        return
    stories_by_lang, notes, stale, found = {}, {}, {}, 0
    for lang in ("en", "bn"):
        src = section.get(lang)
        if not src or src.get("translate"):
            continue
        print(f"-- {lang}")
        stories_by_lang[lang], stale[lang], n = collect(src, section, now)
        found += n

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
        stale["bn"] = stale.get("en", False)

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
        if stale.get(lang):
            langs[lang]["stale"] = True
        print(f"  {lang}: {len(full)} full stories, {len(heads)} headlines")

    if not found:
        sys.exit("The source returned no stories at all — it may have changed or blocked us. "
                 "Keeping the previous version.")

    print(f"  voicing {len(jobs)} new tracks (others reused)")
    nr.synthesize_many(jobs)
    with open(os.path.join(out, "feed.json"), "w", encoding="utf-8") as f:
        json.dump({"id": sid, "updated": now.isoformat(timespec="seconds"),
                   "max_age": section["max_age"], "langs": langs}, f, ensure_ascii=False)


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in nr.SECTIONS:
        sys.exit("Usage: python build_feed.py <" + "|".join(nr.SECTIONS) + ">")
    build(sys.argv[1])
