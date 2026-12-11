#!/usr/bin/env python3
# NEWS RADIO VERSION 3 (11 Dec 2026)
"""Merge freshly built sections into the site and write catalog.json.
    python publish.py <downloaded-artifacts-dir> <site-dir>      (run from the repo folder)"""

import glob
import json
import os
import shutil
import sys

import news_reader as nr


def main(dl, site):
    os.makedirs(os.path.join(site, "feeds"), exist_ok=True)
    # Remove the old layout (one folder per feed) — everything now lives in feeds/ and audio/
    for name in os.listdir(site):
        p = os.path.join(site, name)
        if os.path.isdir(p) and name not in ("feeds", "audio", ".git"):
            shutil.rmtree(p)
        elif name.endswith(".json") and name != "catalog.json":
            os.remove(p)

    for d in sorted(glob.glob(os.path.join(dl, "feed-*"))):
        sid = os.path.basename(d)[5:]
        fj = os.path.join(d, "feed.json")
        if not os.path.exists(fj):
            continue
        shutil.copy(fj, os.path.join(site, "feeds", f"{sid}.json"))
        for f in glob.glob(os.path.join(d, "audio", "*", "*.mp3")):
            dest = os.path.join(site, "audio", os.path.basename(os.path.dirname(f)), os.path.basename(f))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy(f, dest)
        print("updated", sid)

    feeds, used = {}, set()
    for fj in glob.glob(os.path.join(site, "feeds", "*.json")):
        sid = os.path.basename(fj)[:-5]
        if sid not in nr.SECTIONS:
            os.remove(fj)                                  # section was removed
            continue
        with open(fj, encoding="utf-8") as f:
            feeds[sid] = json.load(f)
        for lang in (feeds[sid].get("langs") or {}).values():
            for it in (lang or {}).get("items", []):
                used.add(it["f"])
    removed = 0
    for f in glob.glob(os.path.join(site, "audio", "*", "*.mp3")):
        if os.path.relpath(f, site).replace(os.sep, "/") not in used:
            os.remove(f)
            removed += 1
    print(f"audio files in use: {len(used)}, removed {removed}")

    groups = []
    for gid, gname, gname_bn in nr.GROUPS:
        outlets = []
        for o in nr.OUTLETS:
            if o["group"] != gid:
                continue
            secs = []
            for s in o["sections"]:
                fd = feeds.get(s["id"], {})
                langs = {}
                for lang in ("en", "bn"):
                    if not s.get(lang):
                        langs[lang] = None
                        continue
                    l = (fd.get("langs") or {}).get(lang)
                    langs[lang] = {"n": len([i for i in (l or {}).get("items", []) if i["k"] == "story"]),
                                   "h": bool(l and l.get("items")), "s": bool(l and l.get("stale"))}
                secs.append({"id": s["id"], "name": s["name"], "name_bn": s["name_bn"],
                             "parent": s["parent"], "updated": fd.get("updated"), "langs": langs})
            outlets.append({"id": o["id"], "name": o["name"], "name_bn": o["name_bn"], "sections": secs})
        groups.append({"id": gid, "name": gname, "name_bn": gname_bn, "outlets": outlets})
    relay = open("relay.txt", encoding="utf-8").read().strip() if os.path.exists("relay.txt") else ""
    with open(os.path.join(site, "catalog.json"), "w", encoding="utf-8") as f:
        json.dump({"groups": groups, "relay": relay}, f, ensure_ascii=False)
    shutil.copy("index.html", os.path.join(site, "index.html"))
    open(os.path.join(site, ".nojekyll"), "w").close()
    print("catalog.json written")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
