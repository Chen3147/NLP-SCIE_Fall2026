import hashlib
import json
import re

from model_api import MAX_TOKENS, ModelError
from sources import PROJECT

PROMPT = (PROJECT / "prompt.txt").read_text(encoding="utf-8")
PROMPT_VERSION = hashlib.sha256(PROMPT.encode()).hexdigest()[:12]
BLOCKED_STATES = {"insufficient_evidence", "missing_conditions"}
PART_STATES = BLOCKED_STATES | {"answered"}
STATES = PART_STATES | {"partial"}
MARKER = re.compile(r"\[(E\d+)\]")
PART_NUMBER = re.compile(r"(?:^|[\n。！？；;])\s*(?:[（(]([0-9]+)[）)]|([0-9]+)[、．.）)](?![0-9]))")


def numbered_parts(question):
    part_ids = [match.group(1) or match.group(2) for match in PART_NUMBER.finditer(question)]
    return part_ids if len(part_ids) > 1 and part_ids == [str(i) for i in range(1, len(part_ids) + 1)] else []


def validate_parts(parts, status, mode, expected_parts):
    if parts is None:
        if status == "partial" or expected_parts:
            raise ValueError("按 part_ids 的顺序给出各分问 parts")
        return set()
    if not isinstance(parts, list) or not parts:
        raise ValueError("parts 必须是非空分问列表")

    part_ids, part_states, markers = [], set(), set()
    for part in parts:
        if not isinstance(part, dict):
            raise ValueError("分问须为 JSON 对象")
        part_id = part.get("id")
        state = part.get("status")
        body = part.get("answer")
        reason = part.get("reason")
        evidence = part.get("evidence_ids")
        if not isinstance(part_id, str) or not part_id.strip() or part_id in part_ids:
            raise ValueError("每个分问需有唯一的非空 id")
        if not isinstance(state, str) or state not in PART_STATES:
            raise ValueError("分问 status 无效")
        if not isinstance(body, str) or not isinstance(reason, str):
            raise ValueError("分问 answer 和 reason 须为字符串")
        if not isinstance(evidence, list) or any(not isinstance(e, str) for e in evidence):
            raise ValueError("分问 evidence_ids 须为字符串列表")
        part_ids.append(part_id)
        part_states.add(state)

        mentioned = set(MARKER.findall(body))
        if mentioned != set(evidence) or (mode == "baseline" and mentioned):
            raise ValueError("分问引用必须与对应正文和运行模式一致")
        if state == "answered":
            if not body.strip() or reason.strip() or (mode == "rag" and not mentioned):
                raise ValueError("可答分问应提供结论和实际引用，reason 留空")
        elif body.strip() or evidence or not reason.strip():
            raise ValueError("未回答的分问只填写具体缺项")
        markers.update(mentioned)

    if expected_parts and part_ids != expected_parts:
        raise ValueError("parts 的 id 和顺序必须与 part_ids 一致")
    if part_states == {"answered"}:
        expected_status = "answered"
    elif "answered" in part_states:
        expected_status = "partial"
    elif "missing_conditions" in part_states:
        expected_status = "missing_conditions"
    else:
        expected_status = "insufficient_evidence"
    if status != expected_status:
        raise ValueError("整体 status 必须与各分问状态一致")
    return markers


def parse_answer(content, evidence_ids, mode, *, expected_parts=()):
    try:
        answer = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError("返回为空或无法解析为 JSON") from exc
    if not isinstance(answer, dict):
        raise ValueError("JSON 顶层必须是对象")
    status = answer.get("status")
    body = answer.get("answer")
    reason = answer.get("reason")
    citations = answer.get("citations")
    if not isinstance(status, str) or status not in STATES:
        raise ValueError("status 无效")
    if not isinstance(body, str) or not isinstance(reason, str) or not isinstance(citations, list):
        raise ValueError("answer、reason 或 citations 类型错误")
    part_markers = validate_parts(answer.get("parts"), status, mode, expected_parts)
    if status in BLOCKED_STATES:
        if not reason.strip() or body.strip() or citations:
            raise ValueError("拒答需填写 reason，且 answer 与 citations 应为空")
        return answer
    if not body.strip() or bool(reason.strip()) != (status == "partial"):
        raise ValueError("可答时填写 answer，部分可答时还应填写 reason")
    for citation in citations:
        if (
            not isinstance(citation, dict)
            or not isinstance(citation.get("evidence_id"), str)
            or not isinstance(citation.get("claim"), str)
            or not citation["claim"].strip()
        ):
            raise ValueError("引用须包含 evidence_id 和 claim")
    cited = {citation["evidence_id"] for citation in citations}
    mentioned = set(MARKER.findall(body))
    if mode == "rag":
        if not mentioned or not part_markers <= mentioned <= cited <= evidence_ids:
            raise ValueError("整体和分问引用必须对应，且只使用本次检索提供的编号")
        answer["citations"] = [citation for citation in citations if citation["evidence_id"] in mentioned]
    elif cited or mentioned:
        raise ValueError("基线答案的引用列表与正文引用标记应为空")
    return answer


def answer_question(question, service, retriever=None, *, mode="rag"):
    question = question.strip()
    if not question:
        raise ValueError("请输入问题。")
    if mode not in {"rag", "baseline"} or (mode == "rag" and retriever is None):
        raise ValueError("问答模式或检索器配置无效。")

    primary, extra = retriever.search(question) if mode == "rag" else ([], [])
    evidence = {
        f"E{i}": chunk for i, chunk in enumerate([*primary, *extra], 1)
    }
    part_ids = numbered_parts(question)
    payload = {
        "mode": mode,
        "question": question,
        "evidence": [
            {"id": key, "section": chunk["section"], "text": chunk["text"]}
            for key, chunk in evidence.items()
        ],
    }
    if part_ids:
        payload["part_ids"] = part_ids
    base = {
        "prompt_version": PROMPT_VERSION, "mode": mode,
        "primary_ids": [chunk["id"] for chunk in primary],
        "evidence": evidence, "attempts": [],
    }
    if mode == "rag" and not evidence:
        return {
            **base, "model": None, "status": "insufficient_evidence",
            "answer": "", "citations": [], "reason": "没有检索到可用的讲义片段。",
        }

    max_tokens = MAX_TOKENS
    for _ in range(2):
        content, finish, model, usage = service.generate(PROMPT, payload, max_tokens=max_tokens)
        base["attempts"].append({"content": content, "finish_reason": finish, "model": model, "usage": usage})
        try:
            if finish == "length":
                raise ValueError("生成达到长度上限")
            if finish not in {"stop", None}:
                raise ValueError("生成提前停止")
            parsed = parse_answer(content, set(evidence), mode, expected_parts=part_ids)
            return {**base, **parsed, "model": model}
        except ValueError as exc:
            payload["format_correction"] = str(exc)
            if finish == "length":
                max_tokens = MAX_TOKENS * 2
            last_error = exc
    error = ModelError(f"DeepSeek 返回未通过校验。{last_error}。请重试。")
    error.attempts = base["attempts"]
    raise error
