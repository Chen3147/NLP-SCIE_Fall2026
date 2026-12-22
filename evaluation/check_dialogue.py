"""Deterministic cross-message, tool failure and online policy regressions."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dialogue import Dialogues, CLARIFY
from library_offline import RuleModel
from smolagents.models import ChatMessage, ChatMessageToolCall, ChatMessageToolCallFunction, MessageRole
from web_server import agent_events, StudentLibrary, STUDENTS, DEFAULT_MODEL


class Proposals(RuleModel):
    """Scripted LLM adapter to test validation independently of Ollama."""
    def __init__(self, *calls):
        super().__init__(model_id="test")
        self.client = self
        self.proposals = iter(calls)
        self.prompts = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def generate(self, messages, **kwargs):
        self.prompts.append(messages)
        result = next(self.proposals)
        if isinstance(result, Exception):
            raise result
        name, args = result
        call = ChatMessageToolCall(ChatMessageToolCallFunction(args, name), str(len(self.prompts)), "function")
        return ChatMessage(MessageRole.ASSISTANT, tool_calls=[call])


FINISH = ("final_answer", {"answer":"凭空编造的数字 9999"})
STATUS = ("get_library_status", {"floor":3})
FIND = ("find_seat_options", {"floor":2, "count":1, "preview_only":False})
FIND_ALL = ("find_seat_options", {"floor":0, "count":1, "preview_only":True})
ASSIGN = ("assign_seats", {"option":1})
A, B = list(STUDENTS)[:2]


class DialogueTests(unittest.TestCase):
    def setUp(self):
        self.world = StudentLibrary()
        self.world.seek(600)
        self.dialogues = Dialogues()

    def ask(self, text, key="tab", student=A, token=None, model=None, decision=None,
            followup=None, offer=None, chat=None, clarify=None, fallback=False):
        """Model calls are stubbed; only the program's validation and tools run."""
        decision = decision if decision is not None else {
            "domain": "馆务", "followup": False, "offer_reply": "无提议"}
        with patch("web_server.create_model", return_value=model), \
             patch("intent.classify", return_value=None if fallback else decision), \
             patch("intent.resolve_followup", return_value=followup), \
             patch("intent.offer_response", return_value=offer), \
             patch("intent.chat", return_value=chat), \
             patch("intent.clarify", return_value=clarify):
            self.events = list(agent_events(text, "random", DEFAULT_MODEL, self.world, student, token,
                               dialogues=self.dialogues, conversation=key, online=model is not None))
        self.calls = [(e["name"], e["arguments"]) for e in self.events if e["type"]=="call"]
        return self.events[-1].get("answer", self.events[-1].get("message"))

    def test_screenshot_and_live_requery(self):
        self.assertIn("你好", self.ask("你好"))
        self.assertIn("三楼", self.ask("三楼有座位吗"))
        with patch.object(self.world, "snapshot", wraps=self.world.snapshot) as read:
            reply = self.ask("那二楼呢？")
            read.assert_called_once()
        self.assertEqual(self.calls[0], ("get_library_status", {"floor":2}))
        self.assertIn(f"二楼还有{self.world.snapshot()['floors'][1]['available']}个空位", reply)
        self.assertIn("四楼", self.ask("那 4F 呢"))
        self.assertIn("仅查询", self.ask("靠窗的呢"))
        self.assertFalse(self.world.snapshot()["assignments"])

    def test_change_of_subject_and_omissions(self):
        self.ask("三楼有座位吗")
        self.ask("四楼饮水机在哪")
        self.assertIn("二楼", self.ask("那二楼呢"))
        self.assertEqual(self.calls[0][0], "locate_facility")
        self.assertIn("严蔚敏", self.ask("《数据结构》在哪"))
        self.assertIn("2F-A-08", self.ask("第二本"))
        self.assertIn("还书机", self.ask("在哪还"))
        self.assertIn("范围", self.ask("明天食堂吃什么"))
        self.assertEqual(self.ask("那二楼呢"), CLARIFY)
        self.assertFalse(self.calls)

    def test_scope_timeout_and_reset(self):
        for change in [dict(key="other"), dict(student=B), dict(token="new")]:
            self.ask("三楼有座位吗")
            self.assertEqual(self.ask("那二楼呢", **change), CLARIFY)
        self.ask("三楼有座位吗")
        self.world.seek(605)
        self.assertEqual(self.ask("那二楼呢"), CLARIFY)
        self.dialogues = Dialogues(ttl=0)
        self.ask("三楼有座位吗")
        self.assertEqual(self.ask("那二楼呢"), CLARIFY)

    def test_constraints_under_followup(self):
        self.ask("三楼有三连座吗")
        self.assertIn("仅查询", self.ask("那二楼呢"))
        self.assertEqual(self.calls[0][1]["count"], 3)
        self.assertTrue(self.calls[0][1]["preview_only"])
        self.assertIn("一至五楼", self.ask("那六楼呢"))
        self.assertFalse(self.calls)

    def test_followup_has_model_context_and_no_write_access(self):
        ticket = self.world.gate(A,A,"enter","face")["tickets"][A]
        self.ask("三楼有靠窗的空座吗",token=ticket)
        model = Proposals(FIND, ASSIGN)
        self.assertIn("仅查询", self.ask(
            "那二楼呢", token=ticket, model=model,
            decision={"domain":"馆务","followup":True,"offer_reply":"无提议"},
            followup="二楼有靠窗的空座吗？"))
        self.assertEqual([m["content"] for m in model.prompts[0] if m["role"]=="user"],
                         ["三楼有靠窗的空座吗", "那二楼呢"])
        context = next(e for e in self.events if e["type"]=="context")
        self.assertEqual((context["resolved"], context["source"]), ("二楼有靠窗的空座吗？", "model"))
        self.assertNotIn("assign_seats", next(e for e in self.events if e["type"]=="step" and e["step"]==2)["choices"])
        self.assertFalse(self.world.snapshot()["assignments"])

    def test_chat_decision_comes_from_model_not_keywords(self):
        chat = {"service":"无","reply":"我查不到实时天气和预报。"}
        answer = self.ask("今天天气怎么样", model=Proposals(),
                          decision={"domain":"其他","followup":False,"offer_reply":"无提议"},
                          chat=chat)
        self.assertEqual(answer, chat["reply"])
        self.assertFalse(self.calls)
        self.assertEqual(self.events[-1]["social"], "model")
        self.assertEqual(self.events[0]["intent"], "其他")

    def test_tired_chat_does_not_call_library_tools(self):
        chat = {"service":"无","reply":"辛苦了，先歇一会儿吧。"}
        answer = self.ask("刚跑完步，好累", model=Proposals(),
                          decision={"domain":"闲聊","followup":False,"offer_reply":"无提议"},
                          chat=chat)
        self.assertEqual(answer, chat["reply"])
        self.assertFalse(self.calls)
        self.assertEqual(self.events[-1]["social"], "model")

    def test_chat_offer_and_acceptance_stay_read_only(self):
        self.ask("好舒服的天气，想坐窗边看书", model=Proposals(),
                 decision={"domain":"闲聊","followup":False,"offer_reply":"无提议"},
                 chat={"service":"靠窗空位","reply":"这样的天气，坐在窗边看书会很舒服。"})
        self.assertTrue(self.events[-1]["offer"])
        model = Proposals(FIND_ALL, FINISH)
        answer = self.ask("好", model=model, offer="接受",
                          decision={"domain":"不清楚","followup":False,"offer_reply":"无提议"})
        self.assertIn("仅查询", answer)
        context = next(e for e in self.events if e["type"]=="context")
        self.assertEqual((context["resolved"], context["source"], context["offer"]),
                         ("图书馆还有靠窗的空位吗？", "offer", True))
        self.assertEqual(self.calls[0], ("find_seat_options", {"floor":0, "count":1, "preview_only":True}))
        self.assertNotIn("assign_seats", [name for name, _ in self.calls])
        self.assertFalse(self.world.snapshot()["assignments"])

    def test_clarify_route_uses_model_question(self):
        answer = self.ask("那二楼呢", model=Proposals(),
                          decision={"domain":"不清楚","followup":False,"offer_reply":"无提议"},
                          clarify="你想查二楼的什么信息？")
        self.assertEqual(answer, "你想查二楼的什么信息？")
        self.assertFalse(self.calls)
        self.assertEqual(self.events[-1]["clarify"], "model")
        self.assertEqual(self.events[0]["intent"], "不清楚")

    def test_model_outage_falls_back_to_local_rules(self):
        model = Proposals(STATUS, FINISH)
        answer = self.ask("三楼有座位吗", model=model, fallback=True)
        self.assertIn("三楼", answer)
        self.assertEqual(self.events[0]["intent"], "馆务")
        self.assertEqual(self.events[0]["intent_source"], "fallback")
        self.assertEqual(self.calls[0], ("get_library_status", {"floor":3}))

    def test_followup_without_library_context_is_clarified(self):
        answer = self.ask("那二楼呢", model=Proposals(),
                          decision={"domain":"馆务","followup":True,"offer_reply":"无提议"},
                          clarify="你想查二楼的什么信息？")
        self.assertEqual(answer, "你想查二楼的什么信息？")
        self.assertFalse(self.calls)
        self.assertEqual(self.events[-1]["clarify"], "model")

    def test_a_false_followup_flag_does_not_break_a_complete_query(self):
        model = Proposals(("get_library_status", {"floor":2}), FINISH)
        answer = self.ask("2楼查查座为", model=model,
                          decision={"domain":"馆务","followup":True,"offer_reply":"无提议"})
        self.assertIn("二楼", answer)
        self.assertEqual(self.calls[0], ("get_library_status", {"floor":2}))
        self.assertNotIn("clarify", self.events[-1])

    def test_tool_errors_do_not_retry_or_leak(self):
        for exc, expected in [(TimeoutError(), "超时"), (RuntimeError("secret"), "接口暂时不可用")]:
            with patch.object(self.world, "snapshot", side_effect=exc) as read:
                answer = self.ask("三楼有空位吗")
                read.assert_called_once()
            self.assertIn(expected, answer)
            self.assertNotIn("secret", str(self.events))
            self.assertNotIn("个空位", answer)

    def test_unknown_write_result_not_replayed(self):
        ticket = self.world.gate(A,A,"enter","face")["tickets"][A]
        original = self.world.commit_students
        def lost_reply(*args, **kwargs):
            original(*args, **kwargs)
            raise TimeoutError()
        with patch.object(self.world,"commit_students", side_effect=lost_reply) as write:
            answer = self.ask("二楼靠窗",token=ticket)
            write.assert_called_once()
        self.assertIn("我的座位", answer)
        self.assertEqual(len(self.world.snapshot()["assignments"]), 1)

    def test_model_outage_before_and_after_result(self):
        with self.assertLogs(level="ERROR"):
            self.assertIn("Ollama", self.ask("三楼有空位吗",model=Proposals(OSError())))
            self.assertEqual(self.events[-1]["type"],"error")
            self.assertIn("三楼", self.ask("三楼有空位吗",model=Proposals(STATUS, OSError())))
            self.assertTrue(self.events[-1]["recovered"])

    def test_feedback_does_not_execute_a_write(self):
        ticket = self.world.gate(A,A,"enter","face")["tickets"][A]
        self.ask("二楼靠窗",token=ticket,model=Proposals(FIND, FINISH, FINISH))
        self.assertEqual(sum(e["type"]=="review" for e in self.events), 1)
        self.assertFalse(self.world.snapshot()["assignments"])
        self.assertIn("已分配", self.ask("二楼靠窗",token=ticket,model=Proposals(FIND, FINISH, ASSIGN, FINISH)))
        self.assertEqual(len(self.world.snapshot()["assignments"]), 1)


if __name__ == "__main__":
    unittest.main()
