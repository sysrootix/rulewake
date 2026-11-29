# RuleWake

**Know which project rules to reread before resuming yesterday's coding session.**

When you change AGENTS.md while another coding session is paused, the old session
can still work from the earlier instructions. RuleWake records a baseline you
explicitly acknowledge and tells you which watched files changed since then.
It works without Git, a model, a network connection, or access to chat history.

| Without RuleWake | With RuleWake |
| --- | --- |
| Did anyone change the rules while I was away? | `CHANGED AGENTS.md` |
| Which new file do I need to read? | `ADDED CLAUDE.md` |
| One agent acknowledged a change. Did the others? | Baselines are independent. |

## Try it in 30 seconds

On macOS or Linux with Python 3.10+, clone this repo and run:

```sh
sh demo.sh
```

The demo creates two session baselines, modifies a synthetic instruction file,
and shows one session stale while the other is current. It never modifies
your current project's instruction files.

## Use it on your own project

Run after **you** have reviewed the instructions for the session, using any
label you can remember:

```sh
python3 /path/to/rulewake.py ack --project . --session codex-refactor
# Later, before resuming that session:
python3 /path/to/rulewake.py check --project . --session codex-refactor
```

If check flags something, reread it or tell your assistant which files to
reread. Run ack again only after you reviewed the new instructions. Use
`--file docs/WORKFLOW.md` (repeatable) on ack to choose an exact file list.
The default tracks root AGENTS.md and CLAUDE.md, even if one does not exist yet.

Use `--json` on either command for machine-readable output. Exit codes:
**0** for success or no changes, **1** for changes, **2** for an error or
missing baseline. Only ack updates a baseline.

## What it won't do

RuleWake doesn't detect what an agent actually loaded, resolve vendor-specific
instruction precedence, enforce a security policy, install hooks, or execute
instructions. It stores local hashes, paths and session labels under
`.rulewake/` in the project; keep that directory out of version control.
No rule content is written to the baseline or included in reports. Paths
are deliberately limited to local relative Markdown paths and symlinks are
not followed. On Windows use WSL; native Windows isn't supported in v0.1.

[context-drift](https://github.com/geekiyer/context-drift) checks rule content
for problems such as outdated paths. [agent-context-diff](https://github.com/cosmichackerx/agent-context-diff)
compares configurations between Git refs. RuleWake answers a narrower question:
what changed since I last reviewed these files for this particular session?

## Contribute

Start with [CONTRIBUTING.md](CONTRIBUTING.md). MIT licensed.
