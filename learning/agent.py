"""Course-aware tool orchestration for the campus assistant."""
import re
from datetime import datetime

from library_info import BOOKS
from seat_simulator import SimulatorError
from . import ollama_client
from .courses import BANKS, COURSES, infer_course, materials, topic_for
from .evidence import answer_from_evidence
from .planner import duration, nearby, plan_for

PLAN = re.compile(r"安排.*(?:学习|自习|复习)|(?:学习|自习|复习).*安排|学(?:习)?计划|复习计划|自习计划|开始自习|开始学习|继续(?:上次|自习|学习)|准备.*考试|今天.*学什么|今天.*复习什么|推荐.*座位.*(?:书架|教材|辅导)|(?:教材|辅导书|书架).*座位|(?:帮我|我要|我想)(?:学|复习)|(?:小时|分钟).*复习|复习.*(?:小时|分钟)")
QUIZ = re.compile(r"出.*题|考考|测验|练习|换题再练|再来一题|下一题|复习.*(?:错题|知识点|薄弱|没掌握)|专项训练")
WEAK = re.compile(r"薄弱|易错|错题|没掌握|未掌握|答错|上次错|不熟")
FINISH = re.compile(r"结束(?:本次|今天的?)?(?:学习|自习)|学到这里|就到这里|结束并离馆|完成自习")
PROGRESS = re.compile(r"总结|进度|学习情况|学习记录|学习了|学了|正确率|学得|学过|学到哪|掌握情况|我的课程")
LIBRARY = re.compile(r"馆藏|查书|找书|借书|还书|书架|座位|空座|分座|选座|换座|占座|退座|靠窗|连坐|连座|空位|饮水机|厕所|卫生间|服务台|[一二三四五1-5]楼|入馆|离馆|我走了|座号|位置在哪|换一个|哪有座|有座吗")
STUDY = re.compile(r"复习|学习|自习|错题|薄弱|知识点|没掌握|答错|课程|讲义|教材|辅导书|什么是|是什么|解释|原理|区别|怎么理解|为什么|如何计算|上一节|刚才那|这道题|当前章节|书单")
READ_TOOLS = {"search_course_materials":"查讲义解决问题","get_learning_progress":"看个人进度",
              "get_weak_points":"查询薄弱知识点","get_course_materials":"查看教材、辅导书和馆藏"}


CONFIRM = re.compile(r"^(?:确认安排|确认选座并开始|确认并开始|就按这个计划|仅在线自习)[。！!]?$")
ENROLLED = re.compile("我的课程|选了哪些课|我有哪些课")
MATERIAL_LOCATION = re.compile(r"(?:教材|辅导书|参考书).{0,10}(?:在哪|哪里|哪层|哪一层|位置|书架|馆藏|有书吗)")


def wants_plan(text):
    return bool(PLAN.search(text) or re.search(
        r"(?:坐|座|附近|靠近|离).{0,12}(?:教材|辅导书|参考书|书架)|(?:教材|参考书|辅导书|书架).{0,12}(?:附近|近点|最近|坐)"
        r"|今天学哪门课|怎么复习|(?:小时|分钟).*安排|(?:我要|准备|打算)复习|^复习.+(?:靠窗|电源|隔间)",text))


def is_study(question, active=False):
    if FINISH.search(question) or "总结" in question and "学习" in question or ENROLLED.search(question):
        return True
    if wants_plan(question) and re.search(r"自习|复习计划|学习计划", question):
        return True
    if MATERIAL_LOCATION.search(question) and not re.search(r"《|》|作者|书名|这本书",question):
        return True
    if re.search("《|》|查书|作者|书名|借阅|取书|书架号|馆藏|找书|这本书", question):
        return False
    if wants_plan(question) or CONFIRM.fullmatch(question) or ("自习" in question and infer_course(question) and "座" in question):
        return True
    if LIBRARY.search(question):
        return False
    if any(b["title"]==question.strip() or (b["title"] in question and b["author"] in question)
           for b in BOOKS):
        return False
    if QUIZ.search(question) or PROGRESS.search(question) or WEAK.search(question):
        return True
    if any(b["title"] in question for b in BOOKS if len(b["title"])>1) and not re.search(
            "什么是|是什么|讲义|解释|复习|出题|测验|学习进度|课程|辅导书|教材|概念|怎么学|为什么", question):
        return False
    return bool(infer_course(question) or STUDY.search(question) or QUIZ.search(question)
                or PROGRESS.search(question) or (active and re.search("怎么|举例|例子|请讲|接着|重新讲|不懂",question)))


def select_tool(text, online):
    if FINISH.search(text) and not re.search("不要|别|不想|先不",text):
        return "finish_study_session","rules"
    if QUIZ.search(text) and not PLAN.search(text.replace("帮我复习","复习")):
        return "generate_quiz","rules"
    if wants_plan(text) or ("自习" in text and not PROGRESS.search(text)):
        return "create_study_plan","rules"
    if WEAK.search(text):
        return "get_weak_points","rules"
    if PROGRESS.search(text):
        return "get_learning_progress","rules"
    if re.search("辅导书|教材|参考书|书单",text):
        return "get_course_materials","rules"
    if online:
        try:
            chosen = ollama_client.request_model("为校园学习请求选择一个只读工具。概念问题用检索讲义。",
                {"question":text,"tools":READ_TOOLS},
                {"type":"object","properties":{"tool":{"type":"string","enum":list(READ_TOOLS)}},
                 "required":["tool"]}, max_tokens=55)["tool"]
            if chosen in READ_TOOLS:
                return chosen,"open"
        except (OSError,ValueError,KeyError,TypeError):
            pass
    return "search_course_materials","rules"


def summary_text(result):
    duration = f"{result['seconds']//60} 分钟" if result["seconds"]>=60 else "不足 1 分钟"
    return (f"已保存{result['course']}自习记录，本次用时{duration}。\n"
            f"答疑 {result['questions']} 次，练习 {result['total']} 题，答对 {result['correct']} 题。\n"
            f"下次建议从「{result['next']}」开始。")


def study_events(service, student, question, online, card, world, token, selected=None):
    profile = service.profile(student)
    with profile.lock:
        yield from StudyAgent(profile, service.indices, world, token, online).run(question,card,selected)


class StudyAgent:
    def __init__(self, profile, indices, world, token, online):
        self.p, self.indices = profile,indices
        self.world, self.token, self.online = world,token,online
        self.step = 0

    def call(self, name, args, func, mode="workflow"):
        self.step += 1
        step = self.step
        yield dict(type="step",step=step,choices=list(READ_TOOLS) if mode=="open" else [name],mode=mode)
        yield dict(type="call",step=step,id=str(step),name=name,arguments=args)
        try:
            value = func()
        except (ValueError,SimulatorError) as e:
            yield dict(type="result",step=step,id=str(step),value={"error":str(e)},final=False)
            raise
        yield dict(type="result",step=step,id=str(step),value=value,final=False)
        return value

    def done(self, text, **extra):
        return dict(type="done",answer=text,limited=False,**extra)

    def run(self, text, card, selected):
        p = self.p
        action = None
        if card is None and CONFIRM.fullmatch(text):
            if not p.offer:
                yield self.done("请先生成自习计划，再确认座位。")
                return
            card = {"action":"remote" if text.startswith("仅在线") else "start","id":p.offer["id"]}
        if card is not None:
            if not isinstance(card,dict) or card.get("action") not in (
                    "start","remote","answer","correct","finish","plan","quiz","progress","read","materials"):
                raise ValueError("无法识别这个学习操作。")
            action = card["action"]
        session = p.active()
        if not action and ENROLLED.search(text):
            courses = yield from self.call("get_enrolled_courses",{},lambda:[
                {"name":COURSES[c]["name"], "exam":COURSES[c]["exam"]} for c in p.enrolled])
            yield self.done("本学期已选课程和模拟考试日期\n"+"\n".join(
                c["name"]+" · "+c["exam"] for c in courses))
            return
        if action in ("start","remote"):
            yield from self.start(card,session)
            return
        if action in ("answer","correct"):
            if "value" not in card:
                raise ValueError("请选择答案。")
            result = yield from self.call("correct_attempt" if action=="correct" else "record_attempt",card,
                lambda:p.grade(card.get("id"),card["value"],action=="correct"))
            mark = "本题记为正确" if result["correct"] else "本题待加强"
            due = datetime.fromisoformat(result["due_at"]).strftime("%m 月 %d 日 %H:%M")
            yield self.done(f"{mark}。参考答案为「{result['solution']}」。\n{result['explanation']}\n"
                            f"出处 · {result['source']}\n下次复习 · {due}", grade=result, course=result["course"])
            return
        if action:
            tool = {"plan":"create_study_plan","quiz":"generate_quiz","read":"search_course_materials",
                    "finish":"finish_study_session","materials":"get_course_materials",
                    "progress":"get_learning_progress"}[action]
            mode = "workflow"
        else:
            tool, mode = select_tool(text,self.online)
        if tool=="finish_study_session":
            if action and (not session or card.get("id")!=session["id"]):
                raise ValueError("自习状态已变化，请刷新后重试。")
            result = yield from self.call(tool,{},p.finish,mode)
            yield self.done(summary_text(result),summary=result,exit="离馆" in text)
            return
        explicit = card.get("course") if action else infer_course(text)
        if not explicit and "继续上次" in text and not session:
            previous = p.dashboard()["history"]
            if previous:
                explicit = previous[0]["course"]
        cid = p.check(explicit or (session or {}).get("course") or selected or p.dashboard()["suggested"])
        if session and cid!=session["course"] and tool in ("generate_quiz","create_study_plan"):
            raise ValueError("请先结束当前自习，再开始另一门课。")
        sid = session["id"] if session and session["course"]==cid else None
        info = COURSES[cid]
        name = info["name"]
        target = topic_for(cid,text)
        index = self.indices[cid]
        args = {"course":cid}
        if tool=="get_course_materials":
            books = yield from self.call(tool,args,lambda:materials(cid),mode)
            yield self.done(name+"的教材和辅导资料如下。",books=books,course=cid)
            return
        if tool=="search_course_materials":
            contextual = bool(re.search("当前章节|这道题|这一节|这个知识点|刚才那|再解释|举个例子",text))
            query = (session["topic"] if contextual and sid and not target else text)
            docs = yield from self.call(tool,dict(**args,query=query),
                                        lambda:index.search(query, mode="hybrid" if self.online else "tfidf"), mode)
            hint = {}
            if docs and docs[0]["source"]==info["source"]:
                matched = next((row[0] for row in BANKS[cid] if row[0] in docs[0]["section"]),None)
                if matched:
                    hint = yield from self.call("recall_last_attempt",dict(**args,topic=matched),
                                               lambda:p.recall(cid,matched))
            answer, sources = answer_from_evidence(text,docs,self.online,hint)
            if hint and sources and sources[0]==docs[0]:
                context = f"回顾上次练习 · {hint['prompt']}\n"
                if hint["choice"]!=hint["solution"]:
                    context += f"上次选了「{hint['choice']}」，这次注意和「{hint['solution']}」区分。"
                else:
                    context += "你把这道题标为了待加强。"
                answer = context+"\n\n"+answer
            if sid and sources:
                p.update(sid,target or topic_for(cid,sources[0]["section"]),question=True)
            topic = target or (topic_for(cid,sources[0]["section"]) if sources else None)
            yield self.done(answer, sources=sources,course=cid,practice=topic if sources else None)
            return
        if tool=="create_study_plan":
            yield from self.call("get_student_profile",{},lambda:dict(major=p.major,courses=p.enrolled,
                                  preferences=p.preferences,exam=info["exam"]))
        state = yield from self.call("get_weak_points" if WEAK.search(text) else "get_learning_progress",
                                    args,lambda:p.course(cid),mode)
        if tool in ("get_learning_progress","get_weak_points"):
            detail = "待加强 · "+"、".join(state["weak"]) if state["weak"] else "暂无薄弱项记录。"
            yield self.done(f"{name}已练习 {state['practiced']}/{len(state['topics'])} 个知识点，"
                            f"累计答对 {state['correct']}/{state['total']} 题。\n{detail}\n"
                            f"建议接着学习「{state['recommended']}」。",course=cid,
                            practice=state["recommended"],exit=bool(re.search("走了|离馆|出馆",text)))
            return
        if WEAK.search(text) and not state["weak"]:
            yield self.done(f"{name}还没有待加强记录。可以先试一题「{state['recommended']}」。",
                            course=cid,practice=state["recommended"])
            return
        if action and card.get("topic"):
            target = card["topic"]
        if target and not any(t[0]==target for t in BANKS[cid]):
            raise ValueError("当前课程中没有这个知识点。")
        topic = target or (state["weak"][0] if WEAK.search(text) else state["recommended"])
        if tool=="generate_quiz":
            if sid and not target and not WEAK.search(text) and "下一题" not in text and "再来一题" not in text:
                topic = session["topic"]
            if not target and re.search("关于|针对",text) and not WEAK.search(text):
                yield self.done("当前课程没有该主题的配套题，可以先查看课程讲义。")
                return
            docs = yield from self.call("search_course_materials",dict(**args,query=topic),
                lambda:[d for d in index.docs if d["source"]==info["source"] and topic in d["section"]])
            if not docs:
                yield self.done("没有找到配套讲义，已暂停出题。")
                return
            quiz = yield from self.call("generate_quiz",dict(**args,topic=topic),
                                        lambda:p.make_quiz(cid,topic,docs[0],sid))
            yield self.done(name+" · "+topic,quiz=quiz,course=cid)
            return
        if session:
            yield self.done("正在学习"+name+" · "+session["topic"]+"。可以继续练习或先结束本次自习。",course=cid,practice=session["topic"])
            return
        minutes = duration(text)
        books = yield from self.call("search_catalog",args,lambda:materials(cid))
        offer = yield from self.call("recommend_study_seat",{"shelves":[b["shelf"] for b in books if b["available"]]},
                           lambda:nearby(self.world,p.student,self.token,text,p.preferences,books))
        p.offer = yield from self.call("create_study_plan",dict(**args,topic=topic,minutes=minutes),
                                      lambda:plan_for(cid,state,topic,minutes,books,offer))
        yield self.done(f"建议用 {minutes} 分钟学习{name}的「{topic}」。"+offer["reason"],plan=p.offer,course=cid)

    def start(self,card,session):
        p = self.p
        plan = p.offer
        if session or not plan or plan["id"]!=card.get("id"):
            raise ValueError("计划已变更或已开始，请查看当前自习。")
        offer = plan["offer"]
        seat = None
        if card["action"]=="start":
            if not offer["seat"]:
                raise ValueError("暂无推荐座位，请重新安排或在线开始。")
            try:
                mine = yield from self.call("get_my_seats",{},lambda:self.world.personal(p.student,self.token))
            except SimulatorError:
                yield self.done("请先刷脸入馆，验证通过后继续确认座位。",gate_plan=plan["id"])
                return
            seat = offer["seat"]["id"]
            if mine["seat"]:
                if seat != mine["seat"]["id"]:
                    raise ValueError("已有其他座位，请重新生成计划，原座位仍保留。")
            elif offer.get("keep"):
                raise ValueError("原座位已释放，请重新生成计划。")
            else:
                try:
                    yield from self.call("assign_seats",{"seat":seat},
                        lambda:self.world.commit_students(p.student,self.token,[seat],offer["generation"]))
                except SimulatorError as e:
                    yield self.done(str(e)+" 请重新安排或在线学习。",retry=plan["course"])
                    return
        started = yield from self.call("start_study_session",{"course":plan["course"],"seat":seat},
                                       lambda:p.start(plan,seat))
        yield self.done(f"{plan['name']}自习已开始。先看「{plan['topic']}」讲义，再做一道练习。",
                        course=plan["course"],practice=started["topic"],started=True)
