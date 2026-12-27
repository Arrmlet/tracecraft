"""Team reads the shared task ledger. Only expansion should inspect individual handoffs."""

import os
import shutil

import click
import pytest

from test_resume_ui import run_workspace
from tracecraft import tasks
from tracecraft.cli.workspace import demo_project, dispatch
from tracecraft.records import remember


@pytest.fixture
def project(tmp_path):
    if os.name != "posix":
        pytest.skip("Uses local object storage")
    return demo_project(tmp_path)


def test_team_uses_one_project_listing_and_checks_dependencies_on_demand(project, monkeypatch):
    store, cfg = project
    reads = []
    original = store.list_keys

    def listing(prefix):
        reads.append(prefix)
        return original(prefix)

    def deny(*args, **kwargs):
        pytest.fail("Team attempted to write or inspect the host checkout")

    for name in ("put_file", "put_json", "replace_json", "delete"):
        monkeypatch.setattr(store, name, deny)
    monkeypatch.setattr(store, "list_keys", listing)
    monkeypatch.setattr(tasks, "checkout", deny)
    query = dict(agent_id="claude", bucket="/tmp/ignored", session=["codex", "secret"])
    rows = dispatch(store, cfg, dict(query, action="team_list"))["items"]
    assert reads == ["tasks/"]
    assert [(row["task"], row["next_agent"]) for row in rows] == [
        ("client", "alex"),
        ("contract", "codex"),
    ]
    assert cfg["agent_id"] == "alex"
    request = dict(query, action="team_task", id="client", head=rows[0]["head"])
    assert dispatch(store, cfg, request) == {
        "brief": "Update the checkout client.",
        "assignee": "alex",
        "reviewer": "codex",
        "blocked_by": ["contract"],
    }
    assert reads[1:] == ["tasks/client/", "tasks/contract/"]
    with pytest.raises(click.ClickException):
        dispatch(store, cfg, dict(request, id="../sessions"))
    assert len(reads) == 3


def test_team_distinguishes_submission_from_review_and_rejects_stale_details(project, monkeypatch):
    store, cfg = project
    worker, reviewer = (dict(cfg, agent_id=agent) for agent in ("codex", "claude"))
    pin = {"revision": "a" * 40, "dirty": False}
    monkeypatch.setattr(tasks, "checkout", lambda *args, **kwargs: pin)
    tasks.advance(store, worker, "contract", "in_progress")
    submitted = tasks.advance(
        store,
        worker,
        "contract",
        "submitted",
        note="Ready",
        evidence="<tests>",
        memory_keys=["api.units"],
    )
    listing = dispatch(store, cfg, {"action": "team_list"})["items"]
    item = next(row for row in listing if row["task"] == "contract")
    assert item == dict(
        task="contract",
        status="submitted",
        next_agent="claude",
        head=submitted["head"],
        depends_on=[],
    )
    request = dict(action="team_task", id="contract", head=item["head"])
    approved = tasks.advance(
        store, reviewer, "contract", "approved", submission=item["head"], note="Verified"
    )
    with pytest.raises(click.ClickException, match="Refresh"):
        dispatch(store, cfg, request)
    rows = dispatch(store, cfg, {"action": "team_list"})["items"]
    client, contract = rows
    assert contract["next_agent"] is None and contract["status"] == "approved"
    detail = dispatch(store, cfg, dict(request, head=approved["head"]))
    assert detail["submission"] == dict(
        id=submitted["head"], revision=pin["revision"], note="Ready", evidence="<tests>"
    )
    assert detail["review"] == "Verified" and detail["revision_check"] == "matches"
    client_query = dict(request, id="client", head=client["head"])
    assert not dispatch(store, cfg, client_query)["blocked_by"]
    remember(store, "alex", "api.units", "Check currency-specific precision.")
    assert dispatch(store, cfg, client_query)["blocked_by"] == ["contract"]
    assert dispatch(store, cfg, dict(request, head=approved["head"]))["changed_keys"] == [
        "api.units"
    ]


@pytest.mark.skipif(not shutil.which("node"), reason="JavaScript runtime required")
def test_team_keeps_live_stop_and_ignores_old_replies():
    run_workspace(r"""
  const {team, teamDialog, teamStatus, teamList, teamRefresh} = nodes;
  assert.equal(team.disabled, false);
  const calls = [], rows = [
    {task:'client', next_agent:'alex', status:'assigned', head:'a', depends_on:['contract']},
    {task:'contract', next_agent:null, status:'approved', head:'b', depends_on:[]}
  ];
  let release;
  const revision = 'c'.repeat(40), submission = 'd'.repeat(64);
  api = async (action, payload) => {
    calls.push([action, payload]);
    if (action === 'team_list') return {items:rows};
    if (action === 'live_stop') return {id:'thread',status:'stopping'};
    if (payload.id === 'client') return new Promise(resolve => { release = resolve; });
    return {brief:'Check prices', assignee:'codex', reviewer:'claude', blocked_by:[],
      submission:{id:submission, revision, note:'Done', evidence:'<img src=x>'},
      review:'Verified', revision_check:'matches', changed_keys:['api.units']};
  };
  document.querySelectorAll = s => s === 'dialog' ? [teamDialog] : [];
  job = {id:'thread',status:'running'};
  paintLive();
  await team.onclick();
  assert.deepEqual(calls, [['team_list',undefined]]);
  assert.ok(teamDialog.open && !teamRefresh.disabled);
  assert.match(teamStatus.textContent, /1 of 2 approved/);
  assert.match(teamList.textContent, /client.*Depends on contract.*Assigned.*alex.*contract.*Approved/);
  const [client, contract] = teamList.children.map(c => c.children[0]);
  const pending = client.onclick();
  assert.deepEqual(calls.at(-1), ['team_task',{id:'client',head:'a'}]);
  const stop = teamDialog.querySelector('.live').children.find(c => c.className === 'stop');
  assert.ok(!stop.disabled && !teamDialog.inert);
  await stop.onclick();
  assert.equal(job.status,'stopping');
  await contract.onclick();
  release({brief:'late',blocked_by:[]});
  await pending;
  const detail = teamList.find('teamDetail');
  for (const s of [revision, submission, 'Check prices','<img src=x>', 'Verified','api.units',
                   'codex','claude','matches']) assert.ok(detail.textContent.includes(s), s);
  assert.doesNotMatch(teamList.textContent, /late|undefined|null/);
  await contract.onclick();
  assert.ok(!teamList.find('teamDetail'));
  const opened = client.onclick();
  release({brief:'Update client',assignee:'alex',reviewer:'codex',blocked_by:['contract']});
  await opened;
  assert.match(teamList.find('teamDetail').textContent, /Blocked by contract/);
  await client.onclick();
  const old = client.onclick();
  api = async () => { throw Error('Refresh required'); };
  await teamRefresh.onclick();
  release({brief:'obsolete',blocked_by:[]});
  await old;
  assert.equal(teamList.textContent, '');
  assert.equal(alert.textContent, 'Refresh required');
  assert.ok(!teamRefresh.disabled);
  api = async () => ({items:[]});
  await teamRefresh.onclick();
  assert.match(teamStatus.textContent, /No tasks/);
  assert.equal(alert.textContent, '');
""")
