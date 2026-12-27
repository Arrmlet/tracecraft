# Delegate work and review the result

Use a task when another agent must verify an implementation before downstream
work starts. A task names an assignee and a different reviewer. Its record
keeps the brief, evidence, submission ID and review decision together.

Tasks use a separate `tasks/` prefix in the same project as shared decisions.
They do not start agents, change existing step claims, upload source code or
consume mail. Use [step handoffs](project-memory.md) for an existing claimed
step or a read-only MCP workflow. Avoid tracking one assignment in both systems.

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
