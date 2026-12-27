"""Self-contained workspace assets served directly by the loopback server."""

HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>Tracecraft workspace</title>
<link rel="stylesheet" href="/style.css">
<script src="/app.js" defer></script>
</head>
<body>
<header>
  <h1>
    <svg viewBox="0 0 32 26" width="29" height="24" aria-hidden="true">
      <path d="M4 5h7l13 16h4M19 10l4-5h5M4 21h5l4-5" stroke="currentColor"
            stroke-width="4" stroke-linecap="round" stroke-linejoin="round" fill="none"/>
      <circle cx="4" cy="5" r="3"/><circle cx="28" cy="21" r="3"/>
    </svg>Tracecraft
  </h1>
  <button id="search" data-icon="search" aria-label="Search archive" disabled>
    <span>Search archive</span><kbd>/</kbd>
  </button>
  <div class="row">
    <button class="plain" id="refresh" data-icon="refresh" aria-label="Refresh workspace" title="Refresh workspace"></button>
    <span id="identity" class="row"></span>
  </div>
</header>
<div id="feedback" role="alert" hidden></div>
<div id="backgroundRun" hidden></div>
<div id="workspace">
  <aside>
    <div class="scope">
      <strong id="project">Loading project…</strong>
      <span id="backend" class="sub"></span>
    </div>
    <div class="project-actions">
      <button id="askBoth" data-icon="discuss" hidden>Ask Claude Code + Codex</button>
      <button id="resume" data-icon="resume" aria-haspopup="dialog" disabled>Resume</button>
      <button id="team" data-icon="team" aria-haspopup="dialog" disabled>Team</button>
    </div>
    <nav aria-label="Workspace">
      <button class="plain" id="threads" data-icon="threads" aria-pressed="true">Threads</button>
      <button class="plain" id="memory" data-icon="memory" aria-pressed="false" disabled>Memory</button>
    </nav>
    <div class="line" id="toolbar">
      <select id="filter" disabled aria-label="Filter threads by status">
        <option value="all">All</option>
        <option value="open">Open</option>
        <option value="exhausted">At limit</option>
        <option value="resolved">Resolved</option>
      </select>
      <button id="new" data-icon="plus" disabled>New thread</button>
    </div>
    <div id="queue"></div>
  </aside>
  <main>
    <button class="plain" data-icon="back" id="back">Threads</button>
    <div id="view" aria-live="polite">
      <p class="empty">Loading conversations…</p>
    </div>
  </main>
</div>
<dialog id="resumeDialog" aria-labelledby="resumeTitle" aria-describedby="resumeHint">
  <div class="line">
    <h2 id="resumeTitle" tabindex="-1" autofocus>Resume work</h2>
    <button class="cancel plain" data-icon="close" aria-label="Close resume"></button>
  </div>
  <p class="sub" id="resumeHint">Review a brief without claiming work or starting agents.</p>
  <label id="resumePicker" hidden>Step or task
    <select id="resumeItem"></select>
  </label>
  <p id="resumeLimit" class="sub" hidden>Only part of the project is shown.</p>
  <p role="status" id="resumeStatus"></p>
  <p role="alert"></p>
  <button id="resumeRetry" hidden>Try again</button>
  <div id="resumeReport"></div>
</dialog>
<dialog id="teamDialog" aria-labelledby="teamTitle">
  <div class="line">
    <h2 id="teamTitle" tabindex="-1" autofocus>Team tasks</h2>
    <div class="actions">
      <button id="teamRefresh" data-icon="refresh">Refresh</button>
      <button class="cancel plain" data-icon="close" aria-label="Close team tasks"></button>
    </div>
  </div>
  <p id="teamStatus" role="status" class="sub"></p>
  <p role="alert"></p>
  <div id="teamList"></div>
</dialog>
<dialog id="liveDialog" aria-labelledby="liveTitle">
  <form autocomplete="off">
    <h2 id="liveTitle">Ask Claude Code and Codex</h2>
    <label id="question">What should they discuss?
      <textarea name="question" rows="5" maxlength="2048" required autofocus
                placeholder="Share a question, plan or idea…"></textarea>
    </label>
    <div id="continuing" hidden></div>
    <div class="fields">
      <label>First speaker
        <select name="first">
          <option value="claude">Claude Code</option>
          <option value="codex">Codex</option>
        </select>
      </label>
      <label>Agent turns
        <select name="turns"></select>
      </label>
    </div>
    <p id="turnOrder" class="sub"></p>
    <p class="disclosure">Claude Code and Codex each receive the full thread on their turn,
      including evidence references. Usage counts toward your signed-in accounts.</p>
    <p role="alert"></p>
    <div class="actions">
      <button type="button" class="cancel">Cancel</button>
      <button type="submit" class="primary" id="startLive">Start live discussion</button>
    </div>
  </form>
</dialog>
<dialog id="newThread" aria-labelledby="newTitle">
  <form autocomplete="off">
    <h2 id="newTitle">New thread</h2>
    <div class="fields">
      <label>Mode
        <select name="mode">
          <option value="ask">Ask</option>
          <option value="review">Review</option>
          <option value="discuss">Discuss</option>
        </select>
      </label>
      <label>Reply limit
        <input type="number" name="budget" value="4" min="1" max="24" required>
      </label>
    </div>
    <label>Invite by agent ID
      <input name="participants" required placeholder="claude" spellcheck="false">
      <span class="sub" id="inviteHint"></span>
    </label>
    <label>Subject<input name="subject" required maxlength="140"></label>
    <label>Opening message<textarea name="body" required rows="4" maxlength="2048"></textarea></label>
    <label>Evidence <span class="sub" id="evidenceHint"></span>
      <textarea name="evidence" rows="2" placeholder="One reference per line, up to four"></textarea>
    </label>
    <p class="sub">Messages and evidence go to project storage. Leave private data out.</p>
    <p role="alert"></p>
    <div class="actions">
      <button type="button" class="cancel">Cancel</button>
      <button type="submit" class="primary">Start thread</button>
    </div>
  </form>
</dialog>
<dialog id="decision" aria-labelledby="decisionTitle">
  <form autocomplete="off">
    <h2 id="decisionTitle">Save decision</h2>
    <p class="sub" id="decisionNote"></p>
    <label id="suggestions">Start from a suggestion
      <select name="suggestion"></select>
    </label>
    <label>Memory key
      <input name="key" placeholder="storage.index" spellcheck="false" required maxlength="96">
    </label>
    <label>Decision
      <textarea name="value" rows="3" required maxlength="1024" placeholder="One line of text"></textarea>
    </label>
    <div id="previous" hidden>
      <strong>Current decision</strong>
      <p id="oldValue"></p>
    </div>
    <label class="check">
      <input type="checkbox" name="confirm" required>
      <span id="confirmText"></span>
    </label>
    <p role="alert"></p>
    <div class="actions">
      <button type="button" class="cancel">Cancel</button>
      <button type="submit" class="primary">Save and resolve</button>
    </div>
  </form>
</dialog>
<dialog id="archive" aria-labelledby="archiveTitle">
  <div class="line">
    <h2 id="archiveTitle">Search archive</h2>
    <button class="cancel plain" data-icon="close" aria-label="Close search"></button>
  </div>
  <form class="row" autocomplete="off">
    <input type="search" name="query" placeholder="Find a prompt, decision or reply"
           aria-label="Search text" maxlength="256" required autofocus>
    <button class="primary" type="submit">Search</button>
  </form>
  <div class="line">
    <p class="sub" id="indexInfo" role="status">Uses the last index on this device.</p>
    <button id="index">Update index</button>
  </div>
  <p role="alert"></p>
  <div id="results"></div>
</dialog>
<dialog id="inspect" aria-labelledby="inspectTitle">
  <div class="line">
    <h2 id="inspectTitle"></h2>
    <button class="cancel plain" data-icon="close" aria-label="Close details"></button>
  </div>
  <div id="inspection"></div>
  <p role="alert"></p>
</dialog>
<noscript>Enable JavaScript to open the local workspace.</noscript>
</body>
</html>
"""

CSS = r""":root {
  --ground: #f4f8f8; --paper: white; --raised: #f4f6f8; --active: #e6ebeb;
  --ink: #131416; --muted: #565e60; --accent: #1b6c80;
  --edge: #e8eaec; --rule: #f0f1f2; --control: #cdced1;
  --good: #146740; --warning: #92400e; --error: #a72c24;
  --pad: 24px; --side: 260px;
  font: 14px/1.5 system-ui, sans-serif;
  font-variant-numeric: tabular-nums;
  color: var(--ink);
  background: var(--ground);
}
* { box-sizing: border-box; min-width: 0; }
[hidden] { display: none !important; }
body { margin: 0; display: flex; flex-direction: column; height: 100vh; height: 100dvh; overflow-wrap: anywhere; }
h1, h2, h3, h4, p { margin: 0; }
h1, h2, h3 { line-height: 1.25; letter-spacing: -.02em; }
h1, .row, .line, .actions, nav { display: flex; gap: 8px; align-items: center; }
h1 { font-size: 18px; letter-spacing: -.04em; }
h1 svg { color: var(--accent); fill: var(--accent); }
h2 { font-size: 22px; font-weight: 640; }
h3 { font-weight: 600; font-size: 16px; }
strong { font-weight: 600; }
svg { flex: none; }
code { font: 13px/1.5 ui-monospace, monospace; }
.line { justify-content: space-between; }
.actions { justify-content: flex-end; }
.sub, time, kbd, .count, .status, .mode { color: var(--muted); font: inherit; font-size: 12px; }
time, .count { flex: none; }
.ellipsis { display: block; white-space: nowrap; text-overflow: ellipsis; overflow: hidden; }
.prose { white-space: pre-wrap; line-height: 1.65; unicode-bidi: plaintext; }
button, input, select, textarea {
  border: 1px solid var(--control); border-radius: 6px; color: inherit;
  background: var(--paper); font: inherit; padding: 8px 10px;
}
input, textarea { width: 100%; }
textarea { resize: vertical; display: block; }
::placeholder { color: var(--muted); }
button, select { min-height: 32px; cursor: pointer; font-size: 13px; font-weight: 520; }
button { display: inline-flex; align-items: center; justify-content: center; gap: 6px; padding: 5px 10px; }
button:enabled:hover, select:enabled:hover { border-color: var(--muted); }
button:enabled:active { background: var(--active); }
button:focus-visible, select:focus-visible, input:focus-visible, textarea:focus-visible,
summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.plain { background: transparent; color: var(--muted); padding: 5px 7px; border-color: transparent; }
.plain:enabled:hover { border-color: transparent; color: var(--ink); background: var(--active); }
.primary { background: var(--ink); border-color: var(--ink); color: white; }
.primary:enabled:hover, .primary:enabled:active { background: #383c40; }
button:disabled, select:disabled { color: var(--muted); background: var(--raised); cursor: default; border-color: var(--edge); }
.link { padding: 4px 0; background: transparent; border: none; color: var(--accent); }
.link:hover { text-decoration: underline; }
header {
  display: grid; grid-template-columns: minmax(0,1fr) minmax(200px,38%) minmax(0,1fr);
  align-items: center; gap: 12px; min-height: 48px; padding: 0 20px;
}
header .row { justify-content: flex-end; font-size: 13px; }
#search { color: var(--muted); font-weight: 400; border-color: var(--edge); }
kbd { margin-left: auto; border: 1px solid var(--edge); padding: 0 5px; border-radius: 4px; }
body[aria-busy] { cursor: progress; }
body[aria-busy] #refresh { background: var(--active); }
#feedback { background: var(--paper); padding: 8px 20px; }
.project-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 16px; }
#askBoth { grid-column: 1 / -1; }
.project-actions button { min-height: 36px; }
#backgroundRun {
  display: flex; justify-content: center; align-items: center; gap: 12px;
  padding: 4px 16px; border-block: 1px solid var(--edge); background: var(--paper);
}
#backgroundRun button { max-width: 75%; }
#turnOrder { margin-top: -8px; }
.disclosure { padding: 12px; background: var(--raised); border-radius: 8px; font-size: 13px; }
.live {
  flex: none; padding: 12px var(--pad); display: flex; align-items: center; gap: 12px;
  background: var(--ground); border-bottom: 1px solid var(--edge);
}
.live button { margin-left: auto; flex: none; }
.live strong { font-size: 14px; font-weight: 560; }
.live .sub { display: block; }
dialog > .live { position: sticky; top: 0; z-index: 1; border-radius: 8px; margin-bottom: 12px; }
.stop { color: var(--error); }
.stop::before { content: ""; width: 8px; height: 8px; border-radius: 1px; background: currentColor; }
.speaker { color: var(--accent); }
.speaker::before { content: '●'; font-size: 11px; margin-right: 7px; }
.live .notice { max-height: 80px; overflow: auto; }
.live-empty { width: min(100%, 540px); margin: auto; padding: var(--pad); }
.live-empty p { margin-block: 12px 20px; }
[role=alert] { color: var(--error); }
[role=alert]:empty { display: none; }
#refresh:disabled { color: var(--accent); }
#back { display: none; }
/* The two panes share the bar above. At 1440px, 260 + 1172 + 8 = 1440. */
#workspace {
  flex: 1; min-height: 0; display: grid;
  grid-template-columns: var(--side) minmax(0,1fr); padding: 0 8px 8px 0;
}
main, aside { display: flex; flex-direction: column; min-height: 0; }
aside { padding: 0 12px; }
main { border-radius: 16px; border: 1px solid var(--edge); background: var(--paper); overflow: hidden; }
.scope { padding: 18px 8px; max-height: 27vh; overflow: auto; }
.scope strong { display: block; font-size: 16px; }
nav { border-bottom: 1px solid var(--edge); }
nav button { flex: 1; font-size: 14px; }
nav .plain { border: none; border-bottom: 2px solid transparent; border-radius: 0; padding-bottom: 10px; }
nav .plain[aria-pressed=true] { border-color: var(--accent); color: var(--ink); }
#toolbar { margin: 16px 0; }
#filter { padding: 4px; border: none; background: var(--ground); color: var(--muted); }
#new { flex: none; }
#queue, .scroll, #details { overflow: auto; min-height: 0; }
#queue { margin: 0 -4px; padding: 4px; }
.thread {
  width: 100%; display: grid; gap: 5px; text-align: left; font-weight: 400;
  justify-content: stretch; padding: 12px; background: transparent; border-color: transparent;
}
.thread + .thread { margin-top: 4px; }
.thread[aria-current=true] { background: var(--active); }
.thread:enabled:hover { border-color: var(--control); }
.thread strong {
  font-size: 14px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  overflow: hidden;
}
.mode, .status { display: inline-flex; align-items: center; gap: 6px; font-weight: 540; }
.status { white-space: nowrap; flex: none; }
.status::before { content: ''; width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
.open { color: var(--accent); }
.resolved, .confirmed { color: var(--good); }
.exhausted, .notice { color: var(--warning); }
.empty { padding: var(--pad); color: var(--muted); }
#view { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.heading { max-height: 30%; overflow: auto; padding: var(--pad); border-bottom: 1px solid var(--edge); flex: none; }
.heading .line { flex-wrap: wrap; }
.heading .line + .line { margin-top: 8px; }
.heading h2 { flex: 1 1 60%; }
#detail { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(0,1fr) 272px; }
#details { border-left: 1px solid var(--edge); padding: var(--pad); }
#details summary { display: none; }
#details section + section { margin-top: var(--pad); }
#details h3 { font-size: 14px; margin-bottom: 12px; }
.person { margin: 10px 0; }
#details summary { position: sticky; top: 0; background: var(--paper); }
.person strong { font-size: 13px; font-weight: 510; }
.person .count { margin-left: auto; }
.avatar {
  width: 30px; height: 30px; border-radius: 50%; display: inline-grid; place-items: center;
  font-size: 12px; font-weight: 650; flex: none; text-transform: uppercase;
  color: #244952; background: #d6eff1;
}
.tone1 { color: #704800; background: #fff0c9; }
.tone2 { color: #235b40; background: #dcf4e5; }
.tone3 { color: #283f6c; background: #e0ebff; }
.tone4 { color: #76364e; background: #fae4ef; }
.track { margin: 8px 0; display: flex; gap: 3px; }
.track span { flex: 1; height: 6px; background: var(--edge); border-radius: 2px; }
.track .used { background: var(--accent); }
.suggestion { margin-top: 12px; font-size: 13px; }
.suggestion p { margin-top: 4px; }
#conversation { display: flex; flex-direction: column; min-height: 0; }
#messages { padding: var(--pad); flex: 1; }
.message { display: grid; grid-template-columns: 32px minmax(0,1fr); gap: 12px; position: relative; }
.message:not(:last-child) { padding-bottom: calc(var(--pad) + 8px); }
.message:not(:last-child)::before {
  content: ''; position: absolute; top: 35px; left: 15px; bottom: 5px; width: 1px; background: var(--edge);
}
.message .row { flex-wrap: wrap; min-height: 30px; }
.message p { margin-top: 6px; max-width: 80ch; font-size: 15px; }
.reference {
  display: flex; align-items: flex-start; gap: 8px; width: fit-content; max-width: 100%;
  padding: 5px 10px; color: var(--muted); background: var(--raised); border-radius: 6px;
  margin-top: 8px;
}
.reference svg { margin-top: 3px; }
button.reference { color: var(--accent); border-color: transparent; text-align: left; }
#inspection { margin-top: 16px; }
#inspection h3 { margin: 24px 0 8px; }
#inspection .fact { padding: 12px 0; }
.fact .line { flex-wrap: wrap; }
.fact .row { flex-wrap: wrap; gap: 0 16px; }
.fact button.link { text-align: left; }
#reply {
  padding: 12px; margin: 0 var(--pad) var(--pad); border: 1px solid var(--control);
  border-radius: 8px; max-height: 45%; overflow: auto; flex: none;
}
#reply:focus-within { border-color: var(--accent); }
#reply textarea { min-height: 50px; max-height: 150px; }
#reply textarea[name=body] { border: 0; padding: 0; outline: none; }
#reply .line { margin-top: 8px; flex-wrap: wrap; }
#reply .plain { padding-left: 2px; }
#reply [role=alert] { font-size: 13px; margin-top: 8px; }
.outcome { margin: 0 var(--pad) var(--pad); padding: 16px; border-radius: 8px; background: var(--raised); max-height: 40%; overflow: auto; }
.outcome p { margin-top: 6px; }
.outcome .line { flex-wrap: wrap; }
.memory { padding: 0 var(--pad) var(--pad); }
.fact { padding: 18px 0; border-bottom: 1px solid var(--rule); }
.fact p { margin: 6px 0; }
.fact .sub { display: block; }
.fact code { font-size: 14px; }
dialog {
  border: none; color: inherit; border-radius: 16px; padding: var(--pad);
  width: min(540px, calc(100vw - 24px)); max-width: none; max-height: 92dvh;
}
dialog::backdrop { background: rgb(14 21 24 / .36); }
dialog form, #archive[open] { display: grid; gap: 16px; }
label { display: block; font-size: 14px; font-weight: 520; }
label :is(textarea, select, input) { display: block; margin: 6px 0 0; width: 100%; font-size: 14px; font-weight: 400; }
label .sub { display: inline-block; font-weight: 400; }
.fields { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.check { display: flex; gap: 8px; align-items: baseline; font-weight: 400; }
.check input { width: auto; flex: none; accent-color: var(--accent); }
#previous { padding: 12px; background: var(--raised); border-radius: 8px; }
#archive { width: min(680px, calc(100vw - 24px)); grid-template-rows: auto auto auto auto; }
#archive form { display: flex; gap: 8px; }
#archive button { flex: none; }
#results { overflow-y: auto; max-height: 52dvh; }
#results .row { flex-wrap: wrap; }
#teamDialog, #resumeDialog { width: min(680px, calc(100vw - 24px)); }
#teamTitle:focus, #resumeTitle:focus { outline: none; }
#teamStatus { margin: 4px 0 16px; }
#teamList > section { border-top: 1px solid var(--edge); }
.team-task {
  width: 100%; display: grid; grid-template-columns: 1fr 150px 1fr auto; text-align: left;
  gap: 12px; padding: 12px 8px; border: none; font-size: 14px; min-height: 48px;
}
.team-task:enabled:hover, .team-task[aria-expanded=true] { background: var(--raised); }
.team-task[aria-expanded=true] svg { transform: rotate(180deg); }
.team-task .sub { display: block; }
#teamDetail { padding: 12px 8px 20px; }
#teamDetail dl { display: grid; grid-template-columns: auto 1fr; gap: 8px 16px; margin: 12px 0 0; }
#teamDetail dt { color: var(--muted); }
#teamDetail dd { margin: 0; }
#resumePicker, #resumeStatus, #resumeRetry, #resumeDialog [role=alert] { margin-top: 16px; }
#resumeStatus.status { font-size: 15px; font-weight: 600; }
#resumeReport section { margin-top: 16px; border-top: 1px solid var(--edge); padding-top: 16px; }
#resumeReport p, #resumeReport article { margin-top: 6px; }
#resumeReport dl {
  display: grid; grid-template-columns: auto 1fr auto 1fr; gap: 6px 12px;
  margin: 12px 0 0; align-items: baseline;
}
#resumeReport dd { margin: 0; }
#resumeReport dd:last-child { grid-column: 2 / -1; }
#resumeReport .line { flex-wrap: wrap; }
#resumeReport article + article { margin-top: 12px; }
#resumeReport summary { cursor: pointer; width: fit-content; padding-block: 4px; }
#resumeReport dd summary { margin-block: -4px; }
#resumeBrief {
  margin: 8px 0 0; padding: 12px; border-radius: 8px; background: var(--raised);
  font: 13px/1.6 ui-monospace, monospace; overflow-wrap: anywhere; user-select: all;
}
#resumeBrief:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
#copyBrief { flex: none; }
@media (max-width: 1080px) {
  :root { --side: 234px; --pad: 20px; }
  #detail { display: flex; flex-direction: column; }
  #details { order: -1; border: 0; border-bottom: 1px solid var(--rule); padding: 0 var(--pad); max-height: 40%; flex: none; }
  #details summary { display: list-item; cursor: pointer; color: var(--muted); padding: 10px 0; }
  #details[open] { padding-bottom: var(--pad); }
  #conversation { flex: 1; }
  .heading { max-height: 30%; overflow: auto; }
  .heading h2 { font-size: 20px; }
}
@media (max-width: 700px) {
  :root { --pad: 16px; }
  body { background: var(--paper); }
  header { display: flex; gap: 4px; padding: 0 12px 0 16px; background: var(--ground); }
  h1 { flex: 1; }
  #search { background: transparent; border: 0; }
  #search span, kbd, #identity .ellipsis { display: none; }
  #workspace { display: block; padding: 0; }
  main, aside { height: 100%; border-radius: 0; border: none; }
  aside { padding: 0 var(--pad); }
  #filter { background: transparent; }
  #back { display: flex; flex: none; padding-left: var(--pad); align-self: flex-start; }
  .project-actions { display: flex; flex-wrap: wrap; }
  .project-actions button { flex: auto; min-height: 44px; }
  #teamDialog button { min-height: 44px; }
  #teamDialog .cancel { min-width: 44px; }
  .team-task { grid-template-columns: 1fr auto auto; gap: 4px 8px; }
  .team-task > .sub { grid-column: 1 / 3; }
  .team-task svg { grid-area: 1 / 3 / 3 / 4; }
  #teamDetail dl { grid-template-columns: 1fr; gap: 2px; }
  #teamDetail dd { margin-bottom: 6px; }
  #resumeReport dl { grid-template-columns: auto 1fr; }
  #resumeReport summary { padding-block: 13px; }
  #askBoth:enabled { background: var(--ink); color: var(--paper); border-color: var(--ink); }
  .live { padding-block: 8px; }
  .live strong { font-size: 13px; }
  #backgroundRun { justify-content: space-between; }
  body:not(.reading) main, body.reading aside { display: none; }
  .scope { padding-left: 0; }
  .thread[aria-current=true] { background: transparent; }
  .thread + .thread { border-top: 1px solid var(--rule); }
  button, select { min-height: 44px; font-size: 14px; }
  input, textarea, label :is(textarea,select,input) { font-size: 16px; }
  .heading { padding-top: 4px; }
  #reply { margin: 0 12px 12px; padding: 8px; }
  #reply .line { margin-top: 0; }
  #reply .row { gap: 4px; }
  #reply .plain { font-size: 13px; }
  .message { gap: 8px; }
  #details summary { padding: 12px 0; }
  .thread { padding-block: 16px; }
  .thread strong { font-size: 16px; }
}
@media (max-height: 570px) {
  body { height: auto; }
  #workspace { min-height: 80vh; }
  #reply, .outcome, .heading, #details { max-height: none; }
}
"""

JS = r"""'use strict';

const $ = id => document.getElementById(id);
const token = new URLSearchParams(location.hash.slice(1)).get('token');
const narrow = matchMedia('(max-width: 700px)');
const compact = matchMedia('(max-width: 1080px)');
const drafts = new Map();
let home, thread, memory = false, busy = false, epoch = 0;

async function api(action, payload = {}) {
  if (!token) throw Error('Open the full workspace link printed by Tracecraft.');
  const r = await fetch('/api', {
    method: 'POST', credentials: 'omit', cache: 'no-store', redirect: 'error',
    headers: {'Content-Type': 'application/json', 'X-Tracecraft': token},
    body: JSON.stringify({action, ...payload})
  });
  const data = await r.json();
  if (!r.ok) throw Error(data.error || 'Could not complete this request.');
  return data;
}

// Serialize navigation and writes so a late reply cannot replace a newer view.
async function run(task, scope = null) {
  if (busy) return;
  epoch++; // Discard any status poll started before this operation.
  busy = true;
  $('filter').disabled = true;
  const feedback = scope?.querySelector('[role=alert]') || $('feedback');
  $('feedback').hidden = true;
  feedback.textContent = '';
  document.body.setAttribute('aria-busy', 'true');
  $('refresh').disabled = true;
  // Inert dialogs would also disable their independent live Stop control.
  const pending = scope?.tagName === 'DIALOG'
    ? scope.querySelectorAll(':scope > :not(.live, [role=alert])')
    : scope ? [scope] : [];
  pending.forEach(node => node.inert = true);
  try {
    await task();
  } catch (error) {
    const out = feedback.isConnected && !feedback.closest('dialog:not([open])') ? feedback : $('feedback');
    out.hidden = false;
    out.textContent = error.message || 'Request failed. Refresh and try again.';
  } finally {
    pending.forEach(node => node.inert = false);
    $('refresh').disabled = false;
    document.body.removeAttribute('aria-busy');
    $('filter').disabled = !home;
    busy = false;
  }
}

// All project values, including citations, are text. Never load a referenced URL.
function el(tag, cls, ...children) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.append(...children);
  return node;
}
const span = (text, cls = '') => el('span', cls, text);
const paths = {
  team: 'M14 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M12 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M16 3a4 4 0 0 1 0 8m2 4a4 4 0 0 1 4 4v2',
  expand: 'M6 9l6 6 6-6',
  resume: 'M3 4v6h6M3 10a9 9 0 1 1 1 7M12 7v5l3 2',
  search: 'M16 16l5 5M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0',
  threads: 'M7 17l-4 4V6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2zM8 9h8M8 12h5',
  memory: 'M4 4a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0 0 4h13M4 4v16M9 8h6M9 12h3M17 18v4',
  plus: 'M12 4v16M4 12h16', close: 'M5 5l14 14M5 19L19 5',
  back: 'M20 12H4m7-7-7 7 7 7', send: 'M12 20V4m-7 7 7-7 7 7',
  refresh: 'M20 4v6h-6M4 20v-6h6M20 10a8 8 0 0 0-15-2M4 14a8 8 0 0 0 15 2',
  ask: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9 9a3 3 0 1 1 4 3l-1 1v1M12 17h.01',
  review: 'M3 6v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2M8 12l3 3 5-6',
  discuss: 'M3 4h14v11H8l-5 4zM17 8h4v13l-4-3h-6',
  ref: 'M10 14a5 5 0 0 0 7 0l4-4a5 5 0 0 0-7-7l-2 2M14 10a5 5 0 0 0-7 0l-4 4a5 5 0 0 0 7 7l2-2'
};
function icon(name, size = 16) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  const path = document.createElementNS(ns, 'path');
  path.setAttribute('d', paths[name]);
  svg.append(path);
  for (const [k, v] of Object.entries({
    viewBox: '0 0 24 24', width: size, height: size, stroke: 'currentColor',
    fill: 'none', 'stroke-width': 1.8, 'stroke-linecap': 'round',
    'stroke-linejoin': 'round', 'aria-hidden': true
  })) svg.setAttribute(k, v);
  return svg;
}
document.querySelectorAll('[data-icon]').forEach(b => b.prepend(icon(b.dataset.icon)));

function button(text, action, cls = '', symbol) {
  const b = el('button', cls, text);
  b.type = 'button';
  b.onclick = action;
  if (symbol) b.prepend(icon(symbol));
  return b;
}
function avatar(name) {
  const i = home.agent === name ? 0 : 1 + [...name].reduce((n,c) => n + c.codePointAt(0), 0) % 4;
  const a = span(name.slice(0, 2), 'avatar tone' + i);
  a.title = name;
  a.setAttribute('aria-hidden', 'true');
  return a;
}
function stamp(value, short = false) {
  if (!value) return span('—', 'sub');
  const d = new Date(value);
  if (!Number.isFinite(+d)) return span('—', 'sub');
  const today = d.toDateString() === new Date().toDateString();
  const day = d.toLocaleDateString(undefined, {month: 'short', day: 'numeric'});
  const time = d.toLocaleTimeString(undefined, {hour: '2-digit', minute: '2-digit'});
  const node = el('time', '', today ? time : short ? day : day + ' · ' + time);
  node.dateTime = d.toISOString();
  node.title = d.toLocaleString();
  return node;
}
function mode(t) {
  return el('span', 'mode', icon(t.mode, 14), {ask:'Ask', discuss:'Discuss', review:'Review'}[t.mode]);
}
function status(t) {
  return span({open:'Open', exhausted:'At limit', resolved:'Resolved'}[t.status], 'status ' + t.status);
}

// Only the explicit confirmation in the live dialog starts an agent.
const providers = {claude: 'Claude Code', codex: 'Codex'};
let job = null;
let stopping = false;
function eligible(t) {
  return home?.live && !home.demo && t?.owner === home.agent &&
    !Object.hasOwn(providers, t.owner) && t.participants.includes('claude') && t.participants.includes('codex');
}
function running(state = job) {
  return state?.status === 'running' || state?.status === 'stopping';
}
function blocked(t) {
  return running() && job.id === t?.id;
}
function speaker(name) {
  return name === 'you' ? 'You' : Object.hasOwn(providers, name) ? providers[name] : name;
}
function stopButton() {
  const id = job.id;
  // Stop remains available while a navigation, search or import is pending.
  const b = button('Stop', async () => {
    if (stopping || !running() || job.id !== id) return;
    stopping = true;
    epoch++;
    paintLive();
    try {
      const state = await api('live_stop', {id});
      if (job?.id === id && running()) job = state;
    } catch (error) {
      const out = document.querySelector('dialog[open] [role=alert]') || $('feedback');
      out.hidden = false;
      out.textContent = error.message || 'Could not stop the discussion. Try again.';
    } finally {
      stopping = false;
      paintLive();
    }
  }, 'stop');
  b.disabled = stopping || job.status === 'stopping';
  return b;
}
function paintLive() {
  for (const dialog of document.querySelectorAll('dialog')) {
    dialog.querySelector('.live')?.remove();
    if (running()) {
      const label = stopping || job.status === 'stopping' ? 'Stopping discussion…' : 'Live discussion';
      dialog.prepend(el('div', 'live', span(label), stopButton()));
    }
  }
  const background = $('backgroundRun');
  const offscreen = memory || job?.id !== thread?.id ||
    (narrow.matches && !document.body.classList.contains('reading'));
  background.hidden = !(running() && offscreen);
  $('askBoth').disabled = running();
  const current = blocked(thread);
  if (!background.hidden) {
    const id = job.id;
    const found = home.threads.find(t => t.id === id);
    const go = button('', () => run(() => read(id)), 'link', 'discuss');
    go.append(span('Return to ' + (found?.subject || 'live discussion'), 'ellipsis'));
    background.replaceChildren(go, stopButton());
  }
  const live = $('live');
  if (!live) return;
  const state = job?.id === thread.id ? job : null;
  const active = current && job.active;
  const answered = thread.messages.some(m => m.provider);
  const headline = {
    idle: 'Claude Code and Codex',
    running: active ? speaker(active) + ' is replying' : 'Starting discussion…',
    stopping: 'Stopping discussion…',
    stopped: 'Discussion stopped',
    complete: answered && thread.head !== state?.head ? 'Ready for another round' : 'Discussion complete',
    error: 'Discussion interrupted'
  }[state?.status || 'idle'];
  const summary = el('div', '', el('strong', current ? 'speaker' : '', headline));
  if (state?.turns) {
    summary.append(span(state.completed + ' of ' + state.turns + ' turns complete' +
      (current ? ' · Stop to join in' : ''), 'sub'));
  }
  if (state?.error) summary.append(el('p','notice',state.error));
  live.replaceChildren(summary);
  if (current) live.append(stopButton());
  else if (thread.status === 'open') {
    const start = button(answered ? 'Continue' : 'Start live', () => askBoth(thread), 'primary', 'discuss');
    start.disabled = running();
    live.append(start);
  }
  document.querySelectorAll('.save-control').forEach(b => b.disabled = current);
  if ($('reply')) $('reply').oninput();
}

function askBoth(existing = null) {
  if (!home.live || home.demo || busy || running()) return;
  const dialog = $('liveDialog');
  const form = dialog.querySelector('form');
  const f = form.elements;
  form.reset();
  dialog.querySelector('[role=alert]').textContent = '';
  $('liveTitle').textContent = existing ? 'Run Claude Code and Codex' : 'Ask Claude Code and Codex';
  $('question').hidden = f.question.disabled = Boolean(existing);
  $('continuing').hidden = !existing;
  $('continuing').textContent = existing?.subject || '';
  if (existing && drafts.get(existing.id)?.body) {
    $('continuing').append(el('p', 'notice', 'Your draft stays in this browser until you post it.'));
  }
  const limit = Math.min(existing?.remaining ?? 6, 6);
  f.turns.replaceChildren(...Array.from({length: limit}, (_, i) => new Option(i + 1, i + 1)));
  f.turns.value = String(Math.min(limit, 2));
  f.first.value = existing?.messages.at(-1)?.provider === 'claude' ? 'codex' : 'claude';
  function preview() {
    const order = f.first.value === 'claude' ? ['Claude Code', 'Codex'] : ['Codex', 'Claude Code'];
    $('turnOrder').textContent = Array.from({length: Number(f.turns.value)}, (_, i) => order[i%2]).join(' → ');
  }
  f.first.onchange = f.turns.onchange = preview;
  preview();
  form.onsubmit = e => {
    e.preventDefault();
    run(async () => {
      if (running()) throw Error('Stop the current discussion first.');
      let target = existing;
      if (!target) {
        const body = f.question.value.trim();
        if (!body) throw Error('Enter a question to discuss.');
        const subject = [...body.replace(/\s+/g, ' ')].slice(0, 90).join('');
        target = await api('create', {mode:'discuss', participants:['claude','codex'],
          budget:10, subject, body, evidence:[]});
        await afterWrite(target);
      }
      dialog.close();
      job = await api('live_start', {id: target.id, head: target.head,
        turns: Number(f.turns.value), first: f.first.value});
      paintLive();
    }, form);
  };
  dialog.showModal();
}
$('askBoth').onclick = () => askBoth();
narrow.onchange = () => { if (home) paintLive(); };

function matches(t) {
  return $('filter').value === 'all' || $('filter').value === t.status;
}
function renderQueue() {
  $('threads').setAttribute('aria-pressed', !memory);
  $('memory').setAttribute('aria-pressed', memory);
  const list = home.threads.filter(matches);
  if (!list.length) {
    const note = home.threads.length ? 'No threads match this filter.' : 'Start a thread to invite another agent.';
    $('queue').replaceChildren(el('p', 'empty', note));
    return;
  }
  $('queue').replaceChildren(...list.map(t => {
    const b = button('', () => run(() => read(t.id)), 'thread');
    b.title = t.subject;
    b.setAttribute('aria-current', !memory && t.id === thread?.id);
    b.append(el('span', 'line', mode(t), stamp(t.updated_at, true)), el('strong', '', t.subject),
      el('span', 'line', span(t.participants.join(', '), 'ellipsis sub'), status(t)));
    return b;
  }));
}

function memoryStatus(item) {
  if (item.state === 'confirmed') return span('Confirmed', 'status confirmed');
  const label = {decision:'Decision', failure:'Failed approach', constraint:'Constraint', finding:'Finding'};
  return span('Candidate · ' + label[item.kind], item.kind === 'failure' ? 'status notice' : 'status');
}

function renderMemory() {
  const rows = el('div', 'memory scroll');
  for (const warning of home.warnings) rows.append(el('div', 'fact notice',
    el('code', '', warning.key), ' · ', warning.reason.replaceAll('_', ' ')));
  for (const item of home.decisions) {
    const row = el('article', 'fact',
      el('div', 'line', el('code', '', item.key), memoryStatus(item)),
      el('p', 'prose', item.value));
    const actions = el('div','row');
    for (const ref of item.sources || (item.source ? [item.source] : [])) {
      const id = /^thread:([\w-]+)#/.exec(ref)?.[1];
      const source = home.threads.find(t => t.id === id);
      actions.append(source ? button(source.subject, () => run(() => read(id)), 'link', 'threads')
                        : span(ref, 'sub'));
    }
    if (item.state === 'confirmed') actions.append(button('Check impact', () => inspectImpact(item.key), 'link','review'));
    row.append(actions);
    rows.append(row);
  }
  if (!rows.childElementCount) rows.append(el('p', 'empty', 'Resolve a thread to save its decision here.'));
  $('view').replaceChildren(el('div', 'heading',
    el('h2', '', 'Project memory'), el('p', 'sub', 'Check the source before using a candidate.')), rows);
}

function renderDetails(t) {
  const details = el('details');
  details.id = 'details';
  details.open = !compact.matches;
  const usage = t.budget - t.remaining;
  details.append(el('summary', '', t.participants.length + ' participants · ' + usage + ' of ' + t.budget + ' replies'));
  const people = el('section', '', el('h3', '', 'Participants'));
  for (const name of t.participants) {
    const count = t.messages.filter(m => m.author === name).length;
    const label = name === t.owner ? 'Owner' : count ? count === 1 ? '1 reply' : count + ' replies' : 'No reply';
    const display = eligible(t) ? speaker(name) : name;
    people.append(el('div', 'row person', avatar(name), el('strong', '', display), span(label,'count')));
  }
  const track = el('div', 'track');
  track.setAttribute('aria-hidden', 'true');
  for (let n = 0; n < t.budget; n++) track.append(span('', n < usage ? 'used' : ''));
  details.append(people, el('section', '', el('h3', '', 'Reply limit'), track,
      span(usage + ' of ' + t.budget + ' replies used', 'sub')),
    el('section', '', el('h3', '', 'Thread ID'), el('code', '', t.id)));
  if (t.suggestions?.length && !t.resolution) {
    const suggestions = el('section', '', el('h3', '', 'Memory suggestions'));
    for (const [i,s] of t.suggestions.entries()) {
      const row = el('div', 'suggestion', el('code', '', s.key),
                     el('div', '', memoryStatus(s)), el('p', '', s.value));
      if (t.owner === home.agent) row.append(button('Review suggestion', () => saveDecision(i), 'link save-control'));
      suggestions.append(row);
    }
    details.append(suggestions);
  }
  return details;
}

function message(m) {
  const generated = Object.hasOwn(providers, m.provider);
  const author = generated ? speaker(m.provider) : m.author === 'you' ? 'You' : m.author;
  const byline = el('div', 'row', el('strong', '', author), stamp(m.created_at));
  if (generated) {
    const source = span('Live reply', 'status open');
    if (m.model) source.title = m.model;
    byline.append(source);
  }
  const note = el('div', '', byline, el('p', 'prose', m.body));
  for (const ref of m.evidence) {
    const cite = /^(session|thread|decision|local):/.test(ref)
      ? button('', () => inspectEvidence(ref), 'reference')
      : el('div','reference');
    cite.append(icon('ref', 14), el('code', '', ref));
    note.append(cite);
  }
  return el('article', 'message', avatar(m.author), note);
}

function conversation(t) {
  const messages = el('div', 'scroll', ...t.messages.map(message));
  messages.id = 'messages';
  const body = el('div');
  body.id = 'conversation';
  if (eligible(t) && t.status === 'open') {
    const live = el('div', 'live');
    live.id = 'live';
    body.append(live);
  }
  body.append(messages);
  const r = t.resolution;
  if (r) {
    body.append(el('section', 'outcome', el('div', 'line',
      span(r.current ? 'Current decision' : 'No longer current', r.current ? 'status confirmed' : 'status notice'),
      stamp(r.created_at)), el('p', '', el('code', '', r.key)), el('p', 'prose', r.value)));
  } else if (t.status === 'exhausted') {
    const note = el('div', 'outcome', 'Reply limit reached. Only ' + t.owner + ' can save the decision.');
    const draft = drafts.get(t.id);
    if (draft?.body || draft?.refs) note.append(el('p', 'sub', 'Unsent draft'),
      el('p', 'prose', [draft.body, draft.refs].filter(Boolean).join('\n')));
    body.append(note);
  } else body.append(composer(t));
  return body;
}

function render() {
  renderQueue();
  if (memory) {
    renderMemory();
    return paintLive();
  }
  if (!thread) {
    if (home.live && !home.threads.length) {
      $('view').replaceChildren(el('section', 'live-empty',
        el('h2','','Discuss a question with Claude Code and Codex'),
        el('p','','Pick who speaks first and how many turns they take. You can stop the exchange, reply and continue.'),
        button('Start a discussion', () => askBoth(), 'primary', 'discuss')));
    } else {
      $('view').replaceChildren(el('div','heading',el('h2','','Threads')),
        el('div','empty',home.threads.length ? 'Choose a thread from the queue.' :
          'Ask a question, request a review or discuss a decision with your agents.'));
    }
    return paintLive();
  }
  const row = el('div', 'line', el('h2', '', thread.subject));
  if (!thread.resolution && thread.owner === home.agent)
    row.append(button('Save decision', () => saveDecision(), 'save-control', 'memory'));
  const tags = el('div','row',mode(thread),status(thread));
  if (home.demo) tags.append(span('Synthetic demo', 'sub'));
  const heading = el('div','heading',row,el('div','line',tags,stamp(thread.updated_at)));
  const detail = el('div', '', conversation(thread), renderDetails(thread));
  detail.id = 'detail';
  $('view').replaceChildren(heading, detail);
  paintLive();
}
compact.onchange = () => { if ($('details')) $('details').open = !compact.matches; };

async function read(id, reveal = true) {
  const listed = home.threads.find(t => t.id === id);
  const watch = running() ? job.id : eligible(listed) ? id : null;
  if (watch) job = await api('live_status', {id: watch});
  const next = id ? await api('show', {id}) : null;
  if (next) home.threads = home.threads.map(t => t.id === id ? next : t);
  memory = false;
  thread = next;
  if (thread && !matches(thread)) $('filter').value = 'all';
  if (reveal) document.body.classList.add('reading');
  render();
}
async function refresh() {
  const initial = !home;
  home = await api('home');
  if (home.live && home.active_thread) job = await api('live_status', {id: home.active_thread});
  $('project').textContent = home.project;
  $('backend').textContent = ({hf:'Hugging Face', s3:'S3', local:'Local'})[home.backend] + ' storage';
  if (home.demo) $('backend').append(' · Synthetic demo');
  if (home.live) $('backend').append(' · Live agents');
  $('askBoth').hidden = !home.live || home.demo;
  $('identity').replaceChildren(avatar(home.agent), span(home.agent, 'ellipsis'));
  $('team').disabled = $('resume').disabled = $('memory').disabled = $('new').disabled = $('search').disabled = false;
  if (memory) return render();
  const list = home.threads.filter(matches);
  const selected = list.find(t => t.id === (thread?.id || home.active_thread)) || list[0];
  try {
    const reveal = initial && eligible(selected) && (home.active_thread || list.length === 1);
    await read(selected?.id, Boolean(reveal));
  } catch (error) {
    thread = null;
    render();
    throw error;
  }
}
$('refresh').onclick = () => run(refresh);
$('memory').onclick = () => {
  if (busy) return;
  memory = true;
  document.body.classList.add('reading');
  render();
};
function toQueue() {
  if (busy) return;
  memory = false;
  document.body.classList.remove('reading');
  if (home) render();
}
$('threads').onclick = $('back').onclick = toQueue;
$('filter').onchange = () => run(() => read(home.threads.find(matches)?.id, false));

async function afterWrite(result) {
  home.threads = [result, ...home.threads.filter(t => t.id !== result.id)];
  memory = false;
  thread = result;
  $('filter').value = 'all';
  document.body.classList.add('reading');
  render();
  if ($('messages')) $('messages').scrollTop = $('messages').scrollHeight;
  if (result.resolution) {
    home = await api('home');
    renderQueue();
  }
}

// Poll the loopback runner only. Do not reload the archive, replace an open
// composer, send user input, or launch an agent in the background.
let watchUntil = Date.now() + 300000;
function watchAgain() { watchUntil = Date.now() + 300000; }
document.addEventListener('visibilitychange', watchAgain);
document.addEventListener('pointerdown', watchAgain);
document.addEventListener('keydown', watchAgain);
async function watchLive() {
  if (!running() && Date.now() > watchUntil) return;
  const id = running() ? job.id : !memory && eligible(thread) && thread.status === 'open' ? thread.id : null;
  if (!id || busy || stopping || document.hidden) return;
  const started = epoch;
  try {
    const state = await api('live_status', {id});
    if (busy || started !== epoch || JSON.stringify(job) === JSON.stringify(state)) return;
    const changed = state.head && (thread?.id !== id || state.head !== thread.head);
    const latest = changed || (running() && !running(state)) ? await api('show', {id}) : null;
    if (busy || started !== epoch) return;
    job = state;
    if (latest) {
      home.threads = [latest, ...home.threads.filter(t => t.id !== id)];
      renderQueue();
      if (thread?.id === id && thread.head !== latest.head) {
        thread = latest;
        if (memory) return paintLive();
        if (thread.status !== 'open') {
          render();
          $('messages').scrollTop = $('messages').scrollHeight;
          return;
        }
        const list = $('messages');
        const follow = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
        list.replaceChildren(...thread.messages.map(message));
        const details = renderDetails(thread);
        details.open = $('details').open;
        $('details').replaceWith(details);
        document.querySelector('.heading time')?.replaceWith(stamp(thread.updated_at));
        if (follow) list.scrollTop = list.scrollHeight;
      }
    }
    paintLive();
  } catch (error) {
    if (busy || started !== epoch) return;
    $('feedback').hidden = false;
    $('feedback').textContent = 'Live status unavailable. Refresh to check the thread.';
  }
}
async function poll() {
  await watchLive();
  setTimeout(poll, 2000);
}

function evidence(text) {
  const refs = text.split('\n').map(x => x.trim()).filter(Boolean);
  if (refs.length > 4 || refs.some(ref => ref.length > 240))
    throw Error('Use up to four references, each at most 240 characters.');
  return refs;
}
function composer(t) {
  const form = el('form');
  form.id = 'reply';
  const draft = drafts.get(t.id) || {};
  const body = el('textarea');
  body.setAttribute('aria-label', 'Reply');
  body.name = 'body';
  body.placeholder = home.agent === 'you' ? 'Write a reply…' : 'Reply as ' + home.agent + '…';
  body.required = true;
  body.maxLength = 2048;
  body.value = draft.body || '';
  const refs = el('textarea');
  refs.name = 'evidence';
  refs.setAttribute('aria-label', 'Reply evidence');
  refs.placeholder = 'Up to four references, one per line';
  refs.value = draft.refs || '';
  refs.hidden = !refs.value;
  const attach = button('Evidence', () => {
    refs.hidden = !refs.hidden && !refs.value.trim();
    if (!refs.hidden) refs.focus();
  }, 'plain', 'ref');
  const send = el('button','primary',icon('send'),'Reply');
  send.title = 'Ctrl or ⌘ + Enter';
  const error = el('p');
  error.setAttribute('role', 'alert');
  form.append(body, refs, error, el('div', 'line',
    el('div','row',attach, button('Find in archive', openArchive, 'plain', 'search')), send));
  form.oninput = () => {
    drafts.set(t.id, {body: body.value, refs: refs.value});
    send.disabled = blocked(t) || !body.value.trim();
  };
  send.disabled = !body.value.trim();
  body.onkeydown = e => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      form.requestSubmit();
    }
  };
  form.onsubmit = e => {
    e.preventDefault();
    if (blocked(t) || thread?.id !== t.id) return;
    run(async () => {
      const next = await api('reply', {id:t.id, head:thread.head, body:body.value.trim(), evidence:evidence(refs.value)});
      drafts.delete(t.id);
      await afterWrite(next);
    }, form);
  };
  return form;
}

for (const b of document.querySelectorAll('.cancel')) b.onclick = () => b.closest('dialog').close();
const createForm = $('newThread').querySelector('form');
const fields = createForm.elements;
fields.mode.onchange = () => {
  const ask = fields.mode.value === 'ask';
  fields.evidence.required = fields.mode.value === 'review';
  fields.participants.placeholder = ask ? 'claude' : 'claude, codex, hermes';
  $('inviteHint').textContent = ask ? 'Ask one agent.' : 'Invite up to eight agents, separated by commas.';
  $('evidenceHint').textContent = fields.evidence.required ? 'Required for review' : 'Optional';
};
$('new').onclick = () => {
  if (busy) return;
  if (home.live && !fields.participants.value) {
    fields.mode.value = 'discuss';
    fields.participants.value = 'claude, codex';
    fields.budget.value = '10';
  }
  fields.mode.onchange();
  $('newThread').querySelector('[role=alert]').textContent = '';
  $('newThread').showModal();
};
createForm.onsubmit = e => {
  e.preventDefault();
  run(async () => {
    const result = await api('create', {
      mode: fields.mode.value, subject: fields.subject.value.trim(), body: fields.body.value.trim(),
      participants: fields.participants.value.trim().split(/[\s,]+/).filter(Boolean),
      budget: Number(fields.budget.value), evidence: evidence(fields.evidence.value)
    });
    $('newThread').close();
    createForm.reset();
    await afterWrite(result);
  }, createForm);
};

function saveDecision(selected = -1) {
  if (busy || blocked(thread)) return;
  const t = thread;
  const dialog = $('decision');
  const form = dialog.querySelector('form');
  const f = form.elements;
  form.reset();
  dialog.querySelector('[role=alert]').textContent = '';
  $('decisionNote').textContent = 'Resolve “' + t.subject + '” and record the outcome in project memory.';
  const choices = t.suggestions || [];
  $('suggestions').hidden = !choices.length;
  f.suggestion.replaceChildren(new Option('Write my own decision', '-1'),
    ...choices.map((s,i) => new Option(s.kind + ' · ' + s.key + ' · ' + s.value, i)));
  let existing;
  function update() {
    existing = home.decisions.find(d => d.key === f.key.value.trim() && d.state === 'confirmed');
    const readOnly = existing && (home.backend === 'hf' || !existing.version);
    form.querySelector('[type=submit]').disabled = Boolean(readOnly);
    $('previous').hidden = !existing;
    $('oldValue').textContent = existing?.value || '';
    $('confirmText').textContent = existing ? 'I confirm the new value replaces this decision.' :
      'I checked the evidence and confirm this decision.';
    if (readOnly) $('confirmText').textContent = 'Choose a new key. This decision cannot be replaced from a thread.';
    f.confirm.disabled = Boolean(readOnly);
    f.confirm.checked = false;
  }
  f.key.oninput = f.value.oninput = update;
  f.suggestion.onchange = () => {
    const choice = choices[f.suggestion.value];
    f.key.value = choice?.key || '';
    f.value.value = choice?.value || '';
    update();
  };
  f.suggestion.value = String(selected);
  f.suggestion.onchange();
  form.onsubmit = e => {
    e.preventDefault();
    run(async () => {
      if (blocked(t)) throw Error('Stop the discussion before saving a decision.');
      if (f.value.value.trim().includes('\n')) throw Error('Keep the decision on one line.');
      const next = await api('resolve', {id: t.id, head: t.head, key: f.key.value.trim(),
        value: f.value.value.trim(), replace: Boolean(existing), version: existing?.version ?? null});
      dialog.close();
      drafts.delete(t.id);
      await afterWrite(next);
    }, form);
  };
  dialog.showModal();
}

function resumeBrief(data) {
  const title = el('h3', '', 'Handoff brief');
  title.id = 'briefTitle';
  const section = el('section');
  if (!data.brief) {
    section.append(title, el('p', 'sub', 'No brief available.'));
    return section;
  }
  const text = el('pre', 'prose', data.brief);
  text.id = 'resumeBrief';
  text.tabIndex = 0;
  text.setAttribute('role', 'region');
  text.setAttribute('aria-labelledby', title.id);
  const feedback = el('p', 'sub');
  feedback.setAttribute('role', 'status');
  const copy = button('Copy brief', async () => {
    copy.disabled = true;
    feedback.textContent = 'Copying…';
    try {
      await navigator.clipboard.writeText(data.brief);
      feedback.textContent = 'Brief copied.';
    } catch {
      feedback.textContent = 'Clipboard unavailable. Select and copy the brief manually.';
      if (text.isConnected && $('resumeDialog').open) {
        text.focus();
        document.getSelection()?.selectAllChildren(text);
      }
    } finally {
      copy.disabled = false;
    }
  }, 'primary');
  copy.id = 'copyBrief';
  const heading = el('div', 'row', title);
  if (data.used != null && data.budget != null)
    heading.append(span(data.used + ' of ' + data.budget + ' bytes', 'sub'));
  section.append(el('div', 'line', heading, copy));
  if (data.omitted > 0) section.append(el('p', 'notice',
    data.omitted + (data.omitted === 1 ? ' line omitted' : ' lines omitted') + ' to fit the byte limit.'));
  section.append(text, feedback);
  return section;
}

function renderResume(data) {
  const state = $('resumeStatus');
  const labels = {
    ready: 'Ready to resume', verify: 'Verify before resuming', blocked: 'Blocked',
    owned: 'Already claimed', done: 'Done'
  };
  state.textContent = Object.hasOwn(labels, data.state) ? labels[data.state] : 'Unknown state';
  state.className = 'status ' + (['ready', 'done'].includes(data.state) ? 'confirmed' : 'notice');
  const report = $('resumeReport');
  const words = value => (value || 'unknown').replaceAll('_', ' ');
  const reasons = data.reasons || [];
  if (data.guidance) report.append(el('p', '', data.guidance));
  else if (reasons.length) {
    const first = words(reasons[0]);
    report.append(el('p', '', first[0].toUpperCase() + first.slice(1) + '.'));
  }
  if (reasons.length > 1) report.append(el('details', 'sub',
    el('summary', '', 'Diagnostic codes (' + reasons.length + ')'),
    ...reasons.map(reason => el('p', '', el('code', '', reason)))));
  if (data.blocked_by?.length)
    report.append(el('p', '', 'Waiting for ', el('code', '', data.blocked_by.join(', '))));
  const revision = el('dd');
  const check = data.revision_check ? ' · ' + words(data.revision_check) : '';
  if (/^(?:[a-f\d]{40}|[a-f\d]{64})$/i.test(data.revision)) {
    revision.append(el('details', '',
      el('summary', '', el('code', '', data.revision.slice(0, 8)), check),
      el('code', '', data.revision)));
  } else revision.append(el('code', '', data.revision || '—'), check);
  report.append(el('dl', '',
    el('dt', 'sub', 'Owner'), el('dd', '', data.owner || '—'),
    el('dt', 'sub', 'Next agent'), el('dd', '', data.next_agent || '—'),
    el('dt', 'sub', 'Git revision'), revision));
  const action = data.state === 'ready' && data.next_action;
  if (data.note && data.note !== action) report.append(el('p', 'prose',
    el('strong', '', data.kind === 'task' ? 'Task brief · ' : 'Handoff note · '), data.note));
  if (data.review) report.append(el('p', 'prose', el('strong', '', 'Review · '), data.review));
  if (action) report.append(el('p', 'prose', el('strong', '', 'Proposed action (untrusted) · '), action));
  if (data.evidence) report.append(el('p', 'prose', el('strong', '', 'Reported evidence · '), data.evidence));
  if (data.memory?.length) {
    const decisions = el('section', '', el('h3', '', 'Linked decisions'));
    for (const fact of data.memory) {
      const row = el('article', '', el('div', 'line', el('code', '', fact.key || '—'),
        span(words(fact.state), fact.state === 'unchanged' ? 'sub confirmed' : 'sub notice')));
      if (fact.value != null) row.append(el('p', 'prose', fact.value));
      const thread = /^(thread:[\w-]+#)([a-f\d]{40}|[a-f\d]{64})$/i.exec(fact.source);
      if (fact.source && !thread) row.append(el('p', 'sub', 'Source · ', fact.source));
      if (thread || fact.revision || fact.version) {
        const label = thread ? 'Source · ' + thread[1] + thread[2].slice(0, 8) : 'Decision version';
        const details = el('details', 'sub', el('summary', '', label));
        if (thread) details.append(el('code', '', fact.source));
        if (fact.version && fact.version !== thread?.[2])
          details.append(el('p', '', 'Version · ', el('code', '', fact.version)));
        if (fact.revision) details.append(el('p', '', 'Git revision · ', el('code', '', fact.revision),
          ' · ', words(fact.revision_check)));
        row.append(details);
      }
      decisions.append(row);
    }
    report.append(decisions);
  }
  report.append(resumeBrief(data));
}

// A slow read must not replace a newer selection or reopen a dismissed dialog.
// Keep the picker, Close and live Stop usable throughout remote reads.
let resumeRequest = 0;
async function loadResume(item) {
  const dialog = $('resumeDialog');
  const request = ++resumeRequest;
  const current = () => dialog.open && request === resumeRequest;
  const status = $('resumeStatus');
  const retry = $('resumeRetry');
  const alert = dialog.querySelector('[role=alert]');
  alert.textContent = '';
  retry.hidden = true;
  $('resumeReport').replaceChildren();
  status.className = 'sub';
  try {
    if (!item) {
      $('resumePicker').hidden = true;
      $('resumeLimit').hidden = true;
      status.textContent = 'Finding steps and tasks…';
      const {items, agent, truncated} = await api('resume_list');
      if (!current()) return;
      if (!items?.length) {
        status.textContent = 'No steps or tasks found for ' + (agent || 'this agent') +
          (truncated ? ' in the records checked. The list is incomplete.' : '.');
        return;
      }
      const select = $('resumeItem');
      select.replaceChildren(...items.map(row => new Option(
        (row.kind === 'step' ? 'Step' : 'Task') + ' · ' + row.id +
        (row.status ? ' · ' + row.status.replaceAll('_', ' ') : ''), row.kind + ':' + row.id)));
      select.onchange = () => loadResume(items[select.selectedIndex]);
      $('resumeLimit').hidden = !truncated;
      $('resumePicker').hidden = false;
      item = items[0];
    }
    status.textContent = 'Checking ' + item.kind + '…';
    const data = await api('resume', {kind: item.kind, id: item.id, budget: 768});
    if (current()) renderResume(data);
  } catch (error) {
    if (!current()) return;
    $('resumeReport').replaceChildren();
    status.className = 'sub';
    status.textContent = '';
    alert.textContent = error.message || 'Could not read this handoff.';
    retry.onclick = () => loadResume(item);
    retry.hidden = false;
  }
}
$('resume').onclick = () => {
  if (busy || !home) return;
  $('resumeDialog').showModal();
  return loadResume();
};

function renderTeamDetail(panel, item, data) {
  const fields = el('dl');
  const add = (name, value, cls = '') => fields.append(el('dt', '', name), el('dd', cls, value));
  add('Assignee', data.assignee);
  add('Reviewer', data.reviewer);
  if (item.depends_on.length > 1) add('Depends on', item.depends_on.join(', '));
  if (data.blocked_by.length) add('Blocked by', data.blocked_by.join(', '), 'notice');
  if (data.changed_keys?.length) add('Changed decisions', data.changed_keys.join(', '), 'notice');
  const sub = data.submission;
  if (sub) {
    add('Submission', el('code', '', sub.id));
    add('Git revision', sub.revision ? el('code', '', sub.revision) : 'Not recorded');
    if (sub.revision) add('Local checkout', data.revision_check,
      data.revision_check === 'matches' ? 'confirmed' : 'notice');
    add('Note', sub.note, 'prose');
    add('Evidence', sub.evidence, 'prose');
    if (data.review) add('Review', data.review, 'prose');
  }
  panel.replaceChildren(el('p', 'prose', data.brief), fields);
}

// One expanded task at a time. Switching tasks or refreshing invalidates late replies.
let teamRequest = 0, teamSelection;
function teamRow(item) {
  const {task, status, next_agent, head, depends_on} = item;
  const label = {assigned:'Assigned', in_progress:'In progress', submitted:'Submitted',
    changes_requested:'Changes requested', approved:'Approved'}[status];
  const tone = {approved:'confirmed', submitted:'open', changes_requested:'notice'}[status] || '';
  const name = el('span', '', el('strong', '', task));
  if (depends_on.length) name.append(span(depends_on.length === 1
    ? 'Depends on ' + depends_on[0] : depends_on.length + ' dependencies', 'sub'));
  const toggle = button(name, expand, 'team-task');
  toggle.setAttribute('data-task', task);
  toggle.setAttribute('aria-expanded', 'false');
  toggle.append(span(label, 'status ' + tone), span(next_agent ? 'Next · ' + next_agent : 'Complete', 'sub'),
    icon('expand'));
  const panel = el('div');
  panel.hidden = true;
  panel.setAttribute('role', 'status');

  async function expand() {
    const request = ++teamRequest;
    const previous = teamSelection;
    if (previous) {
      previous.toggle.setAttribute('aria-expanded', 'false');
      previous.toggle.removeAttribute('aria-controls');
      previous.panel.hidden = true;
      previous.panel.id = '';
      previous.panel.replaceChildren();
      teamSelection = null;
      if (previous.toggle === toggle) return;
    }
    teamSelection = {toggle, panel};
    toggle.setAttribute('aria-expanded', 'true');
    toggle.setAttribute('aria-controls', 'teamDetail');
    panel.id = 'teamDetail';
    panel.hidden = false;
    panel.textContent = 'Checking task…';
    const current = () => $('teamDialog').open && request === teamRequest;
    try {
      const data = await api('team_task', {id:task, head});
      if (current()) renderTeamDetail(panel, item, data);
    } catch (error) {
      if (current()) panel.replaceChildren(el('p', 'notice', error.message || 'Could not read task.'));
    }
  }
  return el('section', '', toggle, panel);
}

async function loadTeam() {
  const request = ++teamRequest;
  const dialog = $('teamDialog');
  const status = $('teamStatus');
  const alert = dialog.querySelector('[role=alert]');
  const list = $('teamList');
  const current = () => dialog.open && request === teamRequest;
  teamSelection = null;
  list.replaceChildren();
  alert.textContent = '';
  status.textContent = 'Loading project tasks…';
  $('teamRefresh').disabled = true;
  try {
    const {items} = await api('team_list');
    if (!current()) return;
    const approved = items.filter(t => t.status === 'approved').length;
    status.textContent = items.length ? approved + ' of ' + items.length + ' approved' : 'No tasks in this project.';
    list.replaceChildren(...items.map(teamRow));
  } catch (error) {
    if (!current()) return;
    status.textContent = '';
    alert.textContent = error.message || 'Could not read project tasks.';
  } finally {
    if (current()) $('teamRefresh').disabled = false;
  }
}
$('teamRefresh').onclick = loadTeam;
$('team').onclick = () => {
  if (busy || !home) return;
  $('teamDialog').showModal();
  return loadTeam();
};

const archive = $('archive');
const search = archive.querySelector('form');
function openArchive() {
  if (busy || !home) return;
  archive.querySelector('[role=alert]').textContent = '';
  $('results').replaceChildren();
  search.reset();
  archive.showModal();
  search.elements.query.select();
}
$('search').onclick = openArchive;
document.addEventListener('keydown', e => {
  if (e.key !== '/' || e.metaKey || e.ctrlKey || e.altKey || document.querySelector('dialog[open]') ||
      e.target.matches('input,select,textarea')) return;
  e.preventDefault();
  openArchive();
});

function inspect(title, load) {
  if (busy) return;
  const panel = $('inspection');
  panel.replaceChildren(el('p', 'sub', 'Loading…'));
  $('inspectTitle').textContent = title;
  $('inspect').showModal();
  run(async () => {
    try {
      const content = await load();
      panel.replaceChildren(content);
    } catch (error) {
      panel.replaceChildren();
      throw error;
    }
  }, $('inspect'));
}
function inspectEvidence(ref) {
  inspect('Archived evidence', async () => {
    const {results} = await api('lookup', {ref});
    const body = el('div', '', el('code','sub',ref));
    if (!results.length) body.append(el('p','empty','Reference missing from this local index. Check the source or update the index in Search archive.'));
    for (const r of results) {
      body.append(el('article', 'fact', el('div','line',
        el('strong', '', r.author || r.kind), r.ref === ref ? span('Cited message','status open') : stamp(r.created_at)),
        el('p', 'prose', r.body)));
    }
    return body;
  });
}
function inspectImpact(key) {
  inspect('Decision impact', async () => {
    const result = await api('impact', {key});
    const body = el('div', '', el('code','', key), el('p', 'prose', result.value || 'Decision unavailable.'));
    body.append(el('h3', '', 'Linked tasks'));
    if (!result.tasks.length) body.append(el('p','sub','No linked tasks.'));
    for (const t of result.tasks) body.append(el('div', 'line fact',
      el('div','',el('code','', t.task), span(t.relation + ' · ' + t.status.replaceAll('_',' '), 'sub')),
      t.needs_review ? span('Needs review','status notice') : span('Current','status confirmed')));
    body.append(el('h3', '', 'Handoffs'));
    if (!result.handoffs.length) body.append(el('p','sub','No linked handoffs.'));
    for (const h of result.handoffs) body.append(el('div', 'line fact',
      el('div','',el('code','',h.step),span(h.status, 'sub')),
      h.pin === 'unchanged' ? span('Unchanged','status confirmed') : span('Decision ' + h.pin,'status notice')));
    for (const w of result.warnings) body.append(el('p','notice',w.step + ' · ' + w.warnings.join(', ')));
    return body;
  });
}

function attachRef(ref) {
  const form = $('reply');
  const field = form.elements.evidence;
  const refs = evidence(field.value + '\n' + ref);
  field.value = refs.join('\n');
  field.hidden = false;
  form.oninput();
  archive.close();
  form.elements.body.focus();
}
function resultRow(r) {
  const row = el('article', 'fact', el('div', 'line', el('strong','',r.author || r.kind), stamp(r.created_at)),
    el('p','prose',r.body), el('code','sub',r.ref));
  const context = el('div');
  const more = button('See context', () => run(async () => {
    if (context.childElementCount) {
      context.hidden = !context.hidden;
    } else {
      const {results} = await api('lookup', {ref: r.ref});
      if (!results.length) throw Error('This reference is missing. Update the index and search again.');
      for (const m of results) context.append(el('div','reference',el('div','',
        el('strong','',m.author || m.kind), m.ref === r.ref ? ' · Match' : '', el('p','prose',m.body))));
    }
    more.textContent = context.hidden ? 'See context' : 'Hide context';
  }, archive), 'link');
  const controls = el('div','row',more);
  if (r.kind === 'thread' && home.threads.some(t => t.id === r.source)) {
    controls.append(button('Open thread', () => run(async () => {
      await read(r.source);
      archive.close();
    }, archive), 'link'));
  }
  if ($('reply') && (!narrow.matches || document.body.classList.contains('reading'))) {
    controls.append(button('Add reference to draft', () => run(() => attachRef(r.ref), archive), 'link','ref'));
  }
  row.append(controls,context);
  return row;
}
async function find() {
  const {results} = await api('search', {query: search.elements.query.value.trim()});
  if (results.length) $('results').replaceChildren(...results.map(resultRow));
  else $('results').replaceChildren(el('p','sub','No matches in the local index. Update it or try another term.'));
  $('results').scrollTop = 0;
}
search.onsubmit = e => {
  e.preventDefault();
  $('results').replaceChildren();
  run(find,archive);
};
$('index').onclick = () => {
  if (!window.confirm('Index project sessions, decisions and your threads on this device? The searchable copy may include private text.')) return;
  run(async () => {
    $('indexInfo').textContent = 'Updating the local index…';
    $('results').replaceChildren();
    try {
      const data = await api('index');
      $('indexInfo').textContent = 'Local index updated · ' + data.entries + ' entries';
    } catch (error) {
      $('indexInfo').textContent = 'Could not update the local index.';
      throw error;
    }
    if (search.elements.query.value.trim()) await find();
  }, archive);
};

run(refresh);
setTimeout(poll, 2000);
"""
