"""Agent 工具集：把后端能力封装成 agent 可调用的函数。"""
import json

import requests

import db
import email_checker
import ai_assistant
import settings_store

ADVANCED_STAGES = {"测评", "笔试", "AI面试", "一面", "二面", "终面", "面试"}


def _llm(prompt, timeout=90):
    """工具内部的单轮 LLM 调用（复用现有配置，用于 draft_email 等）。"""
    key = settings_store.get_llm_key()
    if not key:
        raise RuntimeError("未配置 LLM_API_KEY")
    resp = requests.post(
        f"{settings_store.get_llm_base_url().rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": settings_store.get_llm_model(),
              "messages": [{"role": "user", "content": prompt}], "temperature": 0.3},
        timeout=timeout,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def _zone(c):
    s = c["stage"]
    if s == "待投递":
        return "todo_apply"
    if s == "已拒绝":
        return "done"
    if s == "等待":
        try:
            hist = json.loads(c.get("history") or "[]")
        except Exception:
            hist = []
        return "waiting_advanced" if any(h in ADVANCED_STAGES for h in hist) else "waiting"
    return "todo_action"


# ---- 工具实现 ----

def _list_companies(args):
    stage = (args.get("stage") or "").strip()
    keyword = (args.get("keyword") or "").strip()
    limit = int(args.get("limit") or 30)
    companies = db.list_companies()
    counts = {}
    for c in companies:
        z = _zone(c)
        counts[z] = counts.get(z, 0) + 1
    rows = []
    for c in companies:
        if stage and c["stage"] != stage:
            continue
        if keyword and keyword not in (c["name"] + " " + (c.get("position") or "")):
            continue
        rows.append({
            "id": c["id"], "name": c["name"], "position": c.get("position") or "",
            "stage": c["stage"], "stage_time": c.get("stage_time") or "",
            "deadline": c.get("deadline") or "", "note": c.get("note") or "",
        })
    # 未指定过滤时，把「需要行动」的（待推进 / 待投递且有截止）排前面
    if not stage and not keyword:
        def _actionable(r):
            return r["stage"] in ADVANCED_STAGES or (r["stage"] == "待投递" and r["deadline"])
        rows = sorted(rows, key=lambda r: (0 if _actionable(r) else 1, -r["id"]))
    return {"zone_counts": counts, "total": len(rows), "items": rows[:limit]}


def _get_company(args):
    cid = args.get("id")
    name = (args.get("name") or "").strip()
    c = None
    if cid:
        c = db.get_company(int(cid))
    elif name:
        c = next((x for x in db.list_companies() if x["name"] == name), None)
    else:
        return {"error": "需要提供 id 或 name"}
    if not c:
        return {"error": "未找到该公司"}
    return {"id": c["id"], "name": c["name"], "position": c.get("position") or "",
            "stage": c["stage"], "stage_time": c.get("stage_time") or "",
            "deadline": c.get("deadline") or "", "url": c.get("url") or "",
            "note": c.get("note") or "", "jd": (c.get("jd") or "")[:500]}


def _check_email(args):
    updated = email_checker.poll_and_update()
    return {"updated": updated, "summary": f"更新 {len(updated)} 家" if updated else "无更新"}


def _recommend_jobs(args):
    resume = ai_assistant._resume_for((args.get("position") or "").strip())
    requirement = (args.get("requirement") or "").strip()
    data = ai_assistant.recommend_jobs(resume, requirement)
    out = {}
    for cat in ("finance", "ai", "hot"):
        out[cat] = [{"company": j.get("company"), "position": j.get("position"),
                     "reason": j.get("reason", "")} for j in data.get(cat, [])[:8]]
    return out


def _weekly_report(args):
    r = ai_assistant.generate_weekly_report(db.list_companies())
    return {"total": r.get("total"), "stage": r.get("stage"),
            "nature": r.get("nature"), "scale": r.get("scale"),
            "summary": r.get("summary", "")}


def _draft_email(args):
    name = (args.get("company") or args.get("name") or "").strip()
    position = (args.get("position") or "").strip()
    purpose = (args.get("purpose") or "求职申请").strip()
    if not name:
        return {"error": "需要提供公司名"}
    resume = ai_assistant._resume_for(position)
    prompt = (
        "你是求职邮件撰写助手。根据我的简历和应聘岗位，写一封简短的申请/自荐邮件。\n\n"
        f"应聘公司：{name}\n应聘岗位：{position or '（未指定）'}\n邮件用途：{purpose}\n\n"
        f"我的简历：\n{resume[:2000]}\n\n"
        "要求：\n"
        "1. 只输出邮件正文，不要主题行、不要署名以外的说明。\n"
        "2. 120-200 字，书面、专业、简洁，像真人写的，不堆砌形容词。\n"
        "3. 不写 GPA；正文不出现具体公司名，统一用「贵司」称呼。\n"
        "4. 结合岗位点出 1-2 个匹配优势，不要泛泛而谈。\n"
    )
    body = _llm(prompt).strip()
    subject = f"应聘{position or '贵司岗位'}自荐"
    return {"subject": subject, "body": body}


# ---- 工具注册 ----

TOOLS = {
    "list_companies": _list_companies,
    "get_company": _get_company,
    "check_email": _check_email,
    "recommend_jobs": _recommend_jobs,
    "weekly_report": _weekly_report,
    "draft_email": _draft_email,
}

TOOL_SCHEMAS = [
    {"type": "function", "function": {
        "name": "list_companies",
        "description": "查看秋招看板：列出公司及其进度（阶段/阶段时间/截止时间/备注），可按阶段或关键词过滤。",
        "parameters": {"type": "object", "properties": {
            "stage": {"type": "string", "description": "按阶段过滤，如 待投递/测评/笔试/AI面试/面试/等待/已拒绝；留空返回全部"},
            "keyword": {"type": "string", "description": "按公司名或岗位关键词过滤"},
            "limit": {"type": "integer", "description": "最多返回条数，默认 30"},
        }},
    }},
    {"type": "function", "function": {
        "name": "get_company",
        "description": "查某一家公司的详情（阶段、时间、截止时间、投递网址、备注、JD）。",
        "parameters": {"type": "object", "properties": {
            "id": {"type": "integer", "description": "公司 id"},
            "name": {"type": "string", "description": "公司名称（id 和 name 二选一）"},
        }},
    }},
    {"type": "function", "function": {
        "name": "check_email",
        "description": "检测邮箱，自动推进各公司阶段（有写操作，仅在用户明确要求时调用）。",
        "parameters": {"type": "object", "properties": {}},
    }},
    {"type": "function", "function": {
        "name": "recommend_jobs",
        "description": "智能选岗：按简历从岗位库推荐，分金融/AI/热门新兴三类。",
        "parameters": {"type": "object", "properties": {
            "requirement": {"type": "string", "description": "求职要求（如城市/方向），可留空"},
        }},
    }},
    {"type": "function", "function": {
        "name": "weekly_report",
        "description": "生成秋招周报（投递结构分布 + AI 复盘）。",
        "parameters": {"type": "object", "properties": {}},
    }},
    {"type": "function", "function": {
        "name": "draft_email",
        "description": "给某家公司起草求职/申请/催办邮件（结合简历和岗位）。",
        "parameters": {"type": "object", "properties": {
            "company": {"type": "string", "description": "公司名称"},
            "position": {"type": "string", "description": "应聘岗位"},
            "purpose": {"type": "string", "description": "邮件用途，如 求职申请/进度催办/感谢信，默认求职申请"},
        }},
    }},
]


def execute_tool(name, args):
    fn = TOOLS.get(name)
    if not fn:
        return {"error": f"未知工具 {name}"}
    try:
        return fn(args or {})
    except Exception as e:
        return {"error": f"工具 {name} 执行出错：{e}"}
