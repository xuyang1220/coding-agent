"""CLI entry point: `adsagent` command launches an interactive REPL."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .agent import Agent, AgentConfig, BOLD, CYAN, DIM, GREEN, RED, RESET, YELLOW

BANNER = rf"""{CYAN}{BOLD}
  ▄▀█ █▀▄ █▀ ▄▀█ █▀▀ █▀▀ █▄ █ ▀█▀
  █▀█ █▄▀ ▄█ █▀█ █▄█ ██▄ █ ▀█  █{RESET}
{DIM}  coding agent for ads-decision-platform · v0.1{RESET}
"""

HELP = f"""{BOLD}Slash commands{RESET}
  /help              show this help
  /auto on|off       toggle write-mode (write_file, str_replace, run_shell)
  /reset             clear conversation history
  /model <name>      switch model (default: claude-sonnet-4-5)
  /history           show how many messages are in context
  /quit, /exit       leave

Type a message to chat. Multi-line: end a line with `\\` to continue.
"""


def _read_multiline(prompt: str) -> str | None:
    """Read input, supporting backslash line continuations and EOF."""
    try:
        line = input(prompt)
    except EOFError:
        return None
    if not line.endswith("\\"):
        return line
    buf = [line[:-1]]
    while True:
        try:
            cont = input("... ")
        except EOFError:
            break
        if cont.endswith("\\"):
            buf.append(cont[:-1])
        else:
            buf.append(cont)
            break
    return "\n".join(buf)


def _handle_slash(agent: Agent, cmd: str) -> bool:
    """Return True if the REPL should keep running."""
    parts = cmd.strip().split(maxsplit=1)
    head = parts[0].lower()
    arg = parts[1] if len(parts) > 1 else ""

    if head in {"/quit", "/exit"}:
        return False
    if head == "/help":
        print(HELP)
    elif head == "/auto":
        if arg == "on":
            agent.config.auto = True
            print(f"{YELLOW}Write mode ON — write_file, str_replace, run_shell allowed without prompting.{RESET}")
        elif arg == "off":
            agent.config.auto = False
            print(f"{GREEN}Write mode OFF — write tools will ask for confirmation.{RESET}")
        else:
            state = "on" if agent.config.auto else "off"
            print(f"auto is {state}. usage: /auto on | /auto off")
    elif head == "/reset":
        agent.history.clear()
        print(f"{DIM}history cleared.{RESET}")
    elif head == "/model":
        if arg:
            agent.config.model = arg
            print(f"{DIM}model set to {arg}.{RESET}")
        else:
            print(f"current model: {agent.config.model}")
    elif head == "/history":
        print(f"{DIM}{len(agent.history)} messages in context.{RESET}")
    else:
        print(f"{RED}unknown command: {head}. try /help{RESET}")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="adsagent",
        description="A small Claude-powered coding agent for the ads-decision-platform repo.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="Repo root (default: cwd). Should contain src/ads_platform/.",
    )
    parser.add_argument("--auto", action="store_true", help="Allow write tools without per-call confirmation.")
    parser.add_argument("--model", default="claude-sonnet-4-5", help="Anthropic model to use.")
    parser.add_argument("-p", "--prompt", help="Run one prompt non-interactively and exit.")
    args = parser.parse_args(argv)

    if not os.environ.get("ANTHROPIC_API_KEY"):
        print(f"{RED}ANTHROPIC_API_KEY is not set. Export it before running adsagent.{RESET}", file=sys.stderr)
        return 2

    root = args.root.resolve()
    if not (root / "src" / "ads_platform").exists():
        print(
            f"{YELLOW}Warning: {root} does not look like the ads-decision-platform repo "
            f"(no src/ads_platform/). Continuing anyway.{RESET}",
            file=sys.stderr,
        )

    config = AgentConfig(root=root, model=args.model, auto=args.auto)
    agent = Agent(config=config)

    if args.prompt:
        agent.chat(args.prompt)
        return 0

    print(BANNER)
    print(f"  {DIM}root:{RESET} {root}")
    print(f"  {DIM}model:{RESET} {config.model}")
    print(f"  {DIM}mode:{RESET} {'AUTO (write-enabled)' if config.auto else 'read-only (will prompt for writes)'}")
    print(f"  {DIM}type /help for commands, /quit to leave{RESET}\n")

    while True:
        try:
            text = _read_multiline(f"{BOLD}you ›{RESET} ")
        except KeyboardInterrupt:
            print()
            continue
        if text is None:
            print()
            break
        text = text.strip()
        if not text:
            continue
        if text.startswith("/"):
            if not _handle_slash(agent, text):
                break
            continue
        try:
            agent.chat(text)
        except KeyboardInterrupt:
            print(f"\n{YELLOW}interrupted.{RESET}")
            continue
    return 0


if __name__ == "__main__":
    sys.exit(main())
