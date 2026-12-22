"""Explicit rule-based decisions when the configured model is not installed."""
import json
from urllib.request import urlopen
from smolagents.models import Model, ChatMessage, MessageRole, ChatMessageToolCall, ChatMessageToolCallFunction


def model_available(model_id):
    try:
        with urlopen("http://127.0.0.1:11434/api/tags", timeout=1) as response:
            names = {m["name"] for m in json.load(response)["models"]}
        return model_id in names or model_id + ":latest" in names
    except (OSError, ValueError, TypeError, KeyError):
        return False


def rule_decision(agent):
    """Run through the same allowed actions, validation, tool calls and final answer."""
    req = agent.request
    floors, _ = agent._facts()
    allowed = agent._workflow_tools()
    if allowed == {"final_answer"}:
        return "final_answer", {"answer": ""}
    if "locate_facility" in allowed:
        return "locate_facility", dict(facility=req.place, floor=(req.floors or [0])[0])
    if "search_catalog" in allowed:
        title, author = req.book_query
        return "search_catalog", dict(title=title, author=author)
    if "locate_book" in allowed:
        return "locate_book", dict(record_id=req.record_id)
    for name in ("get_my_seats", "release_seats"):
        if name in allowed:
            return name, {}
    for name in ("assign_seats", "change_seats"):
        if name in allowed and not req.read_only and (req.book or req.management == "change"):
            return name, {"option": min(req.offers)}
    if req.selection.seat_id and req.read_only and not agent.query_cache:
        return "get_library_status", {"floor": int(req.selection.seat_id.split("F")[0])}
    if ("get_library_status" in allowed and not agent.query_cache and req.floors
            and req.seat_intent and not req.read_only and not req.shorthand):
        return "get_library_status", {"floor": req.floors[0], "select_seat": True}
    if "find_seat_options" in allowed and req.seat_intent and (
            req.find or not req.read_only or "get_library_status" not in allowed):
        valid = agent._search_floors(floors)
        if valid:
            return "find_seat_options", dict(floor=min(valid), count=req.selection.count,
                                             preview_only=req.read_only, required=",".join(sorted(req.selection.required)))
    if "get_library_status" in allowed:
        remaining = [n for n in req.floors if n not in floors]
        return "get_library_status", {"floor": remaining[0] if len(remaining) == 1 else 0}
    return "final_answer", {"answer": ""}


class RuleModel(Model):
    def generate(self, messages, **kwargs):
        name, args = rule_decision(self.agent)
        call = ChatMessageToolCall(ChatMessageToolCallFunction(args, name), str(self.agent.step_number), "function")
        return ChatMessage(MessageRole.ASSISTANT, tool_calls=[call])
