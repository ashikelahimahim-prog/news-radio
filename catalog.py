#!/usr/bin/env python3
"""python catalog.py <site-dir>  →  writes <site-dir>/catalog.json for the front page."""

import json
import os
import sys

import news_reader as nr


def main(site):
    groups = []
    for gid, gname, gname_bn in nr.GROUPS:
        outlets = []
        for g, oid, oname, oname_bn in nr.OUTLETS:
            if g != gid:
                continue
            feeds = []
            for fid, cfg in nr.FEEDS.items():
                if cfg["outlet"] != oid:
                    continue
                upd, n = None, 0
                try:
                    with open(os.path.join(site, fid, "feed.json"), encoding="utf-8") as f:
                        d = json.load(f)
                    upd, n = d.get("updated"), len(d["tracks"]["en"]) - 1
                except Exception:
                    pass
                s = nr.SECTIONS[cfg["section"]]
                feeds.append({"id": fid, "section": s[0], "section_bn": s[1],
                              "updated": upd, "stories": n})
            outlets.append({"id": oid, "name": oname, "name_bn": oname_bn, "feeds": feeds})
        groups.append({"id": gid, "name": gname, "name_bn": gname_bn, "outlets": outlets})
    relay = ""
    if os.path.exists("relay.txt"):          # Cloudflare Worker URL for public Refresh
        relay = open("relay.txt", encoding="utf-8").read().strip()
    with open(os.path.join(site, "catalog.json"), "w", encoding="utf-8") as f:
        json.dump({"groups": groups, "relay": relay}, f, ensure_ascii=False)
    print("catalog.json written")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "site")
