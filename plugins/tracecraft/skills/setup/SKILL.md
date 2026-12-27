---
name: setup
description: Prepare the Tracecraft CLI, demonstrate recovery offline or guide authorized configuration of a private project.
disable-model-invocation: true
---

# Setup with Tracecraft

Start with `tracecraft --version`. The agent needs tracecraft-ai 0.5.0 or later on PATH. If missing, explain installation from a reviewed source checkout with `python3 -m pip install ./sdk` in an isolated environment. Do not install dependencies or change the environment without authorization.

Offer `tracecraft demo` for a local walkthrough. This needs no credentials. Stop there for a demo request.

For real use, verify the trusted project directory, private destination, endpoint and assigned agent with the user. Explain that initialization writes a credential file, may update .gitignore, can create a bucket and registers the agent. Prefer a new absolute `TRACECRAFT_CONFIG` path outside the checkout. Otherwise initialization writes `.tracecraft.json` in the working directory. Never print, overwrite or commit a profile or solicit keys in chat. Use privately provisioned environment credentials. See `tracecraft init --help`.

For local storage use a private POSIX directory outside the checkout. Only with explicit user authorization for the chosen configuration and destination, substitute the approved values for one example.

```sh
tracecraft init --backend local --bucket /absolute/private/archive --project shop --agent reviewer
tracecraft init --backend s3 --endpoint https://s3.us-east-1.amazonaws.com --bucket my-private-bucket --project shop --agent reviewer
tracecraft init --backend hf --private --bucket owner/private-bucket --project shop --agent reviewer
```

Choose a single backend. HF requires the huggingface extra and supports best-effort claims. Verify actual storage privacy independently, especially for existing buckets. Keep .tracecraft.json out of version control and recording off.

For an MCP setup request, preview the credential-free adapter with `tracecraft mcp --demo --print-config codex` or `tracecraft mcp --demo --print-config claude-code`. Offer to show the proposed settings before changing anything. A real connection requires a trusted private read-only profile, approved steps and exact allowed memory keys. Add `--with-recall` only if requested. This exposes `tracecraft_recall` to rank allowed live decisions linked to an authorized step. Respect denials. Never print credentials, grant write access or use the demo as evidence of project state.

Hooks require separate explicit opt-in. For candidate-only uploads, review `tracecraft hooks config --help` and use `--memory-only` when preparing the proposed configuration. This can extract sensitive evidence from earlier turns. Omitting the flag configures transcript uploads. Never enable either mode without approval for that scope and destination.
