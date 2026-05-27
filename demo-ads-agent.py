# ad-engine/
# ├── bidding/              # 实时竞价 RTB 模块
# │   ├── bidder.py
# │   ├── budget_pacer.py
# │   └── auction.py
# ├── targeting/            # 定向投放
# │   ├── audience.py
# │   └── geo_filter.py
# ├── ranking/              # CTR/CVR 预估排序
# │   ├── ctr_model.py
# │   └── ranker.py
# ├── delivery/             # 广告投放
# │   └── ad_server.py
# ├── tests/
# └── configs/

import anthropic
import subprocess
from pathlib import Path

client = anthropic.Anthropic()

REPO_ROOT = Path("/srv/ad-engine")

# === 1. 领域专属的 System Prompt ===
SYSTEM_PROMPT = """你是一个专门维护"广告引擎"代码库的资深工程师 Agent。

【代码库知识】
- bidding/: 实时竞价（RTB），核心是 bidder.py 的 calculate_bid()，必须 < 50ms
- budget_pacer.py: 预算平滑消耗算法，使用 PID 控制
- ranking/ctr_model.py: 在线 CTR 预估模型，输入特征 ≤ 200 维
- delivery/ad_server.py: QPS 峰值 500k，禁止引入阻塞 IO
- 所有金额相关计算必须用 Decimal，禁止 float
- 所有改动必须先跑 tests/，且需保证 P99 延迟回归测试通过

【工作流程】
1. 先用 search_code 探索相关代码
2. 用 read_file 精读关键文件
3. 修改前先写或更新对应的单元测试
4. 修改后必须运行 run_tests，并报告 benchmark 结果
5. 涉及金额/出价逻辑的改动必须额外做 dry-run 模拟

【风险红线】
- 禁止直接修改 production configs/prod.yaml
- 禁止删除现有 metrics 上报
- 改动 bidder.py 必须 @ 提醒 review"""

# === 2. 领域专属工具集 ===
TOOLS = [
    {
        "name": "search_code",
        "description": "在代码库中按关键词或正则搜索（ripgrep）",
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "path": {"type": "string", "description": "限定子目录，如 bidding/"},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "read_file",
        "description": "读取代码库中的文件",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "edit_file",
        "description": "对已有文件做精确替换（old_str → new_str）",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old_str": {"type": "string"},
                "new_str": {"type": "string"},
            },
            "required": ["path", "old_str", "new_str"],
        },
    },
    {
        "name": "run_tests",
        "description": "运行指定模块的单元测试",
        "input_schema": {
            "type": "object",
            "properties": {
                "module": {
                    "type": "string",
                    "description": "如 bidding, ranking, all",
                }
            },
            "required": ["module"],
        },
    },
    {
        "name": "run_benchmark",
        "description": "运行性能基准测试，返回 P50/P99 延迟",
        "input_schema": {
            "type": "object",
            "properties": {"target": {"type": "string"}},
            "required": ["target"],
        },
    },
    {
        "name": "simulate_bidding",
        "description": "用历史流量重放，模拟出价策略改动的影响（不上线）",
        "input_schema": {
            "type": "object",
            "properties": {
                "traffic_date": {"type": "string", "description": "YYYY-MM-DD"},
                "sample_rate": {"type": "number"},
            },
            "required": ["traffic_date"],
        },
    },
    {
        "name": "check_metrics",
        "description": "查询 Prometheus 上的线上指标（CTR、CPM、win_rate 等）",
        "input_schema": {
            "type": "object",
            "properties": {
                "metric": {"type": "string"},
                "duration": {"type": "string", "description": "如 1h, 24h"},
            },
            "required": ["metric"],
        },
    },
]

# === 3. 工具执行器（接入真实系统）===
def execute_tool(name, args):
    if name == "search_code":
        path = REPO_ROOT / args.get("path", "")
        r = subprocess.run(
            ["rg", "-n", args["pattern"], str(path)],
            capture_output=True, text=True
        )
        return r.stdout[:5000] or "无匹配"

    elif name == "read_file":
        return (REPO_ROOT / args["path"]).read_text()

    elif name == "edit_file":
        path = REPO_ROOT / args["path"]
        content = path.read_text()
        if args["old_str"] not in content:
            return "错误: old_str 不在文件中"
        if content.count(args["old_str"]) > 1:
            return "错误: old_str 不唯一，请扩大上下文"
        path.write_text(content.replace(args["old_str"], args["new_str"]))
        return "修改成功"

    elif name == "run_tests":
        r = subprocess.run(
            ["pytest", f"tests/{args['module']}", "-v"],
            cwd=REPO_ROOT, capture_output=True, text=True, timeout=600
        )
        return f"退出码:{r.returncode}\n{r.stdout[-3000:]}"

    elif name == "run_benchmark":
        r = subprocess.run(
            ["python", "scripts/bench.py", "--target", args["target"]],
            cwd=REPO_ROOT, capture_output=True, text=True
        )
        return r.stdout

    elif name == "simulate_bidding":
        # 调用内部回放系统
        r = subprocess.run(
            ["python", "scripts/replay.py",
             "--date", args["traffic_date"],
             "--rate", str(args.get("sample_rate", 0.01))],
            cwd=REPO_ROOT, capture_output=True, text=True, timeout=1800
        )
        return r.stdout

    elif name == "check_metrics":
        # 调用 Prometheus API
        import requests
        resp = requests.get(
            "http://prometheus:9090/api/v1/query",
            params={"query": f"avg_over_time({args['metric']}[{args['duration']}])"}
        )
        return resp.json()

# === 4. Agent 主循环（同极简版）===
def run_agent(task: str, max_steps: int = 50):
    messages = [{"role": "user", "content": task}]
    for step in range(max_steps):
        response = client.messages.create(
            model="claude-opus-4-7",
            max_tokens=8192,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=messages,
        )
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "end_turn":
            return response.content

        tool_results = []
        for block in response.content:
            if block.type == "tool_use":
                print(f"🔧 [{step}] {block.name}: {block.input}")
                result = execute_tool(block.name, block.input)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": str(result)[:10000],
                })
        messages.append({"role": "user", "content": tool_results})

# === 5. 真实任务示例 ===
if __name__ == "__main__":
    run_agent("""
    线上反馈：最近 24 小时电商类广告的 win_rate 下降了 15%，但 CPM 没明显变化。
    请：
    1. 排查可能的原因（看 bidding 逻辑、budget_pacer 是否有异常）
    2. 如果发现 bug，修复它
    3. 写一个回归测试覆盖该 case
    4. 用昨天的流量做 dry-run 模拟，确认修复有效
    5. 输出一份变更说明（适合贴在 PR 描述里）
    """)