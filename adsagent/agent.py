"""Agent loop: drives a multi-turn tool-use conversation with Claude."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from anthropic import Anthropic, APIError

from .prompts import SYSTEM_PROMPT
from .tools import READ_TOOLS, TOOL_SCHEMAS, WRITE_TOOLS, Sandbox, dispatch

from dotenv import load_dotenv
load_dotenv()                    # 自动读 .env

# ANSI colors. Keep it light — readable in both light and dark terminals.
DIM = "\033[2m"
BOLD = "\033[1m"
CYAN = "\033[36m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
RESET = "\033[0m"

DEFAULT_MODEL = "claude-sonnet-4-5"
MAX_TURNS = 20  # hard cap on tool-use rounds per user message


@dataclass
class AgentConfig:
    root: Path
    model: str = DEFAULT_MODEL
    auto: bool = False  # if False, write/shell tools require per-call confirmation
    max_turns: int = MAX_TURNS
    max_tokens: int = 4096


@dataclass
class Agent:
    config: AgentConfig
    client: Anthropic = field(default_factory=Anthropic)
    history: list[dict[str, Any]] = field(default_factory=list)

    @property
    def sandbox(self) -> Sandbox:
        return Sandbox(root=self.config.root)

    # ---------- permission gating ----------

    def _allow_tool(self, name: str, args: dict[str, Any]) -> tuple[bool, str]:
        if name in READ_TOOLS:
            return True, ""
        if name not in WRITE_TOOLS:
            return False, f"Unknown tool '{name}'."
        if self.config.auto:
            return True, ""
        # Interactive confirmation
        print(f"\n{YELLOW}╭─ Write-tier tool requested: {BOLD}{name}{RESET}{YELLOW} ─╮{RESET}")
        for k, v in args.items():
            preview = str(v)
            if len(preview) > 400:
                preview = preview[:400] + f"... ({len(str(v))} chars total)"
            print(f"{YELLOW}│{RESET} {DIM}{k}:{RESET} {preview}")
        print(f"{YELLOW}╰─ Approve? [y/N/a=always]{RESET} ", end="", flush=True)
        try:
            answer = input().strip().lower()
        except EOFError:
            answer = "n"
        if answer == "a":
            self.config.auto = True
            return True, ""
        if answer in {"y", "yes"}:
            return True, ""
        return False, "User denied this tool call."

    # ---------- rendering ----------

    @staticmethod
    def _render_tool_call(name: str, args: dict[str, Any]) -> None:
        # Show a compact signature, not the full content
        sig_parts = []
        for k, v in args.items():
            s = str(v)
            if len(s) > 80:
                s = s[:77] + "..."
            sig_parts.append(f"{k}={s!r}" if isinstance(v, str) else f"{k}={s}")
        print(f"{DIM}  → {CYAN}{name}{RESET}{DIM}({', '.join(sig_parts)}){RESET}")

    @staticmethod
    def _render_tool_result(result: str) -> None:
        first_line = result.splitlines()[0] if result else "(empty)"
        if len(first_line) > 100:
            first_line = first_line[:100] + "..."
        n_lines = len(result.splitlines())
        suffix = f" {DIM}({n_lines} lines){RESET}" if n_lines > 1 else ""
        print(f"{DIM}    {first_line}{suffix}{RESET}")

    @staticmethod
    def _render_assistant_text(text: str) -> None:
        print(f"\n{GREEN}{text}{RESET}")

    # ---------- core loop ----------

    def chat(self, user_message: str) -> None:
        """Run one user→assistant exchange, possibly with many tool-use rounds."""
        self.history.append({"role": "user", "content": user_message})

        for turn in range(self.config.max_turns):
            try:
                response = self.client.messages.create(
                    model=self.config.model,
                    max_tokens=self.config.max_tokens,
                    system=SYSTEM_PROMPT,
                    tools=TOOL_SCHEMAS,
                    messages=self.history,
                )
            except APIError as e:
                print(f"{RED}API error: {e}{RESET}")
                # Drop the latest user msg so the next attempt isn't poisoned
                self.history.pop()
                return

            # Append the assistant turn to history (as a list of content blocks)
            assistant_blocks = [block.model_dump() for block in response.content]
            self.history.append({"role": "assistant", "content": assistant_blocks})

            # Render any text and collect any tool_use blocks
            tool_uses: list[Any] = []
            for block in response.content:
                if block.type == "text" and block.text.strip():
                    self._render_assistant_text(block.text)
                elif block.type == "tool_use":
                    tool_uses.append(block)

            if response.stop_reason != "tool_use" or not tool_uses:
                return  # done

            # Execute each tool call, build a single user turn with tool_result blocks
            tool_results: list[dict[str, Any]] = []
            for tu in tool_uses:
                self._render_tool_call(tu.name, tu.input)
                allowed, reason = self._allow_tool(tu.name, tu.input)
                if not allowed:
                    result_text = f"ERROR: {reason}"
                    print(f"{RED}    blocked: {reason}{RESET}")
                else:
                    result_text = dispatch(tu.name, tu.input, self.sandbox)
                    self._render_tool_result(result_text)
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": tu.id,
                        "content": result_text,
                        "is_error": result_text.startswith("ERROR"),
                    }
                )
            self.history.append({"role": "user", "content": tool_results})

        print(f"{YELLOW}Hit max_turns ({self.config.max_turns}). Stopping.{RESET}")
