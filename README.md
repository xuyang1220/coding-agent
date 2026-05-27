# adsagent

A small terminal coding agent powered by the Anthropic Claude API, tuned for the
`ads-decision-platform` repo. It uses tool-use to read the repo, edit files, and
run shell commands — read-only by default, write/shell tools gated by `--auto`
or per-call confirmation.

## Install

```bash
# from the adsagent directory
pip install -e .

# set your key
export ANTHROPIC_API_KEY=sk-ant-...
```

## Run

From the root of `ads-decision-platform`:

```bash
adsagent                       # read-only REPL
adsagent --auto                # allow writes & shell without prompting
adsagent -p "what does the pacing controller do?"   # one-shot, non-interactive
adsagent --model claude-opus-4-5  # switch model
```

You can also run it from anywhere with `--root`:

```bash
adsagent --root /path/to/ads-decision-platform
```

## Modes

- **read-only (default)**: agent can `list_dir`, `view_file`, `grep`. Any
  `write_file` / `str_replace` / `run_shell` call triggers a `y/N/a` prompt.
- **--auto**: write tools run without confirmation. Use when you trust the
  task (e.g. "add an A/B module and run its tests").

In the REPL you can flip modes with `/auto on` and `/auto off`.

## Slash commands

```
/help              show help
/auto on|off       toggle write mode
/reset             clear conversation history
/model <name>      switch model
/history           show message count
/quit              leave
```

## Example prompts for your three use cases

**1. Understanding the codebase**

```
how does the decision engine combine CTR, landscape, and pacing?
walk me through what happens when run_replay.py is invoked
where is the budget controller and what algorithm does it use?
explain the difference between empirical and fallback landscapes
```

**2. Extending functionality**

```
add an A/B test module under src/ads_platform/experiments/ that can
randomly assign requests to variants and log the assignment. follow the
patterns in src/ads_platform/pacing/.

build a simple monitoring dashboard that reads shadow_run.json and renders
key metrics. put it under src/ads_platform/monitoring/dashboard.py and
expose it via the FastAPI app.

add a new pacing controller that uses PID instead of the current approach,
with unit tests under tests/unit/.
```

**3. Deploying**

```
write a Dockerfile and docker-compose.yml that serves
src/ads_platform/serving/api.py on port 8000, with the criteo_bundle
mounted as a volume.

set up a GitHub Actions workflow that runs `pytest tests/` on every PR
and builds the docker image on main.

what env vars and artifacts does the FastAPI app need at runtime? draft
a deploy checklist.
```

## Architecture

```
adsagent/
├── cli.py        REPL + arg parsing + slash commands
├── agent.py      tool-use loop against the Anthropic API
├── tools.py      list_dir, view_file, grep, write_file, str_replace, run_shell
└── prompts.py    repo-aware system prompt
```

The agent loop in `agent.py`:

1. Sends the conversation + tool schemas to Claude.
2. If Claude returns `tool_use` blocks, each one is permission-checked, then
   dispatched to the matching function in `tools.py`.
3. Tool results are returned in the next user turn as `tool_result` blocks.
4. Loop until Claude stops calling tools, or `max_turns` (20) is hit.

All file paths are resolved through a `Sandbox` that refuses `..` traversal
outside the repo root.

## Safety notes

- Read tools never need permission.
- Write tools (`write_file`, `str_replace`, `run_shell`) ALWAYS require
  permission — either via `--auto` / `/auto on`, or interactive `y` per call.
- `run_shell` has a 120s default timeout and runs from the repo root.
- The sandbox blocks any path that resolves outside the repo root.
- The Anthropic API key is only read from the `ANTHROPIC_API_KEY` env var; the
  agent never echoes it back.

## What this is NOT

- Not a replacement for Claude Code; it's a hackable ~500-line starting point.
- Not multi-agent. One model, one loop, one repo.
- Not aware of git state — if you want a diff-based review flow, add a tool.
