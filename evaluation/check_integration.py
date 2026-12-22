"""Offline regression suite. Uses isolated simulated users and temporary SQLite files."""
from contextlib import redirect_stdout, closing
from functools import partial
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import sys
import unittest
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evaluation import check_seating, run_holdout, check_visit_agent
from library_info import BOOKS
from web_server import DEFAULT_MODEL, StudentLibrary, STUDENTS, agent_events
from learning.memory import Learning
from learning.courses import BANKS, COURSES, REINFORCEMENT
from learning.agent import answer_from_evidence, study_events, is_study
from rag.retrieval import CourseIndex
from learning import ollama_client
from simulator_server import Playback
from seat_simulator import SimulatorError

A, B = list(STUDENTS)[:2]


class Integration(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.learning = Learning(self.root)
        self.world = StudentLibrary()
        self.world.seek(600)

    def ask(self, question, student=A, card=None, token=None):
        events = list(agent_events(question, "random", DEFAULT_MODEL, self.world, student, token,
                                   learning=self.learning, online=False, card=card))
        self.assertEqual(events[-1]["type"], "done")
        self.assertFalse(events[-1]["limited"])
        self.assertFalse([e for e in events if e["type"] == "step_error"])
        self.calls = [e["name"] for e in events if e["type"] == "call"]
        return events[-1]

    def test_original_seating(self):
        check_seating.check_world()
        check_seating.check_intent()
        with patch.object(check_seating, "agent_events", partial(agent_events, online=False)):
            with redirect_stdout(StringIO()) as output:
                check_seating.check_agent()
            print("Original offline seat scenarios:", len(output.getvalue().splitlines()))

    def test_original_visits_and_title_routing(self):
        for book in BOOKS:
            self.assertFalse(is_study(book["title"]+" "+book["author"]),book["title"])
        with patch.object(check_visit_agent, "agent_events",
                          partial(agent_events, online=False, learning=self.learning)):
            with redirect_stdout(StringIO()):
                check_visit_agent.check()

    def test_original_holdout_through_router(self):
        cases = json.loads((ROOT/"evaluation/holdout.json").read_text(encoding="utf-8"))["cases"]
        with patch.object(run_holdout, "agent_events", partial(agent_events, online=False, learning=self.learning)):
            for case in cases:
                with self.subTest(text=case["question"]):
                    result = run_holdout.run(case)
                    self.assertTrue(result["passed"], result["checks"])
        print("Original regression cases:", len(cases))

    def test_library_and_study(self):
        token = self.world.gate(A,A,"enter","face")["tickets"][A]
        self.assertIn("已分配", self.ask("帮我找一个三楼靠窗有电源的座位，我今天要复习 NLP",token=token)["answer"])
        seat = self.world.personal(A,token)["seat"]["id"]
        self.assertIn("2F-A-09", self.ask("《自然语言处理综论》",token=token)["answer"])
        self.assertIn("自注意力", self.ask("Transformer 中的 Attention 是怎么工作的？",token=token)["answer"])
        self.assertTrue(self.ask("我准备走了，总结一下今天的学习情况",token=token)["exit"])
        self.assertEqual(self.world.personal(A,token)["seat"]["id"],seat)
        self.assertIn("已从", self.ask("换到五楼",token=token)["answer"])
        self.assertIn("已释放", self.ask("退座",token=token)["answer"])

    def test_location_query_preserves_offered_plan(self):
        preview = self.ask("帮我安排两小时的《数据结构》自习，我想坐在离辅导书最近的地方")["plan"]
        self.assertEqual(preview["minutes"],120)
        guide = next(b for b in preview["books"] if b["role"]=="辅导书")
        target = next(b for b in preview["offer"]["nearby"] if b["book"]==guide["title"])
        self.assertEqual(target["shelf"],guide["shelf"])
        for question in ("数据结构的辅导书位置在哪", "查辅导书位置", "这门课的教材在哪个书架"):
            result = self.ask(question)
            self.assertIn(guide, result["books"])
            self.assertEqual(self.calls,["get_course_materials"])
        self.assertEqual(self.ask("确认安排")["gate_plan"],preview["id"])
        self.assertFalse(self.world.snapshot()["assignments"])

    def test_sessions_memory_isolation_and_retry(self):
        preview = self.ask("帮我安排两个小时的数据结构自习，必须靠窗有电源")["plan"]
        self.assertEqual(sum(t["minutes"] for t in preview["stages"]),120)
        self.assertTrue({"靠窗","有电源"} <= set(preview["offer"]["seat"]["features"]))
        self.assertEqual(self.calls,["get_student_profile","get_learning_progress","search_catalog",
                                     "recommend_study_seat","create_study_plan"])
        self.assertFalse(self.world.snapshot()["assignments"])
        self.assertEqual(self.ask("确认安排")["gate_plan"],preview["id"])
        token = self.world.gate(A,A,"enter","face")["tickets"][A]
        self.ask("确认安排", token=token)
        self.assertEqual(self.world.personal(A,token)["seat"]["id"],preview["offer"]["seat"]["id"])
        self.assertIn("广度优先",self.ask("为什么 BFS 能找到最短路径？")["answer"])
        quiz = self.ask("考考我")["quiz"]
        self.assertNotIn("solution",quiz)
        card = dict(action="answer",id=quiz["id"],value=0)
        self.assertFalse(self.ask("提交",card=card)["grade"]["correct"])
        self.ask("提交",card=card)
        with self.assertRaises(ValueError):
            self.ask("提交",card={**card,"value":1})
        with self.assertRaises(ValueError):
            self.ask("提交",B,card)
        self.learning = Learning(self.root)
        profile = self.learning.profile(A)
        self.assertEqual(profile.dashboard()["active"]["total"],1)
        self.assertIn("上次选了",self.ask("请解释图的遍历")["answer"])
        self.assertNotIn("上次选了",self.ask("请解释图的遍历",B)["answer"])
        self.assertEqual(profile.course("net")["total"],0)
        self.assertEqual(self.learning.profile(B).course("ds")["total"],0)
        for value in (True,None):
            self.ask("修正",card=dict(action="correct",id=quiz["id"],value=value))
            self.assertEqual(bool(profile.course("ds")["weak"]),value is None)
            self.assertEqual(bool(profile.recall("ds","图的遍历")),value is None)
        self.assertEqual(self.ask("结束自习")["summary"]["next"],"图的遍历")
        self.assertTrue(self.world.personal(A,token)["seat"])
        self.world.reset()
        plan = self.ask("继续上次学习")["plan"]
        self.assertIn("重练", plan["stages"][1]["label"])
        self.ask("仅在线自习")
        self.assertFalse(self.world.snapshot()["assignments"])
        self.assertEqual(self.ask("复习薄弱知识点")["quiz"]["topic"],"图的遍历")
        with self.assertRaises(ValueError):
            self.ask("提交",card=card)

    def test_resume_prioritizes_weak_topic_over_last_section(self):
        plan = self.ask("安排数据结构自习")["plan"]
        self.ask("仅在线自习", card=dict(action="remote", id=plan["id"]))
        wrong = self.ask("练习", card=dict(action="quiz", course="ds", topic=BANKS["ds"][0][0]))["quiz"]
        self.ask("提交", card=dict(action="answer", id=wrong["id"], value=(BANKS["ds"][0][3]+1)%4))
        other = BANKS["ds"][1][0]
        self.ask("练习", card=dict(action="quiz", course="ds", topic=other))
        summary = self.ask("结束自习")["summary"]
        self.assertEqual(summary["course_id"], "ds")
        self.assertEqual(summary["topic"], other)
        self.assertEqual(summary["next"], wrong["topic"])

        self.learning = Learning(self.root)
        resumed = self.ask("继续上次学习")["plan"]
        self.assertEqual((resumed["course"], resumed["topic"]), ("ds", wrong["topic"]))
        self.assertNotEqual(resumed["id"], plan["id"])
        self.assertIn("search_catalog", self.calls)
        self.assertIn("recommend_study_seat", self.calls)
        self.assertFalse(self.world.snapshot()["assignments"])

    def test_seat_race_and_wrong_offer(self):
        tok = self.world.gate(A,A,"enter","face")["tickets"][A]
        other = self.world.gate(B,B,"enter","face")["tickets"][B]
        plan = self.ask("我想复习计算机网络，坐在离辅导书最近的地方")["plan"]
        self.assertTrue(plan["offer"]["seat"]["id"].startswith("2F-B"))
        self.world.commit_students(B,other,[plan["offer"]["seat"]["id"]],self.world.generation)
        self.assertIn("retry",self.ask("确认安排",token=tok))
        self.assertFalse(self.learning.profile(A).active())
        self.assertFalse(self.world.personal(A,tok)["seat"])
        self.ask("安排两小时自习")
        with self.assertRaises(ValueError):
            self.ask("确认",token=tok,card=dict(action="start",id=plan["id"]))
        self.assertFalse(self.world.personal(A,tok)["seat"])

    def test_scoped_materials_and_quizzes(self):
        for cid, bank in BANKS.items():
            for topic,*_ in bank:
                doc = self.learning.indices[cid].search(topic)[0]
                self.assertIn(topic,doc["section"])
                self.assertEqual(doc["source"],COURSES[cid]["source"])
                quiz = self.ask("练习",card={"action":"quiz","course":cid,"topic":topic})["quiz"]
                self.assertEqual(quiz["topic"],topic)
        with self.assertRaises(ValueError):
            self.ask("NLP 的自注意力是什么",B)
        self.assertIn("没有足够依据",self.ask("什么是牛顿第二定律")["answer"])
        self.assertIn("没有足够依据",self.ask("谁提出了 Transformer")["answer"])
        self.assertIn("没有该主题的配套题",self.ask("出一道关于 BERT 的题")["answer"])
        self.assertIn("召回率",self.ask("如何计算 F1")["answer"])
        with self.assertRaises(ValueError):
            self.learning.profile("../bad")

    def test_reinforcement_and_recall(self):
        profile = self.learning.profile(A)
        for cid, bank in BANKS.items():
            self.assertEqual(set(REINFORCEMENT[cid]), {row[0] for row in bank})
            for topic, original, options, solution in bank:
                with self.subTest(course=cid, topic=topic):
                    card = dict(action="quiz", course=cid, topic=topic)
                    primary = self.ask("练习",card=card)["quiz"]
                    self.assertEqual(primary["prompt"],original)
                    self.ask("作答",card=dict(action="answer",id=primary["id"],value=(solution+1)%len(options)))
                    alternate = self.ask("练习",card=card)["quiz"]
                    self.assertNotIn("solution",alternate)
                    self.assertNotEqual(alternate["prompt"],original)
                    prompt, choices, key = REINFORCEMENT[cid][topic]
                    self.assertIn(key,range(len(choices)))
                    wrong = (key+1)%len(choices)
                    self.ask("作答",card=dict(action="answer",id=alternate["id"],value=wrong))
                    self.assertEqual(profile.recall(cid,topic),
                                     dict(topic=topic,prompt=prompt,choice=choices[wrong],solution=choices[key]))
                    repeat = self.ask("练习",card=card)["quiz"]
                    self.assertEqual(repeat["prompt"],original)
                    self.ask("作答",card=dict(action="answer",id=repeat["id"],value=solution))
                    self.assertEqual(profile.recall(cid,topic),{})

    def test_legacy_course_migration(self):
        with closing(sqlite3.connect(self.root/(A+".sqlite3"))) as db:
            db.executescript("""
              CREATE TABLE course_quiz(id TEXT PRIMARY KEY, topic TEXT, options TEXT, solution INTEGER,
                evidence TEXT, choice INTEGER, created_at TEXT, corrected INTEGER);
              INSERT INTO course_quiz VALUES('old','自注意力','[]',1,'{}',0,'2026-10-01T09:01:00+00:00',NULL);
            """)
        profile = self.learning.profile(A)
        self.assertEqual(profile.course("nlp")["weak"],["自注意力"])
        self.assertEqual(profile.recall("nlp","自注意力"), {})
        quiz = self.ask("练习", card=dict(action="quiz",course="nlp",topic="自注意力"))["quiz"]
        self.assertEqual(quiz["prompt"], REINFORCEMENT["nlp"]["自注意力"][0])
        self.assertEqual(profile.course("ds")["weak"],[])
        self.assertEqual(profile.dashboard()["suggested"],"nlp")

    def test_verified_exit_finishes_only_owner(self):
        pb = Playback(11,library=StudentLibrary)
        self.addCleanup(pb.close)
        pb.learning = self.learning
        self.world = pb.world
        self.world.seek(600)
        ticket = self.world.gate(A,A,"enter","face")["tickets"][A]
        self.ask("安排一小时自习")
        self.ask("确认安排",token=ticket)
        self.ask("安排计算机网络自习",B)
        self.ask("仅在线自习",B)
        body = dict(student=A,scanned=B,direction="exit",method="card",token=ticket)
        with self.assertRaises(SimulatorError):
            pb.act("gate",body)
        self.assertTrue(self.learning.profile(A).active())
        self.assertTrue(self.world.personal(A,ticket)["seat"])
        result = pb.act("gate",{**body,"scanned":A})
        self.assertTrue(result["released"])
        self.assertIn("summary",result)
        self.assertFalse(self.learning.profile(A).active())
        self.assertTrue(self.learning.profile(B).active())

    def test_extra_documents(self):
        (self.root/"资料.md").write_text("## 第九章\n隐马尔可夫模型使用隐藏状态和可观测序列。",encoding="utf-8")
        doc = CourseIndex(self.root).search("什么是隐马尔可夫模型")[0]
        self.assertEqual((doc["source"],doc["section"]),("资料.md","第九章"))

    def test_model_response_validation(self):
        docs = self.learning.indices["nlp"].search("分词")
        valid = {"answer":"这是有依据的回答","source":1,"quote":docs[0]["text"][:16]}
        with patch.object(ollama_client,"request_model",side_effect=[{"tool":"search_course_materials"},valid]):
            events = list(study_events(self.learning,A,"什么是分词",True,None,self.world,None))
            self.assertIn(valid["answer"],events[-1]["answer"])
            self.assertEqual(events[-1]["sources"],docs[:1])
        with patch.object(ollama_client,"request_model",return_value={**valid,"quote":"这个引文并不存在于文中"}):
            answer,_ = answer_from_evidence("分词",docs,True)
            self.assertNotIn(valid["answer"],answer)
            self.assertIn("摘录",answer)


if __name__ == "__main__":
    unittest.main(verbosity=2)
