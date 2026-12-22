"""Model-first intent contracts, with the language model response scripted."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import intent
from dialogue import Dialogues, Topic
from learning.memory import Learning
from web_server import agent_events, StudentLibrary, STUDENTS, DEFAULT_MODEL


class IntentContracts(unittest.TestCase):
    def classify(self, response, context=None):
        context = context or {"当前学生的话": "三楼有座位吗", "有没有上文": False}
        with patch("intent.ollama_client.request_model", return_value=response):
            return intent.classify("三楼有座位吗", context, DEFAULT_MODEL)

    def test_classifier_shape_and_state_are_checked(self):
        self.assertEqual(self.classify({"domain": "馆务", "followup": False, "offer_reply": "无提议"})["domain"], "馆务")
        self.assertIsNone(self.classify({"domain": "猜一猜", "followup": False, "offer_reply": "无提议"}))
        self.assertIsNone(self.classify({"domain": "馆务", "followup": "否", "offer_reply": "无提议"}))
        # The routing layer checks whether there is context to resolve; the
        # classifier itself keeps the model's own followup flag.
        self.assertEqual(
            self.classify({"domain": "馆务", "followup": True, "offer_reply": "无提议"},
                          {"当前学生的话": "那二楼呢", "有没有上文": False}),
            {"domain": "馆务", "followup": True, "offer_reply": "无提议"})
        # An offer response cannot exist without an offered query.
        self.assertEqual(
            self.classify({"domain": "馆务", "followup": True, "offer_reply": "接受"},
                          {"当前学生的话": "好", "有没有上文": True})["offer_reply"],
            "无提议")

    def test_classifier_is_unavailable_on_a_model_error(self):
        with patch("intent.ollama_client.request_model", side_effect=TimeoutError("down")):
            self.assertIsNone(intent.classify(
                "三楼有座位吗", {"当前学生的话": "三楼有座位吗", "有没有上文": False}, DEFAULT_MODEL))

    def test_followup_rewrite_must_pass_fact_checks(self):
        seats = Topic("seats", "三楼有三连座吗？")
        expected = seats.resolve("那二楼呢")
        self.assertEqual(intent.validate_followup("那二楼呢", "二楼有三连座吗？", expected, seats),
                         ("二楼有三连座吗？", "model"))
        self.assertEqual(intent.validate_followup("那二楼呢", "二楼有座位吗？", expected, seats),
                         (expected, "fallback"))
        self.assertEqual(intent.validate_followup("那二楼呢", "三楼有三连座吗？", expected, seats),
                         (expected, "fallback"))
        self.assertEqual(intent.validate_followup("那二楼呢", "帮我选个座位", expected, seats),
                         (expected, "fallback"))
        self.assertEqual(intent.validate_followup("那二楼呢", "那二楼呢", expected, seats),
                         (expected, "fallback"))

    def test_followup_rewrite_checks_book_identity(self):
        books = Topic("book", "《数据结构》在哪", books=(("数据结构", "邓俊辉"), ("数据结构", "严蔚敏、吴伟民")))
        expected = books.resolve("第二本")
        model_query = "《数据结构》邓俊辉在哪？"
        self.assertEqual(intent.validate_followup("第二本", model_query, expected, books),
                         (expected, "fallback"))
        self.assertEqual(intent.validate_followup("第二本", expected, expected, books),
                         (expected, "model"))

    def test_followup_without_a_known_context_keeps_a_verified_rewrite(self):
        self.assertEqual(intent.validate_followup("那二楼呢", "二楼有座位吗？", "", None),
                         ("二楼有座位吗？", "model"))
        self.assertEqual(intent.validate_followup("那二楼呢", "", "", None), ("", None))
        self.assertEqual(intent.validate_followup("那二楼呢", "二楼有座位吗？", "二楼有靠窗空位吗？", Topic("seats", "三楼有靠窗空位吗？")),
                         ("二楼有靠窗空位吗？", "fallback"))

    def chat(self, first, second=None, question="我有点困", context=None, domain="闲聊", offer_reply="无提议"):
        calls = []

        def fake(instructions, payload, schema, *, max_tokens, timeout=25, model=None):
            calls.append(payload)
            value = first if len(calls) == 1 else second
            if isinstance(value, Exception):
                raise value
            return value

        with patch("intent.ollama_client.request_model", side_effect=fake):
            result = intent.chat(question, context or {"当前学生的话": question}, DEFAULT_MODEL,
                                 domain=domain, offer_reply=offer_reply)
        return result, calls

    def test_chat_reply_retries_after_a_question_or_invented_scene(self):
        result, calls = self.chat(
            {"service": "无", "reply": "要不要我帮你查查？"},
            {"service": "无", "reply": "先休息一会儿吧。"})
        self.assertEqual(result, {"service": "无", "reply": "先休息一会儿吧。"})
        self.assertIn("校验反馈", calls[1])
        result, calls = self.chat(
            {"service": "无", "reply": "图书馆的灯光很柔和，适合休息。"},
            {"service": "无", "reply": "困了就休息一会儿吧。"})
        self.assertEqual(result["reply"], "困了就休息一会儿吧。")
        self.assertIn("灯光", calls[1]["校验反馈"])

    def test_chat_decline_is_not_mistaken_for_a_query_claim(self):
        result, calls = self.chat({"service": "无", "reply": "好，那就先不查了。"},
                                  question="不用了", offer_reply="拒绝")
        self.assertEqual(result["reply"], "好，那就先不查了。")
        self.assertEqual(len(calls), 1)

    def test_chat_refusal_is_required_for_unsupported_requests(self):
        result, calls = self.chat(
            {"service": "无", "reply": "今天天气不错。"},
            {"service": "无", "reply": "我查不到实时天气。"},
            question="今天天气怎么样", domain="其他")
        self.assertEqual(result["reply"], "我查不到实时天气。")
        self.assertIn("查不到", calls[1]["校验反馈"])

    def test_offer_reply_is_a_separate_narrow_question(self):
        with patch("intent.ollama_client.request_model", return_value={"offer_reply": "接受"}):
            self.assertEqual(intent.offer_response("好", "要我帮你查查三楼的空位吗？", "好天气。", DEFAULT_MODEL), "接受")
        with patch("intent.ollama_client.request_model", return_value={"offer_reply": "也许"}):
            self.assertIsNone(intent.offer_response("好", "要我帮你查查三楼的空位吗？", "", DEFAULT_MODEL))

    def test_clarify_requires_a_real_question(self):
        with patch("intent.ollama_client.request_model", return_value={"reply": "二楼有座位。"}):
            self.assertIsNone(intent.clarify("那二楼呢", {"当前学生的话": "那二楼呢"}, DEFAULT_MODEL))
        with patch("intent.ollama_client.request_model", return_value={"reply": "你想查二楼的什么信息？"}):
            self.assertEqual(intent.clarify("那二楼呢", {"当前学生的话": "那二楼呢"}, DEFAULT_MODEL),
                             "你想查二楼的什么信息？")

    def test_study_domain_reaches_the_study_service(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        world = StudentLibrary()
        world.seek(600)
        student = list(STUDENTS)[0]
        answered = []

        def fake_study(*args, **kwargs):
            answered.append(args[2])
            yield {"type": "done", "answer": "学习服务回答", "limited": False}

        with patch("intent.classify", return_value={"domain": "学习", "followup": False, "offer_reply": "无提议"}), \
             patch("web_server.study_events", fake_study), \
             patch("web_server.create_model"):
            events = list(agent_events(
                "什么是BFS", "random", DEFAULT_MODEL, world, student, None,
                learning=Learning(tmp.name), online=True, dialogues=Dialogues(), conversation="study"))
        self.assertEqual(answered, ["什么是BFS"])
        self.assertEqual(events[0]["domain"], "学习")
        self.assertEqual(events[-1]["answer"], "学习服务回答")


if __name__ == "__main__":
    unittest.main()
