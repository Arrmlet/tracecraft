"""Local-only assets for the private library. No external resources or browser storage."""

HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Tracecraft · Personal library</title>
<link rel="stylesheet" href="/style.css">
<script src="/app.js" defer></script>
</head>
<body>
<header>
  <div class="shell">
    <div class="brand"><svg viewBox="0 0 32 26" width="30" height="25" aria-hidden="true">
      <path d="M4 5h7l13 16h4M19 10l4-5h5M4 21h5l4-5" fill="none" stroke="currentColor" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>
      <circle cx="4" cy="5" r="3"/><circle cx="28" cy="21" r="3"/>
    </svg>Tracecraft</div>
    <nav aria-label="Personal library">
      <button data-tab="library" data-icon="library">Library</button>
      <button data-tab="decisions" data-icon="bookmark">Decisions</button>
      <button data-tab="import" data-icon="import">Import</button>
    </nav>
    <button id="privacy" data-icon="lock" class="quiet">On this device</button>
  </div>
</header>
<main class="shell">
  <div id="notice" role="status" hidden></div>
  <div id="problem" role="alert" hidden></div>
  <section id="import" hidden>
    <div class="title">
      <div><h1>Import conversations</h1><p id="summary" role="status">Checking known agent folders…</p></div>
      <button id="rescan" data-icon="refresh" aria-label="Refresh sources"><span>Refresh</span></button>
    </div>
    <div class="import-grid">
      <div class="sources">
        <div class="tools">
          <label class="query"><span data-glyph="search"></span>
            <input type="search" aria-label="Filter by agent, group or session ID" id="filter" placeholder="Filter sessions">
          </label>
          <select id="period" aria-label="Session date range">
            <option value="0">All dates</option>
            <option value="7">Last 7 days</option>
            <option value="30">Last 30 days</option>
            <option value="180">Last 180 days</option>
            <option value="365">Last year</option>
          </select>
        </div>
        <div class="labels"><span>Source</span><span>Sessions</span><span>Messages</span></div>
        <div id="tree"></div>
        <p id="hint" class="fine"></p>
      </div>
      <aside>
        <div class="selection">
          <div class="line"><h2>Your selection</h2><button class="link" id="clear" disabled>Clear</button></div>
          <div id="count" aria-live="polite"></div>
          <div id="messages" aria-live="polite" hidden></div>
          <p id="size"></p>
          <button class="link" id="measure" disabled>Count messages</button>
          <label class="option"><input type="checkbox" id="follow">
            <span>Keep selected sessions updated<small>Check for changes every minute while this tab is open.</small></span>
          </label>
          <button class="primary" id="submit" disabled>Import selected</button>
          <progress id="progress" hidden></progress>
          <button id="stop" hidden>Stop after this batch</button>
        </div>
        <div class="policy">
          <h3 data-glyph="lock">Private by default</h3>
          <p>Discovery checks session details only. Counting reads messages locally. Only imports are saved.</p>
          <button class="link" id="locations">Where Tracecraft looks</button>
        </div>
      </aside>
    </div>
  </section>
  <section id="library" hidden>
    <div class="title">
      <div><h1>Your library</h1><p id="stats"></p></div>
      <div class="tools"><button id="export" data-icon="export">Export Markdown</button>
        <button class="primary" id="add" data-icon="plus">Import</button></div>
    </div>
    <div class="line" id="following" hidden><span></span><button id="pause" class="link">Stop updates</button></div>
    <form class="tools" id="find">
      <label class="query"><span data-glyph="search"></span>
        <input id="term" type="search" aria-label="Search imported messages" placeholder="Search prompts and replies" maxlength="256">
      </label>
      <button>Search</button>
    </form>
    <div id="results"></div>
  </section>
  <section id="decisions" hidden>
    <div class="title"><div><h1>Saved decisions</h1><p>Check the original message before reusing a decision.</p></div></div>
    <div id="facts"></div>
  </section>
  <noscript>Enable JavaScript to choose sessions in your local library.</noscript>
</main>
<dialog id="panel" aria-labelledby="heading">
  <div class="line"><h2 id="heading"></h2><button class="quiet" id="close" aria-label="Close" data-icon="close"></button></div>
  <div id="content"></div>
  <p role="alert" id="error" hidden></p>
</dialog>
</body>
</html>"""

CSS = r"""
:root {
  color-scheme: light;
  --ink: #192629; --muted: #536568; --edge: #dce5e5; --soft: #f3f7f7;
  --active: #e4f0f0; --accent: #11676d; --hover:#0c5157; --alert: #923f1d;
  font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  color:var(--ink); background:white; font-variant-numeric:tabular-nums;
}
* { box-sizing:border-box; }
[hidden] { display:none !important; }
body, h1, h2, h3, p { margin:0; }
button, input, select, textarea { font:inherit; color:inherit; }
button, select, input[type=checkbox] { cursor:pointer; }
button, select, .query, input[type=text], textarea {
  border:1px solid #c9d5d6; border-radius:8px; background:white; min-height:38px;
}
button, select { padding:7px 13px; font-weight:500; flex-shrink:0; }
button, .brand, nav, .query, .tools, .line, .title, header .shell, h3, .option, .source-name, .data {
  display:flex; align-items:center; gap:9px;
}
button { justify-content:center; line-height:1.35; }
button:hover:enabled, select:hover:enabled { background:var(--soft); }
button:active:enabled { background:var(--active); }
button:disabled { color:var(--muted); cursor:default; }
button.primary { background:var(--accent); color:#fff; border-color:transparent; font-weight:600; }
button.primary:hover:enabled { background:var(--hover); }
button.primary:disabled { background:#dce7e7; color:#4e6062; }
.link, .quiet, nav button { border:0; background:none; }
.link { color:var(--accent); padding:0; min-height:26px; text-align:left; }
.link:hover:enabled { text-decoration:underline; text-underline-offset:3px; background:none; }
.quiet { color:var(--muted); padding:6px; }
input[type=checkbox] { margin:0; width:17px; height:17px; accent-color:var(--accent); flex-shrink:0; }
:focus-visible, .query:focus-within { outline:2px solid var(--accent); outline-offset:3px; }
.query { flex:1; padding:0 11px; min-width:0; gap:7px; }
.query input { width:100%; min-width:0; border:0; background:none; outline:none; height:36px; }
input::placeholder { color:#637478; opacity:1; }
svg { display:block; flex-shrink:0; }
.query span { color:var(--muted); }
.shell { width:min(1100px, 100% - 64px); margin:auto; }
header { border-bottom:1px solid var(--edge); }
header .shell { min-height:69px; gap:54px; }
.brand { font-size:20px; font-weight:700; letter-spacing:-.8px; }
.brand svg { color:var(--accent); fill:currentColor; }
nav { gap:4px; }
nav button { color:var(--muted); }
nav [aria-current=page] { background:var(--soft); color:var(--ink); font-weight:600; }
#privacy { margin-left:auto; font-size:13px; }
.title, .line { justify-content:space-between; }
.title { margin:46px 0 28px; }
main { padding-bottom:64px; }
h1 { font-size:30px; line-height:1.18; letter-spacing:-1px; font-weight:620; }
h2 { font-size:17px; letter-spacing:-.4px; line-height:1.35; }
h3 { font-size:14px; font-weight:600; }
.title p { margin-top:8px; font-size:15px; }
p, small, .fine { color:var(--muted); }
small,.fine,.labels { font-size:13px; }
small { display:block; margin-top:3px; font-weight:400; }
p, small, strong, code, .body, #error { overflow-wrap:anywhere; }
code { font:13px/1.5 ui-monospace, Menlo, monospace; }
.import-grid { display:grid; grid-template-columns:repeat(12,minmax(0,1fr)); gap:16px; }
/* At 1100px the content spans eight 77px columns and the selection spans four. */
.sources { grid-column:span 8; padding-right:16px; min-width:0; }
aside { grid-column:span 4; align-self:start; position:sticky; top:16px; }
.selection { padding:24px; border-radius:14px; background:var(--soft); }
#count { margin-top:16px; display:flex; align-items:baseline; gap:9px; }
#count strong { font-size:36px; font-weight:450; letter-spacing:-1.5px; line-height:1.25; }
#size { min-height:21px; font-size:13px; }
#messages { margin:2px 0; font-size:15px; font-weight:550; }
#measure { margin-top:7px; font-size:13px; }
.option { margin:21px 0; padding-top:21px; border-top:1px solid #d6e0e0; align-items:flex-start; font-weight:500; gap:12px; cursor:pointer; }
.option > input { margin-top:2px; }
#submit, #stop { width:100%; min-height:44px; }
#progress { width:100%; accent-color:var(--accent); margin:12px 0; }
.policy { margin:22px 24px 0; }
.policy h3 svg { color:var(--accent); }
.policy p { margin:7px 0; }
.sources { --stat:88px; --end:38px; }
.labels { color:var(--muted); display:grid; grid-template-columns:1fr var(--stat) var(--stat);
  text-align:right; margin:22px var(--end) 8px 0; }
.labels span:first-child { text-align:left; }
.source { border-top:1px solid var(--edge); }
.source:last-child { border-bottom:1px solid var(--edge); }
.branch { display:grid; grid-template-columns:22px minmax(0,1fr); align-items:center; gap:8px; }
.branch > button { text-align:left; border:0; width:100%; min-width:0; padding:15px 6px; gap:17px; justify-content:flex-start; }
.branch > button[aria-expanded=true] { color:var(--accent); }
.branch .name { min-width:0; flex:1; overflow-wrap:anywhere; }
.branch .name strong { font-size:15px; font-weight:600; }
.numbers { display:grid; grid-template-columns:repeat(2,var(--stat)); flex-shrink:0;
  font-size:15px; font-weight:450; text-align:right; overflow-wrap:anywhere; }
.message-count.unknown { color:var(--muted); }
.message-count.partial { color:var(--accent); }
.branch .chev { width:15px; color:var(--muted); }
[aria-expanded=true] > .chev { transform:rotate(90deg); }
.group { margin-left:36px; }
.group .branch button { padding:8px 5px; }
.group .branch strong, .group .numbers { font-size:14px; }
.group .branch strong { font-weight:500; }
.leaf { display:flex; gap:12px; align-items:center; min-height:48px; padding:8px; margin-left:22px; cursor:pointer; }
.leaf:hover, .branch:hover { background:var(--soft); }
.leaf .meta { min-width:0; flex:1; }
.leaf .message-count { margin-right:calc(var(--end) - 8px); font-size:13px; }
.leaf code { display:block; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.leaf small { font-size:12px; }
.group:last-child { margin-bottom:12px; }
#hint { margin-top:14px; }
#notice, #problem, #following, #error { margin-top:18px; padding:13px 16px; border-radius:8px; background:var(--active); overflow-wrap:anywhere; }
#problem, #error, .danger { color:var(--alert); }
#problem, #error { background:#fff4e9; }
#following { margin:0 0 18px; }
#results, #facts { margin:20px 0; }
#find { margin:12px 0; }
.data, .result, .fact { border:0; border-bottom:1px solid var(--edge); border-radius:0; padding:16px 4px; }
.data > button:first-child, .result { text-align:left; background:none; flex:1; border:0; padding:6px; display:block; min-width:0; }
.data > button:first-child { display:flex; justify-content:flex-start; gap:16px; }
.data > button:first-child span { min-width:0; }
.data > button strong { display:block; overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
.result { width:100%; padding:18px 5px; border-bottom:1px solid var(--edge); overflow-wrap:anywhere; font-weight:400; }
.result strong { display:block; margin-bottom:6px; }
.fact p, #content p { margin:9px 0; }
.body { white-space:pre-wrap; color:var(--ink); }
.more { margin:14px auto; }
.empty { padding:36px 0; }
dialog { width:min(680px,100% - 24px); max-height:88dvh; padding:24px; border:none; color:inherit; border-radius:16px; }
dialog::backdrop { background:rgb(19 39 40 / 38%); }
#content { margin-top:10px; }
#content .message { border-top:1px solid var(--edge); padding:16px 10px; }
.message.match { background:var(--soft); }
.message .body { margin:9px 0; }
#content label { display:block; margin:16px 0; font-weight:550; }
input[type=text], textarea { width:100%; padding:9px; resize:vertical; margin-top:5px; font-weight:400; }
#content label.option { display:flex; }
#content button { max-width:100%; white-space:normal; overflow-wrap:anywhere; }
@media(max-width:960px) {
  .shell { width:calc(100% - 40px); }
  header .shell { gap:15px; }
  .sources { grid-column:span 7; padding-right:0; }
  aside { grid-column:span 5; }
  .selection { padding:18px; }
  .policy { margin:18px; }
  .branch > button { gap:10px; }
  .sources { --stat:72px; --end:31px; }
}
@media(max-width:730px) {
  .shell { width:calc(100% - 32px); }
  header .shell { flex-wrap:wrap; padding:13px 0 8px; gap:8px; }
  nav { order:3; flex-basis:100%; justify-content:space-between; }
  nav button { padding:8px; gap:6px; font-size:13px; }
  h1 { font-size:24px; }
  .title { margin:25px 0 20px; flex-wrap:wrap; align-items:flex-start; }
  #import .title { display:grid; grid-template-columns:1fr auto; }
  .title p { font-size:14px; }
  .import-grid { display:block; }
  #rescan { padding:6px; width:44px; }
  #rescan span { display:none; }
  .sources { --end:29px; }
  .tools { gap:6px; }
  select { padding:5px; max-width:43%; }
  .query { padding:0 8px; }
  button, .quiet, .link, .query, select { min-height:44px; }
  .branch > button { padding:10px 4px; }
  .branch { gap:4px; }
  .branch > button .name strong { font-size:14px; }
  .group { margin-left:14px; }
  .leaf { margin-left:8px; }
  .branch small, .leaf small { font-size:12px; }
  aside { position:static; margin-top:18px; }
  .selection { padding:16px; }
  #count { margin:3px 0; }
  #count strong { font-size:26px; }
  .option { margin:14px 0; padding-top:14px; }
  dialog { padding:15px; }
  .data { gap:4px; }
  .data > button:first-child { gap:8px; }
  .policy { margin:20px 4px; }
}
@media(max-width:450px), (min-width:731px) and (max-width:830px) {
  .sources { --stat:65px; --end:22px; }
  .labels { font-size:12px; }
  .branch > button { gap:6px; padding-left:0; padding-right:1px; }
  .branch .numbers { font-size:13px; }
  .group .branch button { padding:8px 1px 8px 0; }
  .group { margin-left:12px; }
  .leaf { gap:8px; }
}
@media(max-width:370px) {
  .branch > button > svg { display:none; }
  .sources { --stat:61px; }
  .labels { font-size:11px; }
}
"""

JS = r"""'use strict';

const $ = id => document.getElementById(id);
const token = new URLSearchParams(location.hash.slice(1)).get('token');
const fmt = n => n.toLocaleString();
const plural = (n, word) => fmt(n) + ' ' + word + (n === 1 ? '' : 's');
const dates = new Intl.DateTimeFormat(undefined, {year:'numeric', month:'short', day:'numeric'});
function date(seconds) {
  const d = new Date(seconds * 1000);
  return seconds == null || !Number.isFinite(d.getTime()) ? 'Date unknown' : dates.format(d);
}
function bytes(n) {
  if (n < 1024) return n + ' B';
  const i = Math.min(3, Math.floor(Math.log(n) / Math.log(1024)));
  return (n / 1024**i).toLocaleString(undefined, {maximumFractionDigits:1}) + [' B',' KB',' MB',' GB'][i];
}
const paths = {
  library:'M4 4v16M8 4v16M12 6v14M15 5l5 14',
  bookmark:'M6 3h12v18l-6-4-6 4Z',
  import:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  export:'M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5',
  lock:'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 5v2',
  refresh:'M21 10a9 9 0 0 0-16-4L3 9m0-6v6h6M3 14a9 9 0 0 0 16 4l2-3m0 6v-6h-6',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6',
  close:'M6 6l12 12M6 18 18 6', plus:'M12 4v16M4 12h16', right:'M9 5l7 7-7 7',
  'claude-code':'M12 2v20M2 12h20M7 3.34l10 17.32M3.34 7l17.32 10M3.34 17 20.66 7M7 20.66 17 3.34',
  codex:'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2M7 9l3 3-3 3m6 0h4',
  t3code:'M3 6h9m-4.5 0v12M15 6h6l-4 5a3.5 3.5 0 1 1-2 6',
  hermes:'M6 19 18 7M5 20C2 9 8 4 21 3c-1 9-3 15-15 16m4-4v-5m4 1h5',
  openclaw:'M7 4 3 8l4 5m10-9 4 4-4 5M8 15l-3 4m11-4 3 4M7 11h10v4a5 5 0 0 1-10 0Zm2-4v1m6-1v1'
};
function icon(key, size=17) {
  const ns='http://www.w3.org/2000/svg', svg=document.createElementNS(ns,'svg');
  for (const [k,v] of Object.entries({viewBox:'0 0 24 24',width:size,height:size,fill:'none',stroke:'currentColor',
    'stroke-width':1.75,'stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':true})) svg.setAttribute(k,v);
  const path=document.createElementNS(ns,'path');
  path.setAttribute('d',paths[key] || paths.library);
  svg.append(path);
  return svg;
}
for (const node of document.querySelectorAll('[data-icon],[data-glyph]'))
  node.prepend(icon(node.dataset.icon || node.dataset.glyph));
function el(tag, cls, ...parts) {
  const node=document.createElement(tag);
  if (cls) node.className=cls;
  node.append(...parts);
  return node;
}
function button(label, fn, cls='') {
  const b=el('button',cls,label);
  b.type='button';
  b.onclick=fn;
  return b;
}
function message(id, value='') {
  $(id).textContent=value;
  $(id).hidden=!value;
}
async function api(action, fields={}) {
  if (!token) throw Error('Open the private link printed by Tracecraft.');
  const r=await fetch('/api',{method:'POST',credentials:'omit',cache:'no-store',redirect:'error',
    headers:{'Content-Type':'application/json','X-Tracecraft':token},
    body:JSON.stringify({action,...fields})});
  const data=await r.json();
  if (!r.ok) throw Error(data.error || 'Try again.');
  return data;
}
let home, scan, active, busy=false, stop=false, selection=new Set(), checks=[];
let visible=[], meters=[], summary='';
async function run(job) {
  if (busy) return;
  busy=true;
  document.body.setAttribute('aria-busy','true');
  message('problem'); message('error');
  try { await job(); }
  catch (e) {
    const target=$('panel').open?'error':'problem';
    message(target, e instanceof TypeError ? 'Cannot reach the local app. Check that Tracecraft is running.' : e.message);
    $(target).scrollIntoView({block:'nearest'});
  } finally {
    busy=false;
    document.body.removeAttribute('aria-busy');
  }
}
function modal(title, ...children) {
  message('error');
  $('heading').textContent=title;
  $('content').replaceChildren(...children);
  if (!$('panel').open) $('panel').showModal();
  $('panel').scrollTop=0;
}
$('close').onclick=()=>$('panel').close();
$('panel').onclose=()=>$('content').replaceChildren();
$('locations').onclick=$('privacy').onclick=()=>{
  const body=el('div','',el('p','','Discovery checks session IDs, groups, dates and available file sizes in known locations. It does not read chat text.'));
  for (const [agent,path] of [
    ['Claude Code','~/.claude/projects/'],['Codex','~/.codex/sessions/'],
    ['T3 Code','~/.t3/userdata/'],['Hermes','~/.hermes/state.db'],['OpenClaw','~/.openclaw/agents/']])
    body.append(el('p','',el('strong','',agent+'  '),el('code','',path)));
  body.append(el('p','','An agent’s configured home can replace its default location. T3 Code uses the current database when both versions exist. Dates use file changes or session metadata.'),
    el('p','','Count messages reads the chosen sessions in memory. It counts user and assistant text using the import filters. No text is saved. Unchanged imports already show their indexed counts.'),
    el('p','','Import copies selected user and assistant text to local SQLite. The index is plaintext. Sensitive data may remain after filtering. Keep your private link and exports to yourself.'),
    el('p','','Updates check only the sessions you chose while this page is open. No cloud sync or model calls run here.'));
  modal('Local storage and privacy', body);
};
function page(tab) {
  active=tab;
  for (const node of document.querySelectorAll('[data-tab]')) {
    const on=node.dataset.tab===tab;
    $(node.dataset.tab).hidden=!on;
    if (on) node.setAttribute('aria-current','page');
    else node.removeAttribute('aria-current');
  }
  window.scrollTo(0,0);
}
async function navigate(tab) {
  message('notice');
  home=await api('home');
  page(tab || (home.items.length ? 'library':'import'));
  if (active==='import') await refresh();
  if (active==='library') showLibrary();
  if (active==='decisions') decisions();
}
for (const node of document.querySelectorAll('[data-tab]'))
  node.onclick=()=>run(()=>navigate(node.dataset.tab));
$('add').onclick=()=>run(()=>navigate('import'));

function totals(rows) {
  let messages=0, known=0;
  for(const row of rows) if(row.messages!=null) { messages+=row.messages; known++; }
  const partial=known<rows.length;
  const detail=known ? plural(messages,'message')+
    (partial?' in '+fmt(known)+' of '+plural(rows.length,'session'):'') : '';
  return {messages,known,partial,detail};
}
function meter(rows) {
  const cell=el('span','message-count');
  function render() {
    const t=totals(rows);
    const missing=rows.some(row=>row.failed);
    cell.textContent=t.known ? fmt(t.messages)+(t.partial?'+':'') : missing?'N/A':'—';
    cell.title=t.detail || (missing?'Could not count. Refresh and try again.':'Not counted');
    cell.setAttribute('aria-label',cell.title);
    cell.classList.toggle('unknown',!t.known);
    cell.classList.toggle('partial',!!t.known && t.partial);
  }
  render();
  meters.push(render);
  return cell;
}
function updateCounts() {
  for(const render of meters) render();
  const t=totals(visible);
  $('summary').textContent=summary+(t.detail?' '+t.detail+'.':'');
}
function picked() {
  const rows=visible.filter(r=>selection.has(r.choice));
  for(const [check,items] of checks) {
    const n=items.reduce((sum,r)=>sum+selection.has(r.choice),0);
    check.checked=n>0 && n===items.length;
    check.indeterminate=n>0 && n<items.length;
  }
  const unknown=rows.filter(r=>r.size==null).length;
  const known=bytes(rows.reduce((t,r)=>t+(r.size||0),0));
  $('count').replaceChildren(el('strong','',fmt(rows.length)), rows.length===1?'session':'sessions');
  message('messages',totals(rows).detail);
  const scope=rows.length ? rows : visible;
  $('measure').hidden=!scope.some(r=>r.messages==null);
  $('measure').disabled=$('measure').hidden;
  $('measure').textContent=rows.length?'Count selected messages':
    ($('filter').value.trim() || Number($('period').value))?'Count matching messages':'Count all messages';
  $('size').textContent=!rows.length?'Choose a source or expand it to pick sessions.':
    (unknown===rows.length?'Size unavailable for database sessions':known+' of source files'+(unknown?' · '+fmt(unknown)+' unmeasured':''));
  $('submit').disabled=$('clear').disabled=!rows.length;
  $('submit').textContent=rows.length?'Import '+plural(rows.length,'session'):'Import selected';
}
function mark(rows, label) {
  const box=el('input');
  box.type='checkbox';
  box.setAttribute('aria-label',label);
  box.disabled=!rows.length;
  checks.push([box,rows]);
  box.onchange=()=>{
    for (const r of rows) {
      if (box.checked) selection.add(r.choice); else selection.delete(r.choice);
    }
    picked();
  };
  return box;
}
function paged(target, items, draw, limit=50) {
  let pos=0;
  function append() {
    const end=Math.min(items.length,pos+limit);
    while (pos<end) target.append(draw(items[pos++]));
    if (pos<items.length) {
      const more=button('Show more ('+fmt(items.length-pos)+' left)',()=>{more.remove();append();pickedIfVisible();},'more');
      target.append(more);
    }
  }
  append();
}
function pickedIfVisible(){if(active==='import') picked();}
function leaf(row) {
  const detail=[date(row.updated), row.size==null?'':bytes(row.size),
    row.changed?'Changed since import':row.imported?'Imported':''].filter(Boolean).join(' · ');
  const id=el('code','',row.id);
  id.title=row.id;
  return el('label','leaf',mark([row],row.id),el('span','meta',id,el('small','',detail)),meter([row]));
}
function branch(label, detail, rows, key, expand) {
  const block=el('div',key?'source':'group'), children=el('div');
  children.hidden=true;
  const name=el('span','name',el('strong','',label));
  if(detail) name.append(el('small','',detail));
  const b=button(name,()=>{
    if(!children.childElementCount) expand(children);
    children.hidden=!children.hidden;
    b.setAttribute('aria-expanded',String(!children.hidden));
    picked();
  });
  if(key) b.prepend(icon(key,25));
  b.setAttribute('aria-expanded','false');
  b.disabled=!rows.length;
  const arrow=el('span','chev');
  if(rows.length) arrow.append(icon('right',15));
  b.append(el('span','numbers',el('span','total',fmt(rows.length)),meter(rows)),arrow);
  block.append(el('div','branch',mark(rows,'Select '+label),b),children);
  return block;
}
function tree() {
  checks=[];
  visible=[];
  meters=[];
  const query=$('filter').value.toLowerCase().trim(), days=Number($('period').value);
  const cutoff=Date.now()/1000-days*86400;
  const valid=new Set();
  $('tree').replaceChildren();
  let available=0, failed=0;
  for (const g of scan.groups) {
    const rows=g.sessions.filter(r=>(!days || (r.updated!=null && r.updated>=cutoff)) &&
      (g.label+' '+r.group+' '+r.id).toLowerCase().includes(query));
    if (g.unavailable) failed++;
    if (rows.length) available++;
    const groups=new Map();
    for(const r of rows) {
      valid.add(r.choice);
      visible.push(r);
      if(!groups.has(r.group)) groups.set(r.group,[]);
      groups.get(r.group).push(r);
    }
    const unit={'claude-code':'project',codex:'day',openclaw:'agent',t3code:'project'}[g.name];
    const reason={
      busy:'Database busy. Let the app finish writing and refresh.',
      changed:'Database changed during discovery. Refresh to retry.',
      access:'Access denied. Check the app folder permissions.',
      unsafe:'Unsafe database path or linked file. Check the app folder.',
      layout:'Unsupported database format. Check the installed app version.',
      read:'Database could not be opened. Restart the source app and refresh.'
    }[g.reason];
    const detail=g.unavailable?(reason || 'Unavailable · check permissions or format'):
      !g.sessions.length?'No sessions found':!rows.length?'No matches':
      (unit?plural(groups.size,unit)+' · ':'')+date(rows[0].updated);
    const item=branch(g.label,detail,rows,g.name,node=>{
      if (!unit) paged(node,rows,leaf);
      else paged(node,[...groups],([label,part])=>branch(label,'',part,null,body=>paged(body,part,leaf)));
    });
    if(g.unavailable) item.querySelector('.total').textContent='—';
    $('tree').append(item);
  }
  selection=new Set([...selection].filter(id=>valid.has(id)));
  picked();
  summary=valid.size?plural(valid.size,'session')+' across '+plural(available,'source')+
    (query||days?' match the filters.': ' on this device.'):
    (query||days?'No sessions match these filters.':'No readable sessions found in known locations.');
  updateCounts();
  $('hint').textContent=failed?'Some locations could not be checked. See the affected sources above.':
    !available?'Check your agent folders or change the filters, then refresh.':
    'A dash means uncounted. A + marks a partial count. Filters deselect hidden sessions.';
}
async function refresh() {
  $('clear').disabled=$('rescan').disabled=$('measure').disabled=true;
  message('messages');
  message('notice');
  visible=[];meters=[];checks=[];
  $('submit').disabled=true;
  $('tree').replaceChildren();
  $('summary').textContent='Checking known agent folders…';
  selection.clear();
  scan=null;
  try { scan=await api('discover');tree(); }
  finally { $('rescan').disabled=false; }
}
$('rescan').onclick=()=>run(refresh);
$('period').onchange=$('filter').oninput=()=>{if(scan) tree();};
$('clear').onclick=()=>{selection.clear();picked();};
$('stop').onclick=()=>{stop=true;$('stop').disabled=true;};
$('measure').onclick=()=>{
  if(busy || !scan) return;
  const rows=visible.filter(r=>(!selection.size || selection.has(r.choice)) && r.messages==null);
  if(!rows.length) return;
  const scope=selection.size?'your selection':'the current list';
  confirmed('Count messages locally?', 'Read '+plural(rows.length,'uncounted session')+' from '+scope+
    ' to count user and assistant messages. Nothing will be imported, saved or uploaded.',
    'Count messages',async()=>{
      $('panel').close();
      stop=false;
      document.querySelector('.sources').inert=true;
      for(const id of ['submit','clear','follow','rescan','measure']) $(id).disabled=true;
      const progress=$('progress');
      progress.max=rows.length;
      progress.value=0;
      progress.hidden=$('stop').hidden=$('stop').disabled=false;
      let done=0, failed=0;
      message('notice');
      try {
        while(done<rows.length && !stop) {
          const batch=rows.slice(done,done+5);
          $('measure').textContent='Counting '+fmt(done)+' of '+fmt(rows.length)+'…';
          const result=await api('count',{ticket:scan.ticket,choices:batch.map(r=>r.choice)});
          for(const [i,row] of batch.entries()) {
            const item=result.items[i];
            if(item.choice!==row.choice) throw Error('The session list changed. Refresh to retry.');
            row.messages=item.messages;
            row.failed=item.messages==null;
            if(row.failed) failed++;
          }
          done+=batch.length;
          progress.value=done;
          updateCounts();
        }
        const left=rows.length-done;
        message('notice',[
          left?'Counting stopped. '+plural(left,'session')+' left.':'',
          failed?'Could not count '+plural(failed,'session')+'. Refresh to check for changed or unreadable sources.':''
        ].filter(Boolean).join(' '));
      } finally {
        document.querySelector('.sources').inert=false;
        $('rescan').disabled=$('follow').disabled=false;
        $('stop').hidden=progress.hidden=true;
        picked();
      }
    });
};
$('submit').onclick=()=>run(async()=>{
  const choices=[...selection], follow=$('follow').checked;
  if(!choices.length) return;
  stop=false;
  const progress=$('progress');
  progress.max=choices.length;
  progress.value=0;
  progress.hidden=$('stop').hidden=$('stop').disabled=false;
  $('submit').disabled=$('clear').disabled=$('follow').disabled=$('rescan').disabled=$('measure').disabled=true;
  document.querySelector('.sources').inert=true;
  let done=0, skipped=[], pending=0, interrupted;
  try {
    while (!stop && done<choices.length) {
      const batch=choices.slice(done,done+25);
      $('submit').textContent='Importing '+fmt(done)+' of '+fmt(choices.length)+'…';
      pending=batch.length;
      const result=await api('import',{ticket:scan.ticket,choices:batch,follow});
      skipped.push(...result.skipped);
      done+=batch.length;
      pending=0;
      progress.value=done;
    }
  } catch (error) {
    interrupted=error;
  } finally {
    document.querySelector('.sources').inert=false;
    $('follow').checked=false;
    $('rescan').disabled=$('follow').disabled=false;
    $('stop').hidden=progress.hidden=true;
    // A consumed ticket cannot safely be retried, even if the response was lost.
    selection.clear();
    visible=[];meters=[];
    picked();
    scan=null;
    checks=[];
    $('tree').replaceChildren();
    $('summary').textContent='Refresh to choose sessions again.';
    $('hint').textContent='';
    $('submit').textContent='Refresh to select again';
  }
  const remaining=choices.length-done-pending;
  const indexed=plural(done-skipped.length,'session');
  const summary=(pending?'Import confirmed for '+indexed+'.':indexed+' indexed.')+
    (skipped.length?' Skipped '+fmt(skipped.length)+' changed, empty, oversized or unreadable sessions. Refresh to retry. '+skipped.slice(0,3).join(', '):'')+
    (pending?' No confirmation for the last batch of '+plural(pending,'session')+'. Check Library before retrying.':'')+
    (remaining?' '+plural(remaining,'session')+' left unprocessed.':'');
  try {
    await navigate('library');
  } catch (error) {
    message('notice',summary+' Could not reload Library. Reconnect and open Library to check the results.');
    throw interrupted || error;
  }
  message('notice',summary);
  if(interrupted) throw interrupted;
});

function confirmed(title, description, label, action, cls='primary') {
  modal(title,el('p','',description),button(label,()=>run(action),cls));
}
function forget(item) {
  confirmed('Remove from search?',item.source+
    ' will leave the local index. The original, exports and saved decisions will remain. This does not securely erase data.',
    'Remove from library',async()=>{
      await api('forget',{source:item.source});
      $('panel').close();
      await navigate('library');
      message('notice','Removed the local copy from search.');
    },'danger');
}
function showLibrary() {
  const items=home.items;
  const count=items.reduce((n,r)=>n+r.entries,0);
  $('stats').textContent=plural(items.length,'session')+' · '+plural(count,'message')+' indexed on this device';
  const n=items.filter(r=>r.following).length;
  $('following').hidden=!n;
  $('following').firstElementChild.textContent='Checking '+plural(n,'session')+' for changes every minute.';
  $('export').disabled=!items.length && !home.decisions.length;
  $('term').value='';
  recent();
}
function recent() {
  const results=$('results');
  results.replaceChildren();
  if(!home.items.length) {
    results.append(el('p','empty','Choose Import to add conversations from this device.'));
    return;
  }
  results.append(el('p','fine','Indexed sessions'));
  paged(results,home.items,item=>{
    const [name,id]=item.source.split('/');
    const label=home.providers[name] || name;
    const meta=[label,item.group,date(item.updated),plural(item.entries,'message'),item.following?'Updating':''].filter(Boolean);
    const row=button(icon(name,24),()=>run(()=>conversation(item)));
    row.title=item.source;
    row.append(el('span','',el('strong','',item.preview || id),el('small','',meta.join(' · '))));
    const remove=button('Remove',()=>forget(item),'quiet');
    remove.setAttribute('aria-label','Remove '+item.source);
    return el('div','data',row,remove);
  });
}
function saveForm(row) {
  const key=el('input'), value=el('textarea'), agree=el('input');
  key.type='text'; key.required=true; key.maxLength=80; key.placeholder='search.index';
  value.required=true; value.rows=3; value.maxLength=1024;
  agree.type='checkbox'; agree.required=true;
  const form=el('form','',el('code','',row.ref),
    el('label','','Decision key',key),el('label','','Decision',value),
    el('label','option',agree,'I checked the source and want to save this decision.'),
    el('button','primary','Save decision'));
  form.onsubmit=e=>{
    e.preventDefault();
    run(async()=>{
      await api('save',{ref:row.ref,check:row.check,key:key.value,value:value.value});
      $('panel').close();
      await navigate('decisions');
      message('notice','Decision saved locally.');
    });
  };
  modal('Save a decision',el('p','body',row.body),form);
}
function entry(row, match) {
  const card=el('article','message'+(match?' match':''),
    el('strong','',row.author==='user'?'You':'Assistant'),
    el('p','body',row.body),el('small','',row.ref),
    button('Save a decision',()=>saveForm(row),'link'));
  return card;
}
async function context(ref) {
  const {items}=await api('lookup',{ref});
  modal('Message in context',...items.map(row=>entry(row,row.match)));
  $('content').querySelector('.match')?.scrollIntoView({block:'center'});
}
async function conversation(item) {
  let offset=0;
  const more=button('Show more messages',()=>run(load),'more');
  async function load() {
    const {items}=await api('read',{source:item.source,offset});
    if(offset===0) modal(item.source);
    if(!$('panel').open) return;
    more.remove();
    $('content').append(...items.map(row=>entry(row,false)));
    offset+=items.length;
    if(items.length && offset<item.entries) $('content').append(more);
    if(!items.length) $('content').append(el('p','','This session has no further messages.'));
  }
  await load();
}
$('find').onsubmit=e=>{
  e.preventDefault();
  run(async()=>{
    const query=$('term').value.trim();
    if(!query) return recent();
    const {items}=await api('search',{query});
    if(query!==$('term').value.trim()) return;
    $('results').replaceChildren(el('p','fine',items.length?
      (items.length===50?'Top 50 matches':plural(items.length,'matching message')):'No matches. Try another term or import more sessions.'));
    for(const row of items) {
      const name=row.source.split('/')[0];
      const b=button(el('strong','',(home.providers[name]||name)+' · '+row.author),()=>run(()=>context(row.ref)),'result');
      b.append(row.body, el('small','',row.ref));
      $('results').append(b);
    }
  });
};
$('term').oninput=()=>{if(!$('term').value.trim()) recent();};
function decisions() {
  const panel=$('facts');
  panel.replaceChildren();
  if(home.warnings.length) panel.append(el('p','','Some decisions have competing evidence. Check them before use.'));
  if(!home.decisions.length) panel.append(el('p','empty','Open a message in Library and choose Save a decision to keep a rule with its source.'));
  for(const fact of home.decisions) {
    const row=el('article','fact',el('code','',fact.key),el('p','body',fact.value));
    if(fact.source?.startsWith('local:')) {
      if(!/@[0-9a-f]{64}$/.test(fact.source)) {
        row.append(el('small','','Older line reference. Verify the text if the transcript has changed.'));
      }
      row.append(button('Open source message',()=>run(()=>context(fact.source)),'link'));
    } else if(fact.source) row.append(el('small','',fact.source));
    panel.append(row);
  }
}
$('export').onclick=()=>confirmed('Export the entire library?',
  'Create a new Markdown folder inside the personal library. All indexed conversations and decisions are included. Check the notes before sharing or syncing.',
  'Export Markdown',async()=>{
    const out=await api('export');
    modal('Markdown exported',el('p','',plural(out.notes,'note')+' saved. Open the containing folder in Obsidian.'),
      el('code','',out.index));
  });
$('pause').onclick=()=>run(async()=>{
  await api('pause');
  await navigate('library');
  message('notice','Automatic updates stopped.');
});
setInterval(()=>{
  if (busy || $('panel').open || !home?.items.some(row=>row.following)) return;
  run(async()=>{
    const report=await api('sync');
    if(report.updated || report.skipped.length || report.stopped.length || !report.following) {
      home=await api('home');
      if(active==='library' && !$('term').value) showLibrary();
      message('notice',plural(report.updated,'session')+' refreshed. '+
        (report.skipped.length || report.stopped.length?'Updates paused for changed or unavailable sources. ':'')+
        'Repeat any search to see the latest results.');
    }
  });
},60000);
run(()=>navigate());
"""
