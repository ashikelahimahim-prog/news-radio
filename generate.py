#!/usr/bin/env python3
"""Builds the listening page:
   site/index.html + site/en/NN.mp3 + site/bn/NN.mp3
   Track 0 = headline briefing (TBS + Reuters); tracks 1..n = full TBS articles."""

import copy
import json
import os
from datetime import datetime, timedelta, timezone

import news_reader as nr

COUNT = int(os.environ.get("HEADLINES_PER_SOURCE", "8"))
ECO_COUNT = int(os.environ.get("ECONOMY_ARTICLES", "6"))
MAX_CHARS = int(os.environ.get("MAX_ARTICLE_CHARS", "7000"))
OUT = "site"
DHAKA = timezone(timedelta(hours=6))


def minutes(text, lang):
    words = len(text.split())
    return max(1, round(words / (140 if lang == "en" else 110)))


def main():
    for lang in ("en", "bn"):
        os.makedirs(os.path.join(OUT, lang), exist_ok=True)

    # 1. Headlines
    bundle_en = [(k, nr.fetch(k, n)) for k, n in
                 (("tbs", COUNT), ("tbs_eco", ECO_COUNT), ("reuters", COUNT))]
    seen = set()
    for _, items in bundle_en:            # drop economy stories already in top news
        items[:] = [i for i in items if i["link"] not in seen and not seen.add(i["link"])]
    if not any(items for _, items in bundle_en):
        raise SystemExit("Nothing fetched")

    # 2. Full TBS articles (top news, then economy)
    articles = []
    for key, items in bundle_en:
        if not key.startswith("tbs"):
            continue
        for item in items:
            print("→ Article:", item["title"][:70])
            body = nr.fetch_article(item["link"], MAX_CHARS)
            if body:
                articles.append({"title": item["title"], "link": item["link"],
                                 "body": body, "src": key})
    print(f"  {len(articles)} full articles")

    # 3. Bangla versions
    bundle_bn = copy.deepcopy(bundle_en)
    for _, items in bundle_bn:
        for i, t in zip(items, nr.translate_bn([i["title"] for i in items])):
            i["title"] = t
    articles_bn = []
    bn_titles = nr.translate_bn([a["title"] for a in articles])
    for a, t in zip(articles, bn_titles):
        body = nr.translate_long_bn(a["body"])
        if body is None:
            print("  ! keeping English text for:", a["title"][:60])
            body = a["body"]
        articles_bn.append({"title": t, "link": a["link"], "body": body, "src": a["src"]})

    # 4. Audio + track lists
    tracks = {}
    for lang, bundle, arts in (("en", bundle_en, articles), ("bn", bundle_bn, articles_bn)):
        brief = nr.build_script(bundle, lang, with_summary=False)
        lst = [{"t": "আজকের শিরোনাম" if lang == "bn" else "Headline briefing",
                "s": "TBS · Reuters", "g": "brief", "f": f"{lang}/00.mp3", "m": minutes(brief, lang), "u": ""}]
        nr.synthesize(brief, lang, os.path.join(OUT, lang, "00.mp3"))
        for n, a in enumerate(arts, 1):
            text = a["title"].rstrip(".।") + ("।\n" if lang == "bn" else ".\n") + a["body"]
            f = f"{lang}/{n:02d}.mp3"
            print(f"→ Voice {lang} {n}/{len(arts)}")
            nr.synthesize(text, lang, os.path.join(OUT, f))
            lst.append({"t": a["title"], "s": nr.SOURCES[a["src"]]["name_bn" if lang == "bn" else "name"],
                        "g": a["src"],
                        "f": f, "m": minutes(text, lang), "u": a["link"]})
        tracks[lang] = lst

    stamp = datetime.now(DHAKA)
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    data = {
        "ver": stamp.strftime("%Y%m%d%H%M"),
        "updated": stamp.strftime("%a %d %b, %I:%M %p").replace(" 0", " "),
        "repo": repo,
        "reuters": [{"t": i["title"], "u": i["link"]} for k, items in bundle_en
                    if k == "reuters" for i in items],
        "tracks": tracks,
    }
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    with open(os.path.join(OUT, "index.html"), "w", encoding="utf-8") as f:
        f.write(TEMPLATE.replace("__DATA__", blob))
    print("Built", OUT)


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#d6001c">
<title>News Radio</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Hind+Siliguri:wght@400;600&family=Instrument+Sans:wght@400;600;700&display=swap" rel="stylesheet">
<style>
:root{--bg:#fff;--ink:#141414;--mute:#6b6b6b;--line:#e6e6e6;--acc:#d6001c;--card:#f5f5f3}
@media(prefers-color-scheme:dark){:root{--bg:#111;--ink:#f2f2f2;--mute:#9a9a9a;--line:#2a2a2a;--acc:#ff4b5c;--card:#1b1b1b}}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 'Instrument Sans','Hind Siliguri',system-ui,sans-serif}
main{max-width:640px;margin:0 auto;padding:24px 16px 140px}
h1{font-size:32px;line-height:1.05;margin:0 0 6px}
.meta{color:var(--mute);font-size:14px;display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}
.meta a{color:var(--acc);text-decoration:none;font-weight:600}
.tabs{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin:18px 0}
.tabs button{font:600 17px 'Instrument Sans','Hind Siliguri',sans-serif;padding:13px;border-radius:12px;border:1.5px solid var(--line);background:var(--card);color:var(--ink);min-height:50px}
.tabs button[aria-pressed=true]{background:var(--acc);border-color:var(--acc);color:#fff}
.all{width:100%;padding:15px;border:0;border-radius:12px;background:var(--ink);color:var(--bg);font:600 17px 'Instrument Sans','Hind Siliguri',sans-serif;margin-bottom:10px}
ol{list-style:none;margin:0;padding:0}
.tr{display:flex;gap:12px;align-items:flex-start;padding:13px 4px;border-bottom:1px solid var(--line);cursor:pointer}
.tr .n{flex:none;width:34px;height:34px;border-radius:50%;background:var(--card);display:grid;place-items:center;font-size:13px;font-weight:700;color:var(--mute)}
.tr.on .n{background:var(--acc);color:#fff}
.tr .x{flex:1}.tr b{display:block;font-weight:600;line-height:1.35}
.tr.on b{color:var(--acc)}
.tr small{color:var(--mute);font-size:13px}
.tr small a{color:var(--mute)}
h3{font-size:14px;color:var(--acc);margin:30px 0 4px}
.rt li{padding:9px 0;border-bottom:1px solid var(--line);font-size:15px}
.rt a{color:var(--ink);text-decoration:none}
.bn{font-family:'Hind Siliguri',sans-serif}
.dock{position:fixed;left:0;right:0;bottom:0;background:var(--card);border-top:1px solid var(--line);padding:10px 16px calc(10px + env(safe-area-inset-bottom))}
.dock .in{max-width:640px;margin:0 auto}
.now{font-weight:600;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bar{height:6px;background:var(--line);border-radius:3px;margin:8px 0 4px;overflow:hidden}
.bar i{display:block;height:100%;width:0;background:var(--acc)}
.ctl{display:flex;align-items:center;justify-content:space-between;gap:8px}
.ctl .time{font-size:12px;color:var(--mute);font-variant-numeric:tabular-nums;width:86px}
.btns{display:flex;gap:10px;align-items:center}
.btns button{border:0;background:none;color:var(--ink);width:44px;height:44px;display:grid;place-items:center;border-radius:50%}
.btns .pp{background:var(--acc);color:#fff;width:54px;height:54px}
svg{width:24px;height:24px;fill:currentColor}
.rate{border:1px solid var(--line);background:none;color:var(--ink);border-radius:16px;padding:5px 10px;font-size:13px;width:86px}
.gh{font-size:14px;color:var(--acc);margin:26px 0 2px;font-weight:700}
.st{margin-top:10px;padding:10px 12px;border-radius:10px;background:var(--card);font-size:14px}
.st a{color:var(--acc)}
.sheet{margin-top:12px;padding:16px;border-radius:14px;background:var(--card);font-size:14px}
.sheet ol{list-style:decimal;padding-left:20px;margin:8px 0}.sheet li{padding:2px 0}
.sheet a{color:var(--acc)}
.sheet input{width:100%;font-size:16px;padding:11px;border-radius:10px;border:1px solid var(--line);background:var(--bg);color:var(--ink);margin:8px 0}
.sheet .row{display:flex;gap:8px}.sheet button{flex:1;padding:11px;border-radius:10px;border:0;font:600 15px 'Instrument Sans',sans-serif}
#save{background:var(--acc);color:#fff}#cancel{background:var(--line);color:var(--ink)}
[hidden]{display:none}
</style></head><body><main>
<h1>News Radio</h1>
<div class="meta"><span id="upd"></span><a id="ref" href="#">Refresh now ↻</a></div>
<div class="st" id="st" hidden></div>
<div class="sheet" id="sheet" hidden>
 <b>One-time setup for Refresh</b>
 <ol>
  <li>Open <a id="tklink" href="https://github.com/settings/personal-access-tokens/new" rel="noopener">GitHub → new fine-grained token</a></li>
  <li>Name: <i>news-radio</i>. Expiration: 1 year</li>
  <li>Repository access: <b>Only select repositories</b> → news-radio</li>
  <li>Permissions → Repository → <b>Actions: Read and write</b></li>
  <li>Generate token, copy it, paste below</li>
 </ol>
 <input id="tok" type="password" autocomplete="off" placeholder="github_pat_…">
 <div class="row"><button id="cancel">Cancel</button><button id="save">Save &amp; refresh</button></div>
 <small>Saved only in this phone's browser.</small>
</div>
<div class="tabs"><button id="t-en">English</button><button id="t-bn" class="bn">বাংলা</button></div>
<button class="all" id="all">▶ Play all</button>
<ol id="list"></ol>
<h3 id="rh">Reuters headlines</h3><ol class="rt" id="rt"></ol>
</main>
<div class="dock"><div class="in">
 <div class="now" id="now">Tap a story to start</div>
 <div class="bar" id="bar"><i id="fill"></i></div>
 <div class="ctl">
  <span class="time" id="time">0:00</span>
  <div class="btns">
   <button id="prev" aria-label="Previous"><svg viewBox="0 0 24 24"><path d="M6 6h2v12H6zm3.5 6 8.5 6V6z"/></svg></button>
   <button id="pp" class="pp" aria-label="Play"><svg viewBox="0 0 24 24" id="ico"><path d="M8 5v14l11-7z"/></svg></button>
   <button id="next" aria-label="Next"><svg viewBox="0 0 24 24"><path d="M6 18l8.5-6L6 6zM16 6h2v12h-2z"/></svg></button>
  </div>
  <button class="rate" id="rate">1×</button>
 </div>
</div></div>
<audio id="a" preload="none"></audio>
<script>
{
const D=__DATA__;
const $=id=>document.getElementById(id),a=$('a');
const P='<path d="M8 5v14l11-7z"/>',S='<path d="M6 5h4v14H6zM14 5h4v14h-4z"/>';
const RATES=[1,1.25,1.5,0.9];let ri=0;
let lang='en',cur=-1;
try{lang=localStorage.getItem('lang')||'en'}catch(e){}
$('upd').textContent='TBS · Reuters — updated '+D.updated;
if(!D.repo)$('ref').hidden=true;
let tok='';try{tok=localStorage.getItem('ghtok')||''}catch(e){}
const API='https://api.github.com/repos/'+D.repo+'/actions';
const H=()=>({Authorization:'Bearer '+tok,Accept:'application/vnd.github+json'});
function status(msg,link){const st=$('st');st.hidden=false;st.textContent=msg;
 if(link){st.append(' ');const l=document.createElement('a');l.href='https://github.com/'+D.repo+'/actions';l.rel='noopener';l.textContent='Open Actions';st.append(l)}}
$('ref').onclick=e=>{e.preventDefault();if(!tok){$('sheet').hidden=false;$('tok').focus();return}dispatch()};
$('cancel').onclick=()=>{$('sheet').hidden=true};
$('save').onclick=()=>{tok=$('tok').value.trim();if(!tok)return;try{localStorage.setItem('ghtok',tok)}catch(e){}$('sheet').hidden=true;dispatch()};
let busy=false;
async function dispatch(){
 if(busy)return;busy=true;status('Starting update…');
 const t0=Date.now()-60000;
 try{
  const r=await fetch(API+'/workflows/news.yml/dispatches',{method:'POST',headers:H(),body:JSON.stringify({ref:'main'})});
  if([401,403,404].includes(r.status)){busy=false;tok='';try{localStorage.removeItem('ghtok')}catch(e){}
   status('Token not accepted ('+r.status+'). Please set it up again.');$('sheet').hidden=false;return}
  if(!r.ok){busy=false;status('Could not start the update ('+r.status+').',true);return}
 }catch(e){busy=false;status('No connection — try again.');return}
 poll(t0,Date.now());
}
async function poll(t0,start){
 const mins=Math.floor((Date.now()-start)/60000);
 try{
  const r=await fetch(API+'/runs?event=workflow_dispatch&per_page=5',{headers:H(),cache:'no-store'});
  const j=await r.json();
  const run=(j.workflow_runs||[]).find(x=>Date.parse(x.created_at)>=t0);
  if(run&&run.status==='completed'){
   busy=false;
   if(run.conclusion==='success'){status('New news is ready — reloading…');setTimeout(()=>location.replace(location.pathname+'?r='+Date.now()),20000)}
   else status('The update failed.',true);
   return;
  }
  status('Updating… '+mins+' min so far (usually 5–10). You can keep listening.');
 }catch(e){status('Updating… (checking again shortly)')}
 if(Date.now()-start>25*60000){busy=false;status('Taking unusually long.',true);return}
 setTimeout(()=>poll(t0,start),20000);
}
const fmt=s=>isFinite(s)?Math.floor(s/60)+':'+String(Math.floor(s%60)).padStart(2,'0'):'0:00';
const T=()=>D.tracks[lang]||[];
function li(text,cls){const e=document.createElement(cls||'span');e.textContent=text;return e}
function render(){
 $('t-en').setAttribute('aria-pressed',lang==='en');$('t-bn').setAttribute('aria-pressed',lang==='bn');
 document.body.classList.toggle('bn',lang==='bn');
 $('all').textContent=lang==='bn'?'▶ সব শুনুন':'▶ Play all';
 const ol=$('list');ol.textContent='';
 T().forEach((t,i)=>{
  const G={tbs:lang==='bn'?'শীর্ষ সংবাদ':'Top news',tbs_eco:lang==='bn'?'অর্থনীতি':'Economy'};
  if(G[t.g]&&(i===0||T()[i-1].g!==t.g)){const h=document.createElement('li');h.className='gh';h.textContent=G[t.g];ol.appendChild(h)}
  const r=document.createElement('li');r.className='tr'+(i===cur?' on':'');
  r.appendChild(li(i===0?'★':String(i),'span')).className='n';
  const x=document.createElement('div');x.className='x';x.appendChild(li(t.t,'b'));
  const sm=document.createElement('small');sm.textContent=t.s+' · ~'+t.m+(lang==='bn'?' মিনিট':' min');
  if(t.u&&t.u.startsWith('https://')){sm.append(' · ');const l=document.createElement('a');l.href=t.u;l.rel='noopener';l.textContent=lang==='bn'?'পড়ুন':'read';l.onclick=e=>e.stopPropagation();sm.append(l)}
  x.appendChild(sm);r.appendChild(x);r.onclick=()=>play(i);ol.appendChild(r);
 });
 const rt=$('rt');rt.textContent='';
 D.reuters.forEach(r=>{const e=document.createElement('li');if(r.u.startsWith('https://')){const l=document.createElement('a');l.href=r.u;l.rel='noopener';l.textContent=r.t;e.appendChild(l)}else e.textContent=r.t;rt.appendChild(e)});
 $('rh').textContent=lang==='bn'?'রয়টার্স শিরোনাম (ইংরেজি)':'Reuters headlines';
}
function play(i){
 const t=T()[i];if(!t)return;cur=i;
 a.src=t.f+'?v='+D.ver;a.playbackRate=RATES[ri];a.play().catch(()=>{});
 $('now').textContent=t.t;render();
 if('mediaSession'in navigator){navigator.mediaSession.metadata=new MediaMetadata({title:t.t,artist:t.s,album:'News Radio'})}
}
function setLang(l){
 if(l===lang)return;lang=l;try{localStorage.setItem('lang',l)}catch(e){}
 const was=!a.paused&&cur>=0;render();if(was)play(Math.min(cur,T().length-1));else{cur=-1;a.removeAttribute('src');$('now').textContent=l==='bn'?'শুনতে একটি খবর বাছুন':'Tap a story to start';render()}
}
$('t-en').onclick=()=>setLang('en');$('t-bn').onclick=()=>setLang('bn');
$('all').onclick=()=>play(0);
$('pp').onclick=()=>{if(cur<0)return play(0);a.paused?a.play():a.pause()};
$('next').onclick=()=>play(cur+1);$('prev').onclick=()=>a.currentTime>5?a.currentTime=0:play(Math.max(0,cur-1));
$('rate').onclick=()=>{ri=(ri+1)%RATES.length;a.playbackRate=RATES[ri];$('rate').textContent=RATES[ri]+'×'};
a.onplay=()=>{$('ico').innerHTML=S};a.onpause=()=>{$('ico').innerHTML=P};
a.onended=()=>{if(cur+1<T().length)play(cur+1);else $('ico').innerHTML=P};
a.ontimeupdate=()=>{$('fill').style.width=(a.currentTime/a.duration*100||0)+'%';$('time').textContent=fmt(a.currentTime)+' / '+fmt(a.duration)};
$('bar').onclick=e=>{const r=$('bar').getBoundingClientRect();if(a.duration)a.currentTime=(e.clientX-r.left)/r.width*a.duration};
if('mediaSession'in navigator){
 navigator.mediaSession.setActionHandler('nexttrack',()=>play(cur+1));
 navigator.mediaSession.setActionHandler('previoustrack',()=>play(Math.max(0,cur-1)));
}
render();
}
</script></body></html>
"""

if __name__ == "__main__":
    main()
