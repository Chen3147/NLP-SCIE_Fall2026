"""Campus policy, native tool history, and answers grounded in the simulator."""

import json
import re
from datetime import date
from dataclasses import dataclass

from smolagents import OpenAIModel, ToolCallingAgent
from smolagents.agents import ActionOutput, ToolOutput
from smolagents.memory import ActionStep, TaskStep
from smolagents.models import ChatMessage, MessageRole
from smolagents.utils import AgentParsingError, AgentToolExecutionError

from seat_options import FEATURES
from library_info import info_answer
from decision_prompt import OPEN_PROMPT, NEXT_PROMPT

SCOPE = "这个问题超出了我的服务范围。可以问“三楼还有空位吗”“饮水机在哪”，也可以查书、安排自习或复习课程。"
FLOOR_NAMES = {1: "一楼", 2: "二楼", 3: "三楼", 4: "四楼", 5: "五楼"}
DIGITS = dict(zip("零一二三四五六七八九", range(10)))
FLOOR_COUNT = re.compile(r"(?:几|多少)\s*(?:个)?\s*(?:层楼|楼层|层|楼高)|(?:共有|一共有|总共)[一二三四五六七八九十0-9]+层")
SEAT_QUESTION = re.compile(r"分区|区域|几人|多少人|人数|几座|多少座|有座|空位|座位|位置|座儿|空座|座席|满座|满员|坐|还有位|有位|没位|余位|容量|空不空|满[了没不吗么]|排队")
CONTINUATION = re.compile(
    r"(?:那就|就|换成|改成|那就选|选)(?:[1-5一二三四五](?:楼|层|[Ff])|这个|这层|它)[吧。！!]*"
)


@dataclass(frozen=True)
class DecisionStep:
    step: int
    choices: tuple[str, ...]
    mode: str


@dataclass(frozen=True)
class IncompleteStep:
    step: int
    reason: str


class CampusModel(OpenAIModel):
    def _prepare_completion_kwargs(self, messages, **kwargs):
        # The base adapter flattens tool results to user text. Keep Ollama's
        # native assistant/tool messages, with a matching ID for each result.
        options = super()._prepare_completion_kwargs([], **kwargs)
        options["messages"] = messages
        return options


class CampusAgent(ToolCallingAgent):
    # The old restricted prompt remains available for the paired evaluation.
    open_first = True
    entry_tools = frozenset({"get_library_status", "find_seat_options", "get_my_seats",
                             "locate_facility", "search_catalog"})

    def __init__(self, today: date, world, request, **kwargs):
        self.world = world
        self.request = request
        self.today = today
        self.query_cache = {}
        self.observations_by_id = {}
        self.followup = None
        super().__init__(**kwargs)

    def initialize_system_prompt(self):
        return self.instructions

    @property
    def question(self):
        return self.task

    def run(self, task, *args, **kwargs):
        self.last_failure = None
        self.reviewed = set()
        self.review = None
        self.rejected_tools = set()
        self.query_cache.clear()
        self.observations_by_id.clear()
        self.request.parse(task)
        req = self.request
        if self.followup:
            # Context can fill missing read parameters, never authorize a write.
            req.read_only = True
            req.management = None
        req.generation = self.world.generation
        req.continued = False
        if hasattr(self.world, "continuation"):
            prior = self.world.continuation(req.student, req.token, req.conversation)
            if not self.followup and prior and CONTINUATION.fullmatch(task):
                req.selection, target, req.management = prior
                req.floors = req.floors or [target]
                req.count_explicit = req.continued = req.shorthand = req.find = req.seat_intent = True
                req.read_only = False
        return super().run(task, *args, **kwargs)

    def _requested_floors(self):
        return self.request.floors

    def scope_message(self, question):
        if re.fullmatch(r"(?:你[好呀]|您好|嗨|哈[啰喽]|hi|hello|在吗)[呀啊！!？?。\s]*", question, re.I):
            return "你好，我是知伴。你可以先问“三楼有座位吗”，再追问“那二楼呢”。也可以让我查书、找设施或安排自习。"
        if self.request.book_query:
            return None
        has_library = "图书馆" in question or bool(self.request.floors)
        if re.search(r"体育馆|演唱会|电影院|餐厅|食堂", question):
            return SCOPE
        if re.search(r"明天|后天|明日|下周|昨天|(?<!\d)(?!11月1日)\d+月\d+日", question):
            return "模拟日期为 2026 年 11 月 1 日，仅支持当前模拟时刻的查询和分座。"
        floors = self._requested_floors()
        if has_library and floors and any(floor not in FLOOR_NAMES for floor in floors):
            return "查不到该楼层，图书馆空位查询支持一至五楼。"
        if self.request.place:
            return None
        req = self.request
        if req.management == "exit":
            return "请在出馆面板刷脸或刷学生证，验证通过后自动释放本人座位。"
        if req.management and "get_my_seats" not in self.tools:
            return "请在网页模拟刷脸入馆后管理个人座位。"
        if req.management == "change" and req.selection.count != 1:
            return "一次只能更换本人座位，同行同学请分别操作。"
        if req.management:
            return None
        if self.request.non_seating or (not self.request.seat_intent and self._unclear_task()):
            return SCOPE
        return None

    def _unclear_task(self):
        # A new paraphrase may be a seat request. Let the model resolve it
        # or decline it without having to call a library tool.
        return not (self.request.find or self.request.selection.seat_id or self.request.by_zone
                    or FLOOR_COUNT.search(self.question) or SEAT_QUESTION.search(self.question))

    def _step_stream(self, memory_step):
        immediate = self.scope_message(self.question)
        if immediate:
            yield ActionOutput(output=immediate, is_final_answer=True)
            return
        choices = tuple(t.name for t in self.tools_and_managed_agents)
        mode = "open" if self._open_turn() else (
            "retry" if self.step_number > 1 and not self.query_cache else
            "decision" if self.open_first and len(choices) > 1 else "workflow")
        yield DecisionStep(self.step_number, choices, mode)
        try:
            yield from super()._step_stream(memory_step)
        except AgentParsingError:
            review = self._review_completion()
            if review:
                yield review
            elif memory_step.model_output and "final_answer" in self._allowed():
                memory_step.action_output = self._final_answer(memory_step.model_output)
                yield ActionOutput(output=memory_step.action_output, is_final_answer=True)
            else:
                raise

    def _review_completion(self):
        """Ask once per unmet goal. Never manufacture a model call or force a write."""
        if not self.open_first or self._complete() or self.request.continued:
            return None
        req = self.request
        if not self.query_cache:
            reason = "尚未取得与问题相符的查询结果。"
        elif req.record_id:
            reason = "只有书目编号，还没有这本书的馆藏位置。"
        elif req.offers and (req.book or req.management == "change"):
            reason = "只查到了候选座位，还没有选座成功的记录。"
        elif req.management == "release":
            reason = "已查到本人座位，还没有退座结果。"
        elif req.find and not req.offers and not any("options" in p for p in self.query_cache.values()):
            reason = "还没有查到符合条件的候选座位。"
        else:
            return None
        if reason in self.reviewed:
            return None
        self.reviewed.add(reason)
        self.review = IncompleteStep(self.step_number, reason)
        return self.review

    def _open_turn(self):
        return (self.open_first and self.step_number == 1 and not self.request.continued
                and not self.query_cache and self.max_steps > 1)

    def _allowed(self):
        if self._open_turn():
            return self.entry_tools.intersection(self.tools)
        if self.open_first and not self.request.continued:
            return self._model_tools()
        return self._workflow_tools()

    def _model_tools(self):
        """Let the model stop, clarify or continue. Writes require live prerequisites."""
        req = self.request
        allowed = {"final_answer"}
        seats, errors = self._facts()
        if (self.step_number >= self.max_steps or req.committed or req.released or errors
                or any(p.get("closed") for p in self.query_cache.values())):
            return allowed
        if not self.query_cache:
            return allowed | (self.entry_tools.intersection(self.tools) - self.rejected_tools)
        if req.book_query:
            if req.record_id and not any("shelf" in p for p in self.query_cache.values()):
                allowed.add("locate_book")
            return allowed
        if req.place or req.management == "mine":
            return allowed
        if req.management and req.mine is None:
            return allowed | {"get_my_seats"}
        if req.management and not req.mine.get("seat"):
            return allowed
        if req.management == "release":
            return allowed | {"release_seats"}
        if req.offers:
            if req.seat_intent and not req.read_only:
                allowed.add("change_seats" if req.management == "change" else "assign_seats")
            return allowed
        if req.find and self._search_floors(seats):
            allowed.add("find_seat_options")
        if (set(req.floors or FLOOR_NAMES) - seats.keys() or req.other) and not req.management:
            allowed.add("get_library_status")
        return allowed

    def _workflow_tools(self):
        if self.step_number >= self.max_steps:
            return {"final_answer"}
        seats, errors = self._facts()
        if errors & {"out_of_scope", "timeout", "closed", "reset", "invalid_floor", "invalid_count", "future_conflict", "unsupported_feature", "invalid_arguments"}:
            return {"final_answer"}
        if any(p.get("closed") for p in self.query_cache.values()):
            return {"final_answer"}
        req = self.request
        question = self.question
        if req.committed or req.released or errors:
            return {"final_answer"}
        if req.place:
            return {"final_answer"} if self.query_cache else {"locate_facility"}
        if req.book_query:
            if not self.query_cache:
                return {"search_catalog"}
            if req.record_id and not any("shelf" in p for p in self.query_cache.values()):
                return {"locate_book"}
            return {"final_answer"}
        if req.management:
            if req.mine is None:
                return {"get_my_seats"}
            if req.management == "mine" or not req.mine["seat"]:
                return {"final_answer"}
            if req.management == "release":
                return {"release_seats"}
            if req.offers:
                return {"change_seats"}
            return {"find_seat_options"} if self._search_floors(seats) else {"final_answer"}
        if not self.query_cache:
            if req.read_only and not req.find and not req.management:
                return {"get_library_status"}
            if req.shorthand:
                return {"find_seat_options"}
            if self._unclear_task():
                # A generic occupancy report cannot answer an unrelated question.
                return {"find_seat_options", "final_answer"}
            return {"get_library_status", "find_seat_options"}
        if not req.find:
            missing = set(req.floors or FLOOR_NAMES) - seats.keys()
            conditional = re.search(r"如果满|满了就|满了再|满座再|如果没", question)
            if missing and (not conditional or not self._primary_available(seats)):
                return {"get_library_status"}
            return {"final_answer"}
        if req.offers:
            if req.read_only:
                return {"final_answer"}
            # For ambiguous wording the model can resolve intent after seeing
            # the candidates. Explicit no-booking requests always take priority.
            return {"assign_seats"} if req.book else {"assign_seats", "final_answer"}
        if not self._search_floors(seats):
            return {"final_answer"}
        if req.other and len(seats) < len(FLOOR_NAMES) and not self._primary_available(seats):
            if "最多" in question:
                return {"get_library_status"}
            return {"get_library_status", "find_seat_options"}
        return {"find_seat_options"}

    def _primary_available(self, seats):
        floors = self.request.floors
        return bool(floors and seats.get(floors[0], {}).get("available", 0) >= self.request.selection.count)

    def _search_floors(self, seats):
        req = self.request
        tried = {p["floor"] for p in self.query_cache.values() if "options" in p and not p["options"]}
        if not req.floors:
            return {0} - tried
        for floor in req.floors:
            if floor in tried or floor in seats and seats[floor]["available"] < req.selection.count:
                continue
            return {floor}
        if req.other:
            remaining = set(FLOOR_NAMES) - set(req.floors) - tried
            if len(seats) == len(FLOOR_NAMES) and "最多" in self.question and remaining:
                return {max(remaining, key=lambda floor: seats[floor]["available"])}
            return remaining
        return set()

    @property
    def tools_and_managed_agents(self):
        allowed = self._allowed()
        return [tool for tool in super().tools_and_managed_agents if tool.name in allowed]

    def _complete(self):
        return self._allowed() == {"final_answer"}

    def write_memory_to_messages(self, summary_mode=False):
        if self._open_turn():
            return [{"role": "system", "content": OPEN_PROMPT}, *self._question_messages()]
        autonomous = self.open_first and not self.request.continued
        instructions = NEXT_PROMPT if autonomous else self.instructions
        if not autonomous and self.request.management:
            instructions = ("你是图书馆座位管理员。一次调用一个工具。先用 get_my_seats 查询本人座位。"
                            "退座用 release_seats，换座先用 find_seat_options 查询一个候选，再用 change_seats。"
                            "根据已返回的事实用 final_answer 回答。")
        elif not autonomous and not self.query_cache and self.request.shorthand:
            instructions += f"这是简写选座。调用 find_seat_options，floor={(self.request.floors or [0])[0]}，count={self.request.selection.count}，条件已解析，不必补充属性。"
        elif not autonomous and not self.query_cache and self._unclear_task():
            instructions += ("先判断是否在描述想坐的地方。如果是，用 find_seat_options，未指定楼层用 0。"
                             "如果涉及其他事物，直接调用 final_answer，不要查询座位。")
        if (not autonomous and not self.query_cache and self.request.read_only and not self.request.find
                and not self.request.management and len(self.request.floors) == 1):
            instructions += f"本次只查指定楼层的统计或座位信息，get_library_status 的 floor 必须为 {self.request.floors[0]}。"
        if self.question.rstrip().endswith(("吗", "吗？", "吗?", "?", "？")):
            instructions += ("区分礼貌请求和询问信息。请你执行选座即使以问号结束也要分配，"
                             "询问有无、数量或详情才只查询。")
        if self._complete():
            instructions += "请根据实际结果调用 final_answer 结束，未成功分配不得声称成功。"
        if not autonomous and self.request.place:
            instructions = ("图书馆问路。先用 locate_facility，按原问题的设施和楼层查询，"
                            f"facility={self.request.place}，floor={(self.request.floors or [0])[0]}。"
                            "再用 final_answer 简短回答，不得编造地点。")
        elif not autonomous and self.request.book_query:
            instructions = ("图书馆书目检索。先调用 search_catalog，传入书名 title 和作者 author，"
                            "没有作者则省略。仅在唯一精确匹配时使用 locate_book 查询位置。"
                            "不匹配或得到位置后用 final_answer 简短回答。")
        messages = [{"role": "system", "content": instructions}]
        for step in self.memory.steps:
            if isinstance(step, TaskStep):
                if self.followup:
                    messages.extend(self._question_messages())
                    continue
                text = self.request.normalized
                if self.request.continued:
                    spec = self.request.selection
                    attrs = "、".join(FEATURES[k] for k in sorted(spec.required))
                    text += f"（确认上次的备选楼层：{FLOOR_NAMES[self.request.floors[0]]}，{spec.count}人，{attrs}）"
                messages.append({"role": "user", "content": text})
            elif isinstance(step, ActionStep):
                if step.tool_calls:
                    calls = [call.dict() for call in step.tool_calls]
                    for call in calls:
                        arguments = call["function"]["arguments"]
                        call["function"]["arguments"] = json.dumps(arguments, ensure_ascii=False)
                    messages.append({"role": "assistant", "tool_calls": calls})
                    for call in calls:
                        text = self.observations_by_id.get(call["id"], "查询未完成")
                        messages.append({"role": "tool", "tool_call_id": call["id"], "content": text})
                if step.error:
                    messages.append({"role": "user", "content": "上一轮出错。请改正参数，或结束并说明查不到。"})
        if autonomous:
            if self.rejected_tools and not self.query_cache:
                goal = "沿用原座位的条件，更换本人的座位" if self.request.repeat else self.request.normalized
                messages.append({"role":"user", "content":"上轮工具不适合这个请求。请重新判断需要查询什么：" + goal})
            elif (self.request.offers and not self._complete() and self.request.book
                    and self.request.shorthand and not self.request.management
                    and not (self.review and self.review.step == self.step_number - 1)):
                messages.append({"role":"user","content":"学生已经申请分座，候选查询成功，但还没有分座记录。请根据查询结果，调用合适的工具完成分座。若条件不满足，说明原因。"})
            elif self.review and self.review.step == self.step_number - 1:
                messages.append({"role":"user","content":self.review.reason +
                                 "请对照原请求重新选择下一步工具。若信息不足或未获授权，请明确说明，不能声称已完成。"})
            elif not self._complete():
                # Small models often reply in prose immediately after a tool message.
                # Restate the goal, not a tool name, argument or expected next step.
                messages.append({"role":"user","content":"请根据刚才的工具返回，继续完成我的请求："
                                 + self.request.normalized + "。请调用工具执行下一步，查询到候选不代表已经完成。"})
            return messages
        if self.request.management and self.request.mine is None:
            messages.append({"role":"user", "content":"请先调用 get_my_seats，不传参数，核对本人原座位。"})
            return messages
        if not self.query_cache:
            if self.step_number > 1 and self.request.floors:
                messages.append({"role":"user", "content":f"请修正楼层参数，指定楼层 floor={self.request.floors[0]}。"})
            return messages
        allowed = self._allowed()
        hint = "本轮只调用一个可用工具：" + "、".join(sorted(allowed)) + "。"
        seats, _ = self._facts()
        if "locate_book" in allowed:
            hint += "请从上轮唯一匹配的记录中读取编号，不要推测编号。"
        if "get_library_status" in allowed:
            floors = self.request.floors
            if not seats and floors and (self.request.find or len(floors) == 1 or "满" in self.question):
                hint += f"先查首选楼层 floor={floors[0]}。"
            elif seats and floors and not self.request.other:
                hint += f"还需查询 {sorted(set(floors) - seats.keys())}。"
            else:
                hint += "全馆查询 floor=0。"
        if "find_seat_options" in allowed:
            floors = sorted(self._search_floors(seats))
            if len(floors) == 1:
                hint += f"请调用 find_seat_options，楼层参数必须为 floor={floors[0]}。"
            else:
                hint += f"候选楼层范围 {floors}。"
            if self.request.count_explicit:
                hint += f"count={self.request.selection.count}。"
        if "change_seats" in allowed:
            hint += "选择合适的一席，调用 change_seats，参数 option 为候选编号。"
        if "assign_seats" in allowed:
            if "final_answer" in allowed:
                hint += ("根据用户原话确认意图。直接描述所需位置、请你帮忙选座或留座，"
                         "调用 assign_seats，传入 option 编号。仅询问信息时调用 final_answer。")
            else:
                hint += "现在从候选中选出最符合要求的一组，调用 assign_seats，传入 option 编号。"
        if allowed == {"final_answer"}:
            hint += "用中文概括查到的事实，结束本次任务。"
        messages.append({"role": "user", "content": hint})
        return messages

    def _question_messages(self):
        if not self.followup:
            text = self.request.normalized
            if self.request.repeat and self.request.management == "change":
                text += "（沿用原座位的条件，更换本人的座位）"
            return [{"role": "user", "content": text}]
        previous, current = self.followup
        return [{"role":"user", "content":previous},
                {"role":"assistant", "content":"上次查询已结束。追问只查询，不执行选座。"},
                {"role":"user", "content":current}]

    def process_tool_calls(self, chat_message, memory_step):
        # Each subsequent decision must see the previous observation.
        chat_message.tool_calls = chat_message.tool_calls[:1]
        if chat_message.tool_calls and chat_message.tool_calls[0].function.name == "final_answer":
            review = self._review_completion()
            if review:
                yield review
                return
        if (self._complete() and chat_message.tool_calls
                and chat_message.tool_calls[0].function.name != "final_answer"):
            # No further action is legal. Finish from verified observations
            # instead of executing or repeating a stale model call.
            memory_step.action_output = self._answer()
            yield ActionOutput(output=memory_step.action_output, is_final_answer=True)
            return
        for event in super().process_tool_calls(chat_message, memory_step):
            if isinstance(event, ToolOutput) and not event.is_final_answer:
                self.observations_by_id[event.id] = event.observation
            yield event

    def execute_tool_call(self, tool_name, arguments):
        if tool_name not in self._allowed():
            raise AgentToolExecutionError("请选择当前可用工具。", self.logger)
        if tool_name == "final_answer":
            draft = arguments.get("answer") if isinstance(arguments, dict) else arguments
            return self._final_answer(draft)

        if self.open_first and not self.query_cache and not self.request.continued:
            # Never let an unrelated result complete a task or authorize a write.
            # A status lookup can also be a valid first step in a seat search.
            req = self.request
            if req.management:
                # A targeted change may look up candidates before checking the
                # current assignment. Only change_seats can commit the swap.
                compatible = tool_name == "get_my_seats" or (
                    req.management == "change" and not req.repeat and bool(req.floors)
                    and tool_name == "find_seat_options")
            elif req.place:
                compatible = tool_name == "locate_facility"
            elif req.book_query:
                compatible = tool_name == "search_catalog"
            else:
                compatible = tool_name == "get_library_status" or (
                    tool_name == "find_seat_options" and req.seat_intent
                    and (req.find or not req.read_only))
            if not compatible:
                self.rejected_tools.add(tool_name)
                return json.dumps({"error": "intent_conflict", "message": "工具与请求不符，未执行。请重新选择。"},
                                  ensure_ascii=False)

        normalized = arguments
        if tool_name in ("assign_seats", "change_seats") and isinstance(arguments, dict):
            self.request.book = not self.request.read_only
            option = arguments.get("option")
            if isinstance(option, str) and option.isdecimal():
                normalized = {**arguments, "option": int(option)}
        if tool_name in ("get_library_status", "find_seat_options"):
            if not isinstance(arguments, dict):
                return json.dumps({"error": "invalid_arguments"})
            normalized = dict(arguments or {})
            floor = normalized.get("floor", 0)
            if isinstance(floor, str):
                floor = floor.strip().rstrip("楼层Ff")
                floor = int(floor) if floor.isdecimal() else DIGITS.get(floor, -1)
            normalized["floor"] = floor
            if tool_name == "find_seat_options":
                if not self.request.seat_intent:
                    self.query_cache[("scope", "")] = {"error": "out_of_scope", "message": SCOPE}
                    return json.dumps(self.query_cache[("scope", "")], ensure_ascii=False)
                if self.request.continued:
                    # Resolve anaphora against the server-held offer, then recheck availability.
                    floor = normalized["floor"] = self.request.floors[0]
                    normalized["count"] = self.request.selection.count
                valid = self._search_floors(self._facts()[0])
                if type(floor) is not int or floor not in valid:
                    return json.dumps({"error": "location_mismatch", "allowed": sorted(valid)})
                normalized.setdefault("count", self.request.selection.count)
            elif self.request.floors and not self._facts()[0] and (self.request.find or len(self.request.floors) == 1):
                if floor != self.request.floors[0] and not (floor == 0 and self.request.other):
                    return json.dumps({"error": "first_floor", "floor": self.request.floors[0]})

        key = (tool_name, json.dumps(normalized, sort_keys=True, ensure_ascii=False))
        if key in self.query_cache:
            return json.dumps({**self.query_cache[key], "cached": True}, ensure_ascii=False)
        try:
            payload = json.loads(super().execute_tool_call(tool_name, normalized))
            if not isinstance(payload, dict):
                raise ValueError("Invalid tool response")
        except (AgentToolExecutionError, ValueError, TypeError) as error:
            # A failed mutation may already have happened. Never replay it.
            if tool_name in {"assign_seats", "change_seats", "release_seats"}:
                payload = {"error": "write_unknown", "message": "操作结果未确认，请先查“我的座位”，不要重复提交。"}
            elif isinstance(error.__cause__, TimeoutError):
                payload = {"error": "timeout", "message": "查询超时，暂时无法确认，请稍后重试。"}
            else:
                payload = {"error": "tool_failed", "message": "查询接口暂时不可用，请稍后重试。"}
        if tool_name == "search_catalog" and payload.get("status") == "exact":
            self.request.record_id = payload["records"][0]["id"]
        if (tool_name == "get_my_seats" and self.request.management == "change"
                and payload.get("seat") and not self.request.floors):
            self.request.floors = [payload["floor"]]
        if payload.get("error") == "seat_unavailable":
            self.query_cache = {k: p for k, p in self.query_cache.items() if "options" not in p}
        if payload.get("error") not in {"seat_unavailable", "wrong_count", "invalid_option"}:
            self.query_cache[key] = payload
        else:
            self.last_failure = payload["message"]
        return json.dumps(payload, ensure_ascii=False)

    def provide_final_answer(self, task):
        return ChatMessage(role=MessageRole.ASSISTANT, content=self._answer())

    def _final_answer(self, draft):
        answer = self._answer()
        if not isinstance(draft, str):
            return answer
        # Allow the model's wording for a standalone floor-count answer after
        # checking the entire sentence against the observed floor count.
        libraries, errors = self._facts()
        if len(libraries) == len(FLOOR_NAMES) and not errors and FLOOR_COUNT.search(self.question):
            count = len(libraries)
            numeral = next(word for word, value in DIGITS.items() if value == count)
            pattern = rf"(?:模拟数据中[，,：:]?)?(?:图书馆)?(?:一共|共有|共|有)?\s*(?:{count}|{numeral})\s*(?:个)?\s*(?:层楼|楼层|层)[。！!]?"
            if re.fullmatch(pattern, draft.strip()):
                return draft.strip()
        return answer

    def _facts(self):
        libraries, errors = {}, set()
        for payload in self.query_cache.values():
            if "error" in payload:
                errors.add(payload["error"])
            elif "floors" in payload:
                libraries.update((seat["floor"], seat) for seat in payload["floors"])
        return libraries, errors

    def _answer(self):
        for payload in self.query_cache.values():
            if payload.get("error") in {"tool_failed", "write_unknown", "timeout"}:
                return payload["message"]
        if not self.query_cache and not self.last_failure:
            return "未取得有效的查询结果，请补充楼层、座位条件、设施名称或书名后重试。"
        if self.request.place or self.request.book_query:
            return info_answer(self.request, self.query_cache.values())
        question = self.request.normalized
        libraries, errors = self._facts()
        if any(p.get("closed") for p in self.query_cache.values()):
            return "模拟图书馆已闭馆，开放时间为 08:00–22:00。"
        req = self.request
        if req.released:
            return req.released["message"]
        if errors:
            failure = next((p for p in self.query_cache.values() if p.get("error") in
                            {"outside", "party", "duplicate", "past", "stale", "invalid_action", "reset"}), None)
            if failure:
                return failure["message"]
        if req.management:
            if not req.mine:
                return "未能确认个人座位，请重新查询。"
            if not req.mine["seat"]:
                return "你已入馆，当前没有座位。"
            seat = req.mine["seat"]
            if req.management == "mine":
                since = req.mine["since"]
                return (f"你的座位是{req.mine['zone']} {seat['id']}（{'、'.join(seat['features'])}），"
                        f"{since // 60:02d}:{since % 60:02d} 入座。")
            if req.management == "release":
                return "没有完成退座，请核对当前座位。"
            if not req.committed:
                return self._seat_answer(libraries) + f"原座位 {seat['id']} 保留。"
        if self.request.selection.seat_id and not self.request.find and libraries:
            seat = next((f["seat"] for f in libraries.values() if "seat" in f), None)
            if seat is None:
                return "没有查到该座号。"
            status = {"available": "空闲", "occupied": "在座", "assigned": "已分配"}[seat["status"]]
            return f"{seat['id']} 在{seat['zone']}，当前{status}，{'、'.join(seat['features'])}。"
        if "out_of_scope" in errors or (not self.query_cache and not self.last_failure):
            return SCOPE
        if self.request.find and "timeout" not in errors:
            return self._seat_answer(libraries)
        requested = set(self._requested_floors())
        relevant = {floor: seat for floor, seat in libraries.items() if not requested or floor in requested}
        parts = []
        count_floors = FLOOR_COUNT.search(question) is not None
        if count_floors and libraries:
            parts.append(f"图书馆一共有{len(FLOOR_NAMES)}层。")
        report_seats = not count_floors or re.search("空位|座位|空座|容量|人数|在座|分区", question)
        if not requested and relevant and not self.request.by_zone and report_seats and re.search(
            r"一共|总共|合计|全馆|总座位|总容量|共有|图书馆有多少", question
        ):
            capacity = sum(f["capacity"] for f in relevant.values())
            available = sum(f["available"] for f in relevant.values())
            occupied = sum(f["occupied"] for f in relevant.values())
            parts.append(f"全馆共{capacity}座，在座{occupied}人，剩{available}个空位。")
            report_seats = bool(re.search("每层|各层|分别|最多", question))
        for floor, seat in (relevant.items() if report_seats else ()):
            if self.request.by_zone:
                zones = [zone for zone in seat.get("zones", [])
                         if not self.request.selection.zone or self.request.selection.zone == zone["code"]]
                if not zones:
                    parts.append(f"{FLOOR_NAMES[floor]}没有查到该分区。")
                for z in zones:
                    parts.append(f"{FLOOR_NAMES[floor]}{z['name']}共{z['capacity']}座，在座{z['occupied']}人，已分配{z['assigned']}座，空位{z['available']}个。")
                continue
            count = seat["available"]
            line = f"图书馆{FLOOR_NAMES[floor]}" + (f"还有{count}个空位" if count else "已满座（0个空位）")
            if re.search(r"总座|总计|容量|一共多少|共有|有多少个?座位", question):
                line += f"，共{seat['capacity']}个座位"
            if re.search("在座|多少人|几人|人数|已分配", question):
                line += f"，在座{seat['occupied']}人，已分配{seat['assigned']}座"
            parts.append(line + "。")
        if len(relevant) > 1 and re.search(r"最多|对比|比较|哪[一边个层]+多|哪边多", question):
            most = max(seat["available"] for seat in relevant.values())
            winners = [FLOOR_NAMES[floor] for floor, seat in relevant.items() if seat["available"] == most]
            parts.append(f"{'、'.join(winners)}空位最多，剩{most}个。")
        group = re.search(r"([0-9]+|[一二三四五六七八九十]{1,3})\s*(?:个)?人", question)
        if group and len(relevant) == 1 and re.search(r"够|坐得下|坐不下", question):
            number = group[1]
            if number.isascii():
                size = int(number)
            elif "十" in number:
                tens, _, units = number.partition("十")
                size = 10 * DIGITS.get(tens, 1) + DIGITS.get(units, 0)
            else:
                size = DIGITS.get(number)
            if size is not None:
                enough = next(iter(relevant.values()))["available"] >= size
                parts.append(f"{'够' if enough else '不够'}{size}个人坐。")

        if "timeout" in errors:
            parts.append("查询超时，暂时无法确认，请稍后重试。")
        if "invalid_floor" in errors:
            parts.append("查不到该楼层，图书馆空位查询支持一至五楼。")
        return "".join(parts) if parts else "暂时无法确认，请说明要查的楼层或座位条件。"

    def _seat_answer(self, libraries):
        req = self.request
        prefix = ""
        if req.floors and req.floors[0] in libraries and not libraries[req.floors[0]]["available"]:
            prefix = f"{FLOOR_NAMES[req.floors[0]]}已满座。"
        if req.committed:
            data = json.loads(req.committed)
            current = self.world.snapshot()
            if not any(a["assignment_id"] == data["assignment"]["assignment_id"] for a in current["assignments"]):
                return "该组座位已释放或模拟已重置，请重新查询。"
            option = data["selected"]
            prefix += f"已从 {data['old']} 换到" if data.get("old") else "已分配"
        elif self.last_failure and not req.offers:
            return prefix + self.last_failure + "尚未分配。"
        elif req.offers:
            option = req.offers[1]
            prefix += "可选" if req.book else "当前可选"
        else:
            for result in self.query_cache.values():
                if result.get("error"):
                    return result.get("message", "无法确认座位状态。")
            spec = req.selection
            conditions = [FEATURES[key] for key in sorted(spec.required)]
            conditions += ["至少一席" + FEATURES[key] for key in sorted(spec.at_least_one)]
            if spec.either:
                conditions.append("或".join(sorted(FEATURES[key] for key in spec.either)))
            if spec.adjacent:
                conditions.append("连座")
            if spec.seat_id:
                conditions.append(spec.seat_id)
            detail = "、".join(conditions) or "指定范围"
            if self._search_floors(libraries) and not any("options" in p for p in self.query_cache.values()):
                return prefix + "座位查询未完成，尚未分配。"
            location = "、".join(FLOOR_NAMES[f] for f in req.floors if f in FLOOR_NAMES) or "全馆"
            message = prefix + f"{location}目前没有符合条件的空座（{spec.count}人，{detail}）。"
            alt = next((p["alternative_floor"] for p in self.query_cache.values() if p.get("alternative_floor")), None)
            if alt:
                message += f"{FLOOR_NAMES[alt]}有符合条件的空座，要选{FLOOR_NAMES[alt]}吗？"
            return message
        seats = "、".join(f"{s['id']}（{'、'.join(s['features'])}）" for s in option["seats"])
        group = ""
        if req.committed and len(option["seats"]) > 1 and data["assignment"].get("owners"):
            common = set.intersection(*(set(s["features"]) for s in option["seats"]))
            seats = "、".join(f"{owner} {s['id']}" for owner, s in zip(data["assignment"]["owners"], option["seats"]))
            if common:
                seats += "（均为" + "、".join(sorted(common)) + "）"
        if len(option["seats"]) > 1:
            group = "连座" if option["adjacent"] else "非连座"
        text = f"{prefix}{FLOOR_NAMES[option['floor']]}{option['name']}{group}，{seats}。"
        if not req.committed and req.book:
            text += "分配未完成，请重新选座。"
        elif not req.committed:
            text = "仅查询 · " + text
        return text
