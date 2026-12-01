#!/usr/bin/env python3
"""Builds the listening page: site/index.html + site/en.mp3 + site/bn.mp3"""

import copy
import html
import os
from datetime import datetime, timedelta, timezone

import news_reader as nr

COUNT = int(os.environ.get("HEADLINES_PER_SOURCE", "8"))
OUT = "site"
DHAKA = timezone(timedelta(hours=6))


def esc(s):
    return html.escape(s or "", quote=True)


def main():
    os.makedirs(OUT, exist_ok=True)
    bundle_en = [(k, nr.fetch(k, COUNT)) for k in ("tbs", "reuters")]
    if not any(items for _, items in bundle_en):
        raise SystemExit("Nothing fetched")

    bundle_bn = copy.deepcopy(bundle_en)
    for _, items in bundle_bn:
        for i, t in zip(items, nr.translate_bn([i["title"] for i in items])):
            i["title"] = t

    for lang, bundle in (("en", bundle_en), ("bn", bundle_bn)):
        script = nr.build_script(bundle, lang, with_summary=False)
        nr.synthesize(script, lang, os.path.join(OUT, f"{lang}.mp3"))

    stamp = datetime.now(DHAKA)
    ver = stamp.strftime("%Y%m%d%H%M")
    updated = stamp.strftime("%a %d %b, %I:%M %p").replace(" 0", " ")

    def section(bundle, lang):
        out = []
        for k, items in bundle:
            if not items:
                continue
            name = nr.SOURCES[k]["name_bn" if lang == "bn" else "name"]
            lis = "".join(
                f'<li><a href="{esc(i["link"])}" rel="noopener">{esc(i["title"])}</a></li>'
                for i in items if i["link"].startswith("https://"))
            out.append(f'<h3>{esc(name)}</h3><ol>{lis}</ol>')
        return "".join(out)

    repo = os.environ.get("GITHUB_REPOSITORY", "")
    refresh = (f'<a class="refresh" href="https://github.com/{esc(repo)}/actions/workflows/news.yml">'
               f'Refresh now ↻</a>') if repo else ""

    page = TEMPLATE.format(
        updated=esc(updated), ver=ver, refresh=refresh,
        list_en=section(bundle_en, "en"), list_bn=section(bundle_bn, "bn"))
    with open(os.path.join(OUT, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    print("Built", OUT)


TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Cache-Control" content="no-cache">
<title>News Radio</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Hind+Siliguri:wght@400;600&family=Instrument+Sans:wght@400;600;700&display=swap" rel="stylesheet">
<style>
:root{{--bg:#fff;--ink:#141414;--mute:#6b6b6b;--line:#e6e6e6;--acc:#d6001c;--card:#f5f5f3}}
@media(prefers-color-scheme:dark){{:root{{--bg:#111;--ink:#f2f2f2;--mute:#9a9a9a;--line:#2a2a2a;--acc:#ff4b5c;--card:#1b1b1b}}}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 'Instrument Sans','Hind Siliguri',system-ui,sans-serif}}
main{{max-width:640px;margin:0 auto;padding:28px 18px 60px}}
h1{{font-size:34px;line-height:1.05;margin:0 0 6px;letter-spacing:-.5px}}
.meta{{color:var(--mute);font-size:14px;display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}}
.refresh{{color:var(--acc);text-decoration:none;font-weight:600}}
.tabs{{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:22px 0 14px}}
.tabs button{{font:600 17px 'Instrument Sans','Hind Siliguri',sans-serif;padding:14px;border-radius:12px;border:1.5px solid var(--line);background:var(--card);color:var(--ink);cursor:pointer;min-height:52px}}
.tabs button[aria-pressed=true]{{background:var(--acc);border-color:var(--acc);color:#fff}}
.player{{background:var(--card);border-radius:18px;padding:22px 18px;display:flex;align-items:center;gap:16px}}
.play{{width:72px;height:72px;flex:none;border-radius:50%;border:0;background:var(--acc);color:#fff;cursor:pointer;display:grid;place-items:center}}
.play svg{{width:30px;height:30px}}
.ptxt{{flex:1}}.ptxt b{{display:block;font-size:18px}}
.bar{{height:6px;background:var(--line);border-radius:3px;margin-top:10px;overflow:hidden;cursor:pointer}}
.bar i{{display:block;height:100%;width:0;background:var(--acc)}}
.time{{font-size:13px;color:var(--mute);margin-top:6px;font-variant-numeric:tabular-nums}}
.speed{{margin-top:10px;display:flex;gap:6px}}
.speed button{{font-size:13px;padding:5px 10px;border-radius:20px;border:1px solid var(--line);background:none;color:var(--ink);cursor:pointer}}
.speed button[aria-pressed=true]{{border-color:var(--acc);color:var(--acc)}}
h3{{font-size:13px;text-transform:none;color:var(--acc);margin:28px 0 6px;font-weight:700}}
ol{{margin:0;padding-left:22px}}li{{padding:7px 0;border-bottom:1px solid var(--line)}}
li a{{color:var(--ink);text-decoration:none}}
.lang-bn{{font-family:'Hind Siliguri',sans-serif;font-size:17px}}
[hidden]{{display:none}}
</style></head><body><main>
<h1>News Radio</h1>
<div class="meta"><span>The Business Standard · Reuters — updated {updated}</span>{refresh}</div>

<div class="tabs">
 <button id="t-en" aria-pressed="true">English</button>
 <button id="t-bn" aria-pressed="false" class="lang-bn">বাংলা</button>
</div>

<div class="player">
 <button class="play" id="play" aria-label="Play"><svg viewBox="0 0 24 24" fill="currentColor" id="ico"><path d="M8 5v14l11-7z"/></svg></button>
 <div class="ptxt"><b id="ptitle">Today's headlines</b>
  <div class="bar" id="bar"><i id="fill"></i></div>
  <div class="time" id="time">0:00</div>
  <div class="speed" id="speed"><button data-r="1" aria-pressed="true">1×</button><button data-r="1.25" aria-pressed="false">1.25×</button><button data-r="1.5" aria-pressed="false">1.5×</button></div>
 </div>
</div>
<audio id="a" preload="metadata" src="en.mp3?v={ver}"></audio>

<section id="l-en">{list_en}</section>
<section id="l-bn" class="lang-bn" hidden>{list_bn}</section>
</main>
<script>
{{
const a=document.getElementById('a'),play=document.getElementById('play'),ico=document.getElementById('ico'),
fill=document.getElementById('fill'),time=document.getElementById('time'),bar=document.getElementById('bar'),
ptitle=document.getElementById('ptitle');
const P='<path d="M8 5v14l11-7z"/>',S='<path d="M6 5h4v14H6zM14 5h4v14h-4z"/>';
const fmt=s=>isFinite(s)?Math.floor(s/60)+':'+String(Math.floor(s%60)).padStart(2,'0'):'0:00';
let rate=1;
function setLang(l){{
 const was=!a.paused;a.pause();a.src=l+'.mp3?v={ver}';a.playbackRate=rate;
 document.getElementById('t-en').setAttribute('aria-pressed',l==='en');
 document.getElementById('t-bn').setAttribute('aria-pressed',l==='bn');
 document.getElementById('l-en').hidden=l!=='en';document.getElementById('l-bn').hidden=l!=='bn';
 ptitle.textContent=l==='bn'?'আজকের শীর্ষ সংবাদ':"Today's headlines";
 ptitle.className=l==='bn'?'lang-bn':'';
 try{{localStorage.setItem('lang',l)}}catch(e){{}}
 if(was)a.play();
}}
document.getElementById('t-en').onclick=()=>setLang('en');
document.getElementById('t-bn').onclick=()=>setLang('bn');
play.onclick=()=>a.paused?a.play():a.pause();
a.onplay=()=>{{ico.innerHTML=S;play.setAttribute('aria-label','Pause')}};
a.onpause=a.onended=()=>{{ico.innerHTML=P;play.setAttribute('aria-label','Play')}};
a.ontimeupdate=()=>{{fill.style.width=(a.currentTime/a.duration*100||0)+'%';time.textContent=fmt(a.currentTime)+' / '+fmt(a.duration)}};
a.onloadedmetadata=a.ontimeupdate;
bar.onclick=e=>{{const r=bar.getBoundingClientRect();if(a.duration)a.currentTime=(e.clientX-r.left)/r.width*a.duration}};
document.getElementById('speed').onclick=e=>{{const b=e.target.closest('button');if(!b)return;rate=+b.dataset.r;a.playbackRate=rate;
 for(const x of document.querySelectorAll('#speed button'))x.setAttribute('aria-pressed',x===b)}};
let saved='en';try{{saved=localStorage.getItem('lang')||'en'}}catch(e){{}}
if(saved==='bn')setLang('bn');
}}
</script></body></html>
"""

if __name__ == "__main__":
    main()
