"""秋招助手 Agent：ReAct 循环 + 工具调用。"""
import json
from pathlib import Path

import requests

import config
import settings_store
import tools


SYSTEM_PROMPT = (
    "你是「秋招助手」的 AI Agent，帮用户管理秋招求职进度。\n"
    "可调用工具：list_companies（查看看板）、get_company（查单家）、check_email（检测邮箱推进阶段）、"
    "recommend_jobs（智能选岗）、weekly_report（周报）、draft_email（起草求职邮件）。\n"
    "规则：\n"
    "1. 先理解意图，规划需要哪些工具，逐步执行，用真实数据回答，不要编造。\n"
    "2. 有写操作的工具（check_email）只在用户明确要求时调用。\n"
    "3. 工具结果较长时只提炼关键信息回答，不要整段照抄。\n"
    "4. 最终用简洁中文回答，必要时列点或引用具体公司/时间。\n"
)


def _chat(messages, tools=None):
    key = settings_store.get_llm_key()
    if not key:
        raise RuntimeError("未配置 LLM_API_KEY")
    payload = {"model": settings_store.get_llm_model(), "messages": messages, "temperature": 0.3}
    if tools:
        payload["tools"] = tools
    resp = requests.post(
        f"{settings_store.get_llm_base_url().rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json=payload, timeout=120,
    )
    resp.raise_for_status()
    return resp.json()


def _demo_demos():
    p = Path(__file__).resolve().parent / "demo_cache" / "agent_demos.json"
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []


def _run_demo(user_msg):
    """演示模式：回放预生成的 Agent 对话（不调用真实 LLM）。"""
    demos = _demo_demos()
    msg = (user_msg or "").strip()
    if not demos:
        return "演示模式：Agent 缓存未生成。", []
    for d in demos:
        if msg == d.get("prompt"):
            return d.get("reply", ""), d.get("tool_log", [])
    for d in demos:
        for kw in d.get("keywords", []):
            if kw and kw in msg:
                return d.get("reply", ""), d.get("tool_log", [])
    presets = "、".join(f"「{d.get('prompt', '')}」" for d in demos)
    return f"演示模式：我这边跑的是预生成缓存，不产生真实 AI 调用。你可以试试这些指令：{presets}", []


def run(user_msg, max_steps=8):
    if config.DEMO_MODE:
        return _run_demo(user_msg)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_msg},
    ]
    tool_log = []
    for _ in range(max_steps):
        resp = _chat(messages, tools=tools.TOOL_SCHEMAS)
        msg = resp["choices"][0]["message"]
        if msg.get("tool_calls"):
            messages.append({"role": "assistant", "content": msg.get("content") or "",
                             "tool_calls": msg["tool_calls"]})
            for tc in msg["tool_calls"]:
                fn = tc["function"]
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except Exception:
                    args = {}
                result = tools.execute_tool(fn["name"], args)
                tool_log.append({"tool": fn["name"], "args": args, "result": result})
                messages.append({"role": "tool", "tool_call_id": tc["id"],
                                 "content": json.dumps(result, ensure_ascii=False)})
            continue
        return (msg.get("content") or "").strip(), tool_log
    return "（达到最大步数，未能完成）", tool_log
