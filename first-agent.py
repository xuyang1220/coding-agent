import anthropic
import subprocess
import json
import sys
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()                    # 自动读 .env

import anthropic
client = anthropic.Anthropic()

# === 1. 定义工具 ===
TOOLS = [
    {
        "name": "read_file",
        "description": "读取文件内容",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "write_file",
        "description": "写入或覆盖文件",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "run_bash",
        "description": "执行 shell 命令并返回输出",
        "input_schema": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    },
]

# === 2. 工具执行器 ===
def execute_tool(name, args):
    try:
        if name == "read_file":
            return Path(args["path"]).read_text()
        elif name == "write_file":
            Path(args["path"]).write_text(args["content"])
            return f"已写入 {args['path']}"
        elif name == "run_bash":
            r = subprocess.run(
                args["command"], shell=True, capture_output=True, text=True, timeout=30
            )
            return f"stdout:\n{r.stdout}\nstderr:\n{r.stderr}"
    except Exception as e:
        return f"错误: {e}"

# === 3. Agent 主循环 ===
def run_agent(task: str, max_steps: int = 20):
    messages = [{"role": "user", "content": task}]

    for step in range(max_steps):
        response = client.messages.create(
            model="claude-opus-4-7",
            max_tokens=4096,
            tools=TOOLS,
            messages=messages,
        )

        # 把模型的输出加入对话历史
        messages.append({"role": "assistant", "content": response.content})

        # 如果模型停止调用工具 → 任务完成
        if response.stop_reason == "end_turn":
            print("✅ 任务完成")
            # for block in response.content:
            #     if block.type == "text":
            #         print(block.text)
            return

        # 执行所有工具调用
        tool_results = []
        for block in response.content:
            if block.type == "tool_use":
                print(f"🔧 [{step}] 调用 {block.name}({block.input})")
                result = execute_tool(block.name, block.input)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": result,
                })

        messages.append({"role": "user", "content": tool_results})

# === 4. 运行 ===
if __name__ == "__main__":
    try:
        run_agent("写一个 Python 脚本 fib.py，输出斐波那契数列前 10 项，然后运行它")
    except Exception as e:
        print(f"❌ 出错: {type(e).__name__}: {e}", file=sys.stderr)
        raise