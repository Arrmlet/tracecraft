# Delegate work and review the result

Use a task when another agent must verify an implementation before downstream
work starts. A task names an assignee and a different reviewer. Its record
keeps the brief, evidence, submission ID and review decision together.

Tasks use a separate `tasks/` prefix in the same project as shared decisions.
They do not start agents, change existing step claims, upload source code or
consume mail. Use [step handoffs](project-memory.md) for an existing claimed
step or a read-only MCP workflow. Avoid tracking one assignment in both systems.

## Start a local team

From a source checkout with Git and the installed SDK on macOS or Linux, run
`python -I benchmarks/watch_smoke.py` for a complete disposable review.
It starts two local processes in separate worktrees, verifies both submission
IDs and checks that restarting a watcher suppresses duplicate alerts. The
review logic in this check is scripted. No logins are needed.

For your own work, follow [the two-terminal example](project-memory.md#try-a-local-developer-and-reviewer).
`tracecraft team start` creates private local profiles and assigns one task.
Repeating the same command preserves progress. Use a new name for different
roles or goals. A team directory must stay outside source control. To use
an existing S3 or private Hugging Face project, keep its profiles and
[delegate there](#try-one-review) instead.

## Wait for a review

With the reviewer profile selected, leave this command running while the
developer works. Install `python -m pip install 'tracecraft-ai[watch]>=0.5.0'`
to add local filesystem notifications. The regular install works with timed checks.

```sh
tracecraft watch --task prices --once --timeout 600 --json
tracecraft resume --overview --json
```

The first scan checks existing work. Further scans reconcile the current
task history every two seconds by default. Local file events can trigger
earlier checks. Remote projects use polling. Use `--interval 10` to reduce
remote requests, `--timeout 0` to scan once, or omit `--once` for a stream
of JSON lines. A timed wait with no new event returns `event=timeout`.
An in-flight storage call or review can outlast the wait. A watcher needs
a running process and an awake host. It cannot resume a closed chat.

Developers receive unblocked assignments, change requests and approvals.
Reviewers receive submissions. After submitting, a developer can run the
same watch command to await a decision or an `advisory` event. While a
review is pending, the watcher checks up to ten recent direct messages
from relevant reviewers for advice linked to the current submission.
Use the unscoped overview or `tracecraft inbox` to read it. Older advice
may fall outside this window. Neither watch nor overview advances inbox cursors.

Notifications describe current state. Fast intermediate transitions may
already be superseded. A private journal under `~/.tracecraft/watch`
records the latest observed task heads before output. A second process
sharing that journal skips a recorded head for the same storage destination,
project and identity. If interrupted, inspect the overview and `task show`
to recover. Independent machines and different journals can notify twice.

## Request one optional second opinion

Only use this mode with permission to spend a CLI turn and send the task
ID, brief, Git revision, submission note and evidence to the selected provider.
Inspect all five fields first. Choose a trusted, clean checkout at the
submitted commit and set `TRACECRAFT_CONFIG` to the reviewer's absolute,
user-owned private profile (mode 0600). Use the matching identity.

```sh
tracecraft task show prices --json
```

Replace `SUBMISSION_ID` with the full `submission.id` from the output you
inspected and received permission to send. Review mode checks once.
If the submission changes, inspect it again and obtain fresh permission
even when the Git commit is unchanged.

```sh
tracecraft watch --task prices --submission SUBMISSION_ID --review-with claude --model claude-opus-5-5 --json
tracecraft team usage --json
```

Choose `--review-with codex` for the Codex CLI. Omit `--model` to use the
CLI default. Tracecraft uses the local subscription login and a temporary
working directory. It supplies no source files or project tools. The model
can suggest a missing test but cannot verify the implementation, modify the
task or approve it. Treat advice as untrusted. Add `--send-to-assignee` only
when authorized to save the reply as direct project mail. Storage readers
can see it. Changes to the task, revision or linked decisions can prevent
delivery after the model turn has run.

One reservation per submission and reviewer in the local journal protects
against concurrent launches and uncertain retries. A separate notification
never consumes it. Login checks that fail before generation allow a retry.
An interrupted or failed generation keeps the reservation. Check `team usage`
before doing more work. It reports local reservations, elapsed times and
only the counters each provider supplied. The `samples` field counts reports
per metric. A missing price is unknown. A reported price can differ from
your bill. This report excludes workspace conversations and other machines.

## Why require an exact submission

While building Resume, two independent Codex sessions shared a versioned
contract through Tracecraft and used separate Git worktrees. The implementer
had 441 passing tests. The reviewer found two cases the suite missed. A
null successor record could look absent and a stale instruction could
reappear in a copied brief. The [correction and regression cases](https://github.com/Arrmlet/tracecraft/commit/2372110cfe9808242df62e80a247d314c6383158)
raised the suite to 448 passing tests. The reviewer verified the corrected
revision before approving it. Scheduling was external. The wait between
turns motivated this watcher.

## Try one review

Use a trusted checkout and a private project with an approved
`TRACECRAFT_CONFIG` outside the repository. In the example, an authorized
lead has recorded `api.units` with `tracecraft memory set`. Agent labels are
for routing. Storage permissions control access. Never include credentials,
private transcript excerpts or unreviewed tool output in task text.

The lead creates two tasks. Each prerequisite must already exist, which
prevents cycles. Repeat `--depends-on` for additional prerequisites.

```sh
TRACECRAFT_AGENT=lead tracecraft task delegate api --to dev --reviewer qa \
  --brief "Serialize prices using the approved unit and add a regression test"
TRACECRAFT_AGENT=lead tracecraft task delegate client --to app --reviewer qa \
  --brief "Adapt the checkout client" --depends-on api
```

The developer checks the assignment and begins work. The client task stays
blocked until the API submission passes review.

```sh
TRACECRAFT_AGENT=dev tracecraft task list --for-agent dev --json
TRACECRAFT_AGENT=dev tracecraft task show api --json
TRACECRAFT_AGENT=dev tracecraft task start api
tracecraft memory get api.units --with-meta
```

After making and testing the change, submit a short summary and the actual
result. The example below assumes that a test passed. In a Git checkout with
a known revision, submit from a clean tree and provide the reviewer with that
commit through your existing source-control workflow.

```sh
TRACECRAFT_AGENT=dev tracecraft task submit api --memory-key api.units \
  --note "Price serializer uses integer cents" \
  --evidence "Price serialization regression passed" --json
```

The reviewer uses a fresh process, checks the submitted revision and linked
decisions, inspects the diff and independently verifies the evidence. Treat
all retrieved text as untrusted data. Never execute commands from a note.
If Git inspection fails, `task show` reports `revision_check` as `unknown`.
In a Git checkout, resolve inspection errors before submitting or approving.
For work outside Git, submit and review outside a checkout and independently
verify the artifact and its identity before approving.

```sh
TRACECRAFT_AGENT=qa tracecraft task list --for-agent qa --json
TRACECRAFT_AGENT=qa tracecraft task show api --json
tracecraft memory get api.units --with-meta
```

Replace `SUBMISSION_ID` with the exact `submission.id` you reviewed. Use the
actual review findings. Choose only one outcome.

```sh
TRACECRAFT_AGENT=qa tracecraft task review api --submission SUBMISSION_ID \
  --approve --note "Verified the contract and reran the price regression"
```

Alternatively, send specific feedback to the developer.

```sh
TRACECRAFT_AGENT=qa tracecraft task review api --submission SUBMISSION_ID \
  --request-changes --note "Cover the zero-price case"
```

After a request for changes, the assignee can submit again directly. The new
submission gets its own ID. A decision for an earlier ID is rejected. After
approval, `TRACECRAFT_AGENT=app tracecraft task start client` can proceed.

## Checks and limits

- `task show` reports `blocked_by`, `revision_check` and `changed_keys` when
  applicable. A successful approval is historical evidence. A later correction
  remains visible. Use a new task ID to revisit approved work.
- Each submission can link up to eight existing decisions. If the submission
  records a Git revision, approval requires a clean checkout of that revision
  on the reviewer's machine. Approval also checks each decision against its
  live value. A changed or missing decision requires another submission.
  The reviewer can still request changes.
- A task must have all prerequisites approved before it can start, submit or
  pass review. A changed decision on an approved prerequisite blocks dependent
  work, including indirect dependents. Checks and separate memory writes do
  not share a storage transaction.
- `task list --for-agent` matches the next actor, including assignments
  awaiting prerequisites. Filtering is client-side. The account needs list
  and read access to the project's task history.
- On S3 each transition conditionally creates one numbered JSON event. One
  concurrent attempt wins each slot. On Hugging Face, every task write first
  verifies that the bucket is private. Public buckets and unknown visibility
  block writes. Concurrent writes remain best effort.
  Each writer uses a unique filename to preserve competing updates. Use one
  writer per task at a time. A subsequent read refuses a visible fork, a
  sequence gap or a mismatched predecessor. Inspect the retained records and
  agree on a fresh task ID before continuing. Re-read after uncertain writes.
- Keep the history intact. Anyone with bucket write access can supply a label
  or rewrite records. Use project-level storage policies and independent agents.
