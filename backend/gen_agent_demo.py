"""生成演示模式的 Agent 预置对话缓存（真实 key 跑一遍，工具读 demo 假数据）。

用法（backend/ 目录，不要设 DEMO_MODE 环境变量）：
    python gen_agent_demo.py

与 gen_demo_cache.py 同理：真实 key 调 API，但企业/简历全来自 demo_data/ 虚构数据，
AI 工具复用已生成的 demo_cache。结果写进 demo_cache/agent_demos.json，demo 模式回放。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config

# 1. 数据目录切到 demo（工具读虚构企业、虚构简历、demo 岗位库），保持 DEMO_MODE=False 走真实 Agent 循环
config.DATA_DIR = config.BASE_DIR / "demo_data"
config.DB_PATH = config.DATA_DIR / "tasks.db"

CACHE = Path(__file__).resolve().parent / "demo_cache"

import ai_assistant  # noqa: E402


def _read_json(name):
    p = CACHE / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _read_text(name):
    p = CACHE / name
    return p.read_text(encoding="utf-8") if p.exists() else None


# 2. 让 AI 工具复用现有 demo_cache（周报/选岗/面试准备/作品集），不重新调 LLM
ai_assistant._demo_read_json = _read_json
ai_assistant._demo_read_text = _read_text

import agent  # noqa: E402

PRESETS = [
    {"prompt": "帮我看看有哪些岗位快截止了", "keywords": ["截止", "待推进", "快截止", "看板"]},
    {"prompt": "帮我推荐几个 AI 产品岗", "keywords": ["推荐", "选岗", "产品岗"]},
    {"prompt": "帮我生成这周的周报", "keywords": ["周报", "复盘"]},
]


def main():
    demos = []
    for p in PRESETS:
        print(f"[agent-demo] {p['prompt']} …")
        reply, tool_log = agent.run(p["prompt"])
        demos.append({"prompt": p["prompt"], "keywords": p["keywords"],
                      "reply": reply, "tool_log": tool_log})
        print(f"  -> 工具 {len(tool_log)} 次：{[t['tool'] for t in tool_log]}")
    (CACHE / "agent_demos.json").write_text(
        json.dumps(demos, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[agent-demo] 完成 ->", CACHE / "agent_demos.json")


if __name__ == "__main__":
    main()
