"""Exercise the actual Workspace handlers with a small, offline DOM in Node."""

import json
import re
import shutil
import subprocess

import pytest

from tracecraft.workspace_ui import HTML, JS

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="JavaScript runtime required")


def run_workspace(check):
    setup = r"""
const assert = require('node:assert/strict');
const location = {hash:'#token=test'}, matchMedia = () => ({matches:false});
const navigator = {clipboard:{}};
class Node {
  constructor(tag) { this.tagName = tag; this.children = []; this.elements = {mode:{}}; }
  append(...parts) { this.children.push(...parts); }
  prepend(...parts) { this.children.unshift(...parts); }
  replaceChildren(...parts) { this.children = parts; this.selectedIndex = 0; }
  get textContent() { return this.children.map(c => c.textContent ?? c).join(' '); }
  set textContent(text) { this.replaceChildren(text); }
  set innerHTML(_) { throw Error('Project content must be rendered as text'); }
  setAttribute() {}
  removeAttribute() {}
  showModal() { this.open = true; }
  focus() { this.focused = true; }
  querySelector(s) {
    if (s === '.live') return this.children.find(c => c.className === 'live');
    if (s === '[role=alert]') return alert;
    return new Node('form');
  }
  remove() { dialog.children = dialog.children.filter(c => c !== this); }
  find(id) { return this.id === id ? this : this.children.map(c => c.find?.(id)).find(Boolean); }
  get isConnected() { return report.find(this.id) === this; }
}
class Option { constructor(text, value) { this.text = text; this.value = value; } }
const nodes = Object.fromEntries(ids.map(id => [id, new Node(id)]));
const {resumeDialog:dialog, resumeItem:picker, resumeReport:report, resumeStatus:state} = nodes;
const alert = new Node('p');
const document = {
  body:new Node('body'), addEventListener(){}, createElement:t=>new Node(t),
  getSelection:()=>({selectAllChildren:node=>{ node.selected = true; }}),
  createElementNS:(_, t)=>new Node(t), getElementById:id=>nodes[id] || report.find(id),
  querySelectorAll:s=>s==='dialog'?[dialog]:[]
};
document.body.classList = {contains:()=>false};
"""
    start = r"""
(async () => {
  api = async action => {
    assert.equal(action, 'home');
    return {threads:[], agent:'reviewer', backend:'local'};
  };
  await run(refresh);
  assert.equal(nodes.resume.disabled, false);
  assert.equal(nodes.feedback.textContent, '');
  const items = [{kind:'step',id:'api',status:'complete'}, {kind:'task',id:'api'}];
  const choose = i => { picker.selectedIndex = i; return picker.onchange(); };
"""
    ids = json.dumps(re.findall(r'\bid="([^"]+)"', HTML))
    subprocess.run(
        ["node", "-"],
        input=f"const ids = {ids};\n"
        + setup
        + JS.rsplit("run(refresh);", 1)[0]
        + start
        + check
        + "})().catch(err=>{ console.error(err); process.exitCode=1; });",
        text=True,
        check=True,
        timeout=5,
    )


def test_resume_is_lazy_read_only_and_copies_the_exact_brief():
    run_workspace(r"""
  const calls = [], brief = 'VERIFY · step "api"\nCheck <a> γ';
  api = async (action, payload) => {
    calls.push([action,payload]);
    if (action === 'resume_list') return {items, truncated:true};
    if (payload.kind === 'task') return {state:'ready', next_action:'Review contract', brief:'READY'};
    return {state:'verify', owner:'author', next_agent:'reviewer', revision:'abc123',
      revision_check:'matches', note:'Read contract', reasons:['memory_changed_since_handoff'],
      guidance:'Check the updated decision before using this handoff.',
      memory:[{key:'api.units', value:'cents', state:'changed_since_handoff',
               source:'<img src=x>', revision:'deadbeef', version:'v3'}],
      evidence:'unit tests', next_action:'stale proposal', brief, used:34, budget:768, omitted:1};
  };
  await nodes.resume.onclick();
  assert.equal(dialog.open, true);
  assert.equal(nodes.resumeLimit.hidden, false);
  assert.match(state.textContent, /Verify/);
  for (const s of ['author','reviewer','abc123','matches','Read contract','unit tests','api.units',
                   'Check the updated decision','cents','<img src=x>','deadbeef','v3',
                   '34 of 768 bytes','1 line omitted']) assert.ok(report.textContent.includes(s), s);
  assert.doesNotMatch(report.textContent, /stale proposal|memory changed since handoff|Diagnostic codes/i);
  assert.equal($('resumeBrief').tagName, 'pre');
  assert.equal($('resumeBrief').textContent, brief);
  let copied;
  navigator.clipboard.writeText = async text => { copied = text; };
  await $('copyBrief').onclick();
  assert.equal(copied, brief);
  assert.match(report.textContent, /Brief copied/);
  await choose(1);
  assert.match(state.textContent, /Ready/);
  assert.match(report.textContent, /Review contract/);
  assert.doesNotMatch(report.textContent, /Brief copied|api.units/);
  navigator.clipboard = null;
  await $('copyBrief').onclick();
  assert.match(report.textContent, /manually/);
  assert.ok($('resumeBrief').focused && $('resumeBrief').selected && !$('copyBrief').disabled);
  assert.deepEqual(calls, [['resume_list',undefined],['resume',{kind:'step',id:'api',budget:768}],
                          ['resume',{kind:'task',id:'api',budget:768}]]);
""")


def test_resume_keeps_full_hashes_and_all_diagnostics_in_disclosures():
    run_workspace(r"""
  const revision = 'a'.repeat(40), version = 'b'.repeat(64), source = 'thread:api-review#' + version;
  api = async action => action === 'resume_list' ? {items} : {
    state:'verify', revision, revision_check:'changed',
    reasons:['revision_changed','memory_changed_since_handoff'],
    guidance:'Review the checkout and the changed decision.',
    memory:[{key:'api.units',state:'changed_since_handoff',source,version}]
  };
  await nodes.resume.onclick();
  function details(node) {
    return node.tagName === 'details' ? [node] : (node.children || []).flatMap(details);
  }
  const [diagnostics, git, decision] = details(report);
  assert.match(diagnostics.children[0].textContent, /Diagnostic codes \(2\)/);
  assert.match(diagnostics.textContent, /revision_changed.*memory_changed_since_handoff/);
  assert.match(git.children[0].textContent, /aaaaaaaa\b.*changed/);
  assert.equal(git.children[1].textContent, revision);
  assert.match(decision.children[0].textContent, /thread:api-review#bbbbbbbb$/);
  assert.equal(decision.children[1].textContent, source);
  assert.ok(!git.open && !decision.open && !diagnostics.open);
""")


def test_resume_handles_empty_results_errors_and_missing_fields():
    run_workspace(r"""
  api = async () => ({items:[], truncated:true});
  await nodes.resume.onclick();
  assert.match(state.textContent, /list is incomplete/);
  assert.ok(nodes.resumePicker.hidden && !$('copyBrief'));
  dialog.open = false;
  api = async action => action === 'resume_list' ? {items} : {state:'done',brief:'DONE'};
  await nodes.resume.onclick();
  assert.ok($('copyBrief'));
  api = async () => { throw Error('Unavailable'); };
  await choose(1);
  assert.equal(alert.textContent, 'Unavailable');
  assert.ok(!$('copyBrief') && !nodes.resumeRetry.hidden);
  api = async (action, payload) => {
    assert.equal(action, 'resume');
    assert.equal(payload.kind, 'task');
    return {state:'blocked', blocked_by:['approval'], memory:null, owner:null, revision:null};
  };
  await nodes.resumeRetry.onclick();
  assert.match(state.textContent, /Blocked/);
  assert.match(report.textContent, /approval/);
  assert.doesNotMatch(report.textContent, /null|undefined/);
  assert.ok(!$('copyBrief') && nodes.resumeRetry.hidden && !alert.textContent);
""")


def test_resume_keeps_live_stop_and_discards_late_responses():
    run_workspace(r"""
  job = {id:'thread',status:'running'};
  paintLive();
  let release;
  api = async action => {
    if (action === 'resume_list') return {items};
    if (action === 'live_stop') return {id:'thread',status:'stopping'};
    return new Promise(done => { release = done; });
  };
  const first = nodes.resume.onclick();
  await Promise.resolve();
  const stop = dialog.querySelector('.live').children.find(c => c.className === 'stop');
  assert.ok(!dialog.inert && !stop.disabled);
  await stop.onclick();
  assert.equal(job.status, 'stopping');
  api = async () => ({state:'owned', brief:'current'});
  await choose(1);
  release({state:'ready', brief:'late'});
  await first;
  assert.equal($('resumeBrief').textContent, 'current');
  api = () => new Promise(done => { release = done; });
  const pending = choose(0);
  assert.ok(!$('copyBrief'));
  dialog.open = false;
  release({state:'ready', brief:'closed'});
  await pending;
  assert.ok(!dialog.open && !$('copyBrief'));
""")
