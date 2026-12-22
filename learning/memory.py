"""Course-scoped evidence and study sessions. Library replay never rewinds study time."""
import json
import secrets
import sqlite3
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock, RLock

from student_library import STUDENTS
from .courses import BANKS, COURSES, PROFILES, REINFORCEMENT, indexes
from .review import next_review
from rag.retrieval import citation


def now():
    return datetime.now(timezone.utc).isoformat()


class Learning:
    def __init__(self, root, mode="tfidf"):
        self.root = Path(root)
        self.indices = indexes(mode)
        self._lock = Lock()
        self._profiles = {}

    def profile(self, student):
        if not isinstance(student, str) or student not in STUDENTS:
            raise ValueError("请先选择一名模拟学生。")
        with self._lock:
            if student not in self._profiles:
                self._profiles[student] = Profile(self.root / (student + ".sqlite3"), student)
            return self._profiles[student]


class Profile:
    def __init__(self, path, student):
        self.path, self.student = path, student
        self.major, self.enrolled, self.preferences = PROFILES[student]
        self.lock = RLock()
        self.offer = None
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS course_quiz(
                    id TEXT PRIMARY KEY, topic TEXT NOT NULL, options TEXT NOT NULL,
                    solution INTEGER NOT NULL, evidence TEXT NOT NULL,
                    choice INTEGER, created_at TEXT, corrected INTEGER);
                CREATE TABLE IF NOT EXISTS sessions(
                    id TEXT PRIMARY KEY, course TEXT NOT NULL, topic TEXT NOT NULL,
                    minutes INTEGER NOT NULL, started TEXT NOT NULL, ended TEXT, seat TEXT,
                    questions INTEGER DEFAULT 0, plan TEXT NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS one_active ON sessions((1)) WHERE ended IS NULL;
            """)
            # Earlier CampusStudy quizzes all belonged to NLP. Do not touch legacy vocabulary tables.
            cols = {r["name"] for r in db.execute("PRAGMA table_info(course_quiz)")}
            if "course" not in cols:
                db.execute("ALTER TABLE course_quiz ADD COLUMN course TEXT NOT NULL DEFAULT 'nlp'")
            if "session" not in cols:
                db.execute("ALTER TABLE course_quiz ADD COLUMN session TEXT")
            if "prompt" not in cols:
                db.execute("ALTER TABLE course_quiz ADD COLUMN prompt TEXT")
            db.execute("CREATE INDEX IF NOT EXISTS quiz_history ON course_quiz(course,topic,created_at)")

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def check(self, cid):
        if not isinstance(cid, str) or cid not in self.enrolled:
            raise ValueError("这门课不在你的选课列表中。请从「我的课程」选择本学期的课程。")
        return cid

    def active(self):
        with self.connect() as db:
            row = db.execute("SELECT * FROM sessions WHERE ended IS NULL").fetchone()
        if row:
            return {**row, "plan": json.loads(row["plan"])}

    @staticmethod
    def _last_attempt(db, cid, topic):
        return db.execute("""SELECT prompt,options,choice,solution,COALESCE(corrected,choice=solution) result
                             FROM course_quiz WHERE course=? AND topic=? AND choice IS NOT NULL
                             ORDER BY created_at DESC, rowid DESC LIMIT 1""",(cid,topic)).fetchone()

    def recall(self, cid, topic):
        """Only a still-unresolved graded attempt can become a teaching hint."""
        self.check(cid)
        with self.connect() as db:
            row = self._last_attempt(db, cid, topic)
        if not row or row["result"]:
            return {}
        options = json.loads(row["options"])
        if not all(0 <= row[k] < len(options) for k in ("choice", "solution")):
            return {}
        prompt = row["prompt"] or next(item[1] for item in BANKS[cid] if item[0]==topic)
        return dict(topic=topic,prompt=prompt,choice=options[row["choice"]],solution=options[row["solution"]])

    def course(self, cid):
        self.check(cid)
        current = datetime.now().astimezone()
        history = {item[0]:[] for item in BANKS[cid]}
        with self.connect() as db:
            rows = db.execute("""SELECT topic, created_at, COALESCE(corrected, choice=solution) result
                FROM course_quiz WHERE choice IS NOT NULL AND course=? ORDER BY created_at""",(cid,)).fetchall()
            last = db.execute("""SELECT topic,ended FROM sessions WHERE course=? AND ended IS NOT NULL
                              ORDER BY ended DESC LIMIT 1""",(cid,)).fetchone()
        for row in rows:
            if row["topic"] in history:
                history[row["topic"]].append(row)
        topics = []
        for topic, attempts in history.items():
            status, due = next_review(attempts,current) if attempts else ("new",None)
            topics.append(dict(topic=topic, status=status, attempts=len(attempts),
                               wrong=sum(1-r["result"] for r in attempts),
                               due_at=due.isoformat() if due else "", due=bool(due and due <= current)))
        weak = [t["topic"] for t in topics if t["status"] == "weak"]
        resume = last["topic"] if last else None
        selected = min(topics,key=lambda t: (not t["due"], t["status"]!="weak",
                       t["status"]!="new", t["topic"]!=resume, t["due_at"], t["attempts"]))
        return dict(id=cid, name=COURSES[cid]["name"], exam=COURSES[cid]["exam"], total=len(rows),
                    correct=sum(r["result"] for r in rows), weak=weak, topics=topics,
                    last=resume, recommended=selected["topic"],
                    due=sum(t["due"] for t in topics), practiced=sum(bool(t["attempts"]) for t in topics))

    def dashboard(self):
        with self.lock:
            active = self.active()
            courses = [self.course(cid) for cid in self.enrolled]
            with self.connect() as db:
                history = [dict(r) for r in db.execute("""SELECT s.course,s.topic,s.started,s.ended,s.seat,
                    COUNT(q.choice) total, COALESCE(SUM(COALESCE(q.corrected,q.choice=q.solution)),0) correct
                    FROM sessions s LEFT JOIN course_quiz q ON s.id=q.session
                    WHERE s.ended IS NOT NULL GROUP BY s.id ORDER BY s.ended DESC LIMIT 6""")]
                if active:
                    active["total"] = db.execute("SELECT COUNT(choice) FROM course_quiz WHERE session=?",
                                                 (active["id"],)).fetchone()[0]
            pick = min(courses, key=lambda c: (-c["due"],-len(c["weak"]),c["exam"]))
            if history and not pick["due"] and not pick["weak"]:
                pick = next((c for c in courses if c["id"]==history[0]["course"]),pick)
            return dict(name=STUDENTS[self.student], major=self.major, courses=courses, active=active,
                        history=history, suggested=active["course"] if active else pick["id"])

    def start(self, plan, seat):
        self.check(plan["course"])
        with self.lock, self.connect() as db:
            if self.active():
                raise ValueError("已有进行中的自习，请先结束本次自习。")
            db.execute("""INSERT INTO sessions(id,course,topic,minutes,started,seat,plan)
                          VALUES(?,?,?,?,?,?,?)""", (plan["id"],plan["course"],plan["topic"],
                          plan["minutes"], now(),seat,json.dumps(plan,ensure_ascii=False)))
            self.offer = None
        return self.active()

    def update(self, sid, topic=None, question=False):
        with self.connect() as db:
            db.execute("""UPDATE sessions SET questions=questions+?, topic=COALESCE(?,topic)
                          WHERE id=? AND ended IS NULL""",(int(question),topic,sid))

    def finish(self, sid=None):
        with self.lock, self.connect() as db:
            session = self.active()
            if not session or (sid and sid != session["id"]):
                raise ValueError("这次自习已经结束，当前没有对应的学习任务。")
            end = now()
            db.execute("UPDATE sessions SET ended=? WHERE id=?", (end,session["id"]))
            db.commit()
            results = db.execute("""SELECT topic, COALESCE(corrected,choice=solution) result FROM course_quiz
                                  WHERE session=? AND choice IS NOT NULL""",(session["id"],)).fetchall()
            elapsed = int((datetime.fromisoformat(end)-datetime.fromisoformat(session["started"])).total_seconds())
            state = self.course(session["course"])
            return dict(course=state["name"], course_id=session["course"], topic=session["topic"],
                        seconds=elapsed, total=len(results), correct=sum(r["result"] for r in results),
                        questions=session["questions"], weak=state["weak"], next=state["recommended"])

    def make_quiz(self, cid, topic, doc, sid=None):
        self.check(cid)
        if doc["source"] != COURSES[cid]["source"] or topic not in doc["section"]:
            raise ValueError("未找到这道题的配套讲义。")
        _, prompt, options, solution = next(item for item in BANKS[cid] if item[0]==topic)
        key = secrets.token_hex(16)
        with self.connect() as db:
            last = self._last_attempt(db, cid, topic)
            # Older records predate alternate questions and always used the primary prompt.
            if last and (last["prompt"] or prompt) == prompt:
                prompt, options, solution = REINFORCEMENT[cid][topic]
            db.execute("""INSERT INTO course_quiz(id,topic,options,solution,evidence,course,session,prompt)
                          VALUES(?,?,?,?,?,?,?,?)""",(key,topic,json.dumps(options),solution,json.dumps(doc),cid,sid,prompt))
        if sid:
            self.update(sid,topic)
        return dict(id=key, course=cid, topic=topic, prompt=prompt, options=options, source=citation(doc))

    def grade(self, key, choice, correction=False):
        if not isinstance(key,str):
            raise ValueError("题目标识无效。")
        with self.lock, self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM course_quiz WHERE id=?", (key,)).fetchone()
            if not row:
                raise ValueError("当前学生没有这道题。")
            self.check(row["course"])
            if row["session"] and row["session"] != (self.active() or {}).get("id"):
                raise ValueError("这次自习已结束，请重新出题。")
            options = json.loads(row["options"])
            if correction:
                if row["choice"] is None or (choice is not None and type(choice) is not bool):
                    raise ValueError("无法修正这次作答。")
                db.execute("UPDATE course_quiz SET corrected=? WHERE id=?",(choice,key))
            elif type(choice) is not int or not 0 <= choice < len(options):
                raise ValueError("请选择一个有效答案。")
            elif row["choice"] is None:
                db.execute("UPDATE course_quiz SET choice=?,created_at=? WHERE id=?", (choice,now(),key))
            elif row["choice"] != choice:
                raise ValueError("本题已作答，可修正记录。")
            saved = db.execute("SELECT * FROM course_quiz WHERE id=?", (key,)).fetchone()
        adjusted = saved["corrected"]
        doc = json.loads(row["evidence"])
        state = self.course(row["course"])
        item = next(i for i in state["topics"] if i["topic"]==row["topic"])
        return dict(id=key,course=row["course"],topic=row["topic"],corrected=adjusted is not None,
                    correct=bool(adjusted) if adjusted is not None else saved["choice"]==row["solution"],
                    solution=options[row["solution"]],source=citation(doc),explanation=doc["text"],
                    due_at=item["due_at"], next=state["recommended"])
