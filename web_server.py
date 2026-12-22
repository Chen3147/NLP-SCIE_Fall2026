"""Serve the campus demo and stream smolagents events as newline-delimited JSON."""

import argparse
import threading
import time
import webbrowser
from contextlib import nullcontext
import json
import logging
import unicodedata
from library_info import BOOKS, FACILITIES
from urllib.parse import urlsplit, parse_qs
from http.server import ThreadingHTTPServer
from pathlib import Path
from daily_simulator import SIMULATION_DATE
from simulator_server import Playback, SimulatorHandler, STATIC as MAP_FILES, WEB as MAP_DIR
from campus_tools import clock
from campus_agent import CONTINUATION, DecisionStep, IncompleteStep, SCOPE
from student_library import StudentLibrary, STUDENTS
from seat_simulator import SimulatorError

from smolagents.agents import ToolOutput
from smolagents.memory import ActionStep, FinalAnswerStep, ToolCall
from smolagents.utils import AgentGenerationError, AgentMaxStepsError

from run_agent import DEFAULT_MODEL, create_agent, create_model
from library_offline import model_available, RuleModel
from learning import ollama_client
from learning.memory import Learning
from learning.courses import COURSES, materials, SHELVES
from learning.agent import is_study, study_events
from dialogue import Dialogues, Topic, SHORT_FLOOR, CLARIFY, ACCEPT, DECLINE, compact
from seat_request import SeatRequest
import intent
from smalltalk import chat as model_chat, offline as offline_chat, social_hint

WEB_DIR = Path(__file__).resolve().parent / "web"
STATIC = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
}
DEMO_SEED = 20261101


def encode_json(value) -> bytes:
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def observation_value(observation: str):
    try:
        return json.loads(observation)
    except ValueError:
        return observation


def _active_study(learning, student):
    if not learning or student not in STUDENTS:
        return "", False
    try:
        active = learning.profile(student).active()
    except (ValueError, KeyError, TypeError):
        return "", False
    if not active:
        return "", False
    cid = active.get("course", "")
    name = COURSES.get(cid, {}).get("name", cid)
    topic = active.get("topic", "")
    return (f"{name} · {topic}" if topic else name), True


def _clip(value, limit):
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "…"


def _library_state(world, student, token):
    """Factual state for the intent reader. It is never a permission grant."""
    if not student or not hasattr(world, "personal"):
        return ""
    try:
        me = world.personal(student, token)
    except (SimulatorError, ValueError, TypeError, KeyError):
        return "未入馆或入馆凭证已失效。"
    parts = ["已入馆"]
    seat = me.get("seat")
    if seat:
        features = "、".join(seat.get("features", []))
        parts.append(f"当前座位 {seat.get('id')}" + (f"（{features}）" if features else ""))
    else:
        parts.append("当前没有座位")
    history = me.get("history") or []
    if history:
        last = history[-1]
        detail = f"{last.get('action', '')} {last.get('details', '')}".strip()
        if detail:
            parts.append("最近操作：" + detail)
    return _clip("；".join(parts), 240)


def _conversation_context(question, turn, previous, pending_display, learning, student,
                          world=None, token=None):
    study_text, active = _active_study(learning, student)
    state = _library_state(world, student, token) if world is not None else ""
    has_context = bool(
        (turn and (turn.last_question or turn.last_answer or turn.last_domain))
        or previous or pending_display or active
    )
    context = {"当前学生的话": question, "有没有上文": has_context}
    if turn:
        if turn.last_question:
            context["上一轮学生的话"] = turn.last_question
        if turn.last_answer:
            context["上一轮知伴的回复"] = turn.last_answer[:240]
    if previous:
        context["上次查询"] = _clip(previous.describe(), 400)
        if previous.kind == "book":
            context["可选书目"] = [
                _clip(f"《{title}》{author}", 80) for title, author in previous.books[:8]]
    if pending_display:
        context["待确认提议"] = _clip(pending_display, 240)
    if study_text:
        context["正在学习"] = _clip(study_text, 120)
    if state:
        context["图书馆状态"] = state
    return context, active


def _followup_context(question, previous, pending_display, pending_query, state=""):
    context = {"当前学生的话": question, "有没有上文": True}
    if previous:
        context["上次查询"] = _clip(previous.describe(), 400)
        if previous.kind == "book":
            context["可选书目"] = [
                _clip(f"《{title}》{author}", 80) for title, author in previous.books[:8]]
    if pending_display:
        context["待确认提议"] = _clip(pending_display, 240)
    if pending_query:
        context["提议查询"] = _clip(pending_query, 240)
    if state:
        context["图书馆状态"] = state
    return context


def _previous_context_text(previous, pending_display):
    parts = []
    if pending_display:
        parts.append("上次提议：" + pending_display)
    if previous:
        if previous.kind == "book":
            if previous.text:
                parts.append(previous.text)
            listing = "、".join(f"《{title}》{author}" for title, author in previous.books)
            if listing:
                parts.append("上次查到书目：" + listing)
        else:
            parts.append(previous.text or previous.describe())
    return "；".join(parts)


def _topic_from_query(query):
    try:
        req = SeatRequest(query)
    except (ValueError, TypeError, AttributeError, KeyError):
        return None
    if req.book_query:
        title, author = req.book_query
        books = ((title, author),) if title and author else ()
        return Topic("book", req.normalized, books=books)
    if req.place:
        return Topic("place", req.normalized, facility=req.place)
    if req.seat_intent:
        return Topic("seats", req.normalized)
    return None


def _offer_ready(query):
    if not query:
        return False
    try:
        req = SeatRequest(query)
    except (ValueError, TypeError, AttributeError, KeyError):
        return False
    return req.read_only and not req.management


def _read_only_request(question):
    try:
        return SeatRequest(question).read_only
    except (ValueError, TypeError, AttributeError, KeyError):
        return False


def _discard_continuation(world, student, token, conversation):
    if hasattr(world, "continuation"):
        world.continuation(student, token, conversation)


def _rule_decision(question, previous, pending_query, pending_display, learning, student):
    """Offline and model-outage fallback. The online path asks the model first."""
    if pending_query and ACCEPT.fullmatch(compact(question)):
        return {"domain": "馆务", "followup": True, "offer_reply": "接受", "resolved": pending_query}
    if pending_display and DECLINE.fullmatch(compact(question)):
        return {"domain": "闲聊", "followup": False, "offer_reply": "拒绝"}
    resolved = previous.resolve(question) if previous else None
    hint = social_hint(question) if not resolved else None
    study = learning is not None and not resolved and not hint and is_study(
        question, _active_study(learning, student)[1])
    if resolved:
        return {"domain": "馆务", "followup": True, "offer_reply": "无提议", "resolved": resolved}
    if hint:
        return {"domain": "闲聊", "followup": False, "offer_reply": "无提议", "hint": hint}
    if study:
        return {"domain": "学习", "followup": False, "offer_reply": "无提议"}
    if (SHORT_FLOOR.fullmatch(compact(question))
            and not question.startswith(("换成", "改成", "换到"))):
        return {"domain": "不清楚", "followup": False, "offer_reply": "无提议"}
    return {"domain": "馆务", "followup": False, "offer_reply": "无提议"}


def _social_event(result, turn, question, domain):
    if turn:
        if domain == "闲聊":
            turn.aside()
        if result.get("offer"):
            turn.make_offer(result["offer"], result.get("display", ""))
        turn.record(question, result["answer"], domain)
    return {
        "type": "done",
        "answer": result["answer"],
        "limited": False,
        "social": result.get("source", "rules"),
        "offer": result.get("display", ""),
        "kept_topic": bool(turn and turn.topic),
    }


def _clarify_done(question, context, online, model_id, turn):
    answer = intent.clarify(question, context, model_id) if online else None
    source = "model" if answer else ("fallback" if online else "rules")
    if not answer:
        answer = CLARIFY
    if turn:
        turn.aside()
        turn.record(question, answer, "不清楚")
    return {
        "type": "done", "answer": answer, "limited": False,
        "clarify": source, "kept_topic": bool(turn and turn.topic),
    }


def _study_turn(events, turn, question):
    for event in events:
        if event.get("type") == "done" and turn:
            turn.record(question, event.get("answer", ""), "学习")
        yield event


def agent_events(question: str, scenario: str, model_id: str, world, student=None, token=None,
                 *, learning=None, card=None, online=True, selected=None, dialogues=None, conversation=None):
    today = SIMULATION_DATE
    turn = dialogues.begin(conversation, student, token, world.generation) if dialogues else None
    previous = turn.previous if turn and card is None else None
    pending_query = turn.pending_query if turn and card is None else ""
    pending_display = turn.pending_display if turn and card is None else ""
    if turn:
        turn.pending_query = turn.pending_display = ""
    original = question
    context, _ = _conversation_context(
        original, turn, previous, pending_display, learning, student, world, token)
    if card is not None:
        decision = {"domain": "学习", "followup": False, "offer_reply": "无提议", "source": "card"}
    elif online:
        decision = intent.classify(original, context, model_id)
        if decision is not None:
            decision["source"] = "model"
        else:
            decision = _rule_decision(
                original, previous, pending_query, pending_display, learning, student)
            decision["source"] = "fallback"
    else:
        decision = _rule_decision(
            original, previous, pending_query, pending_display, learning, student)
        decision["source"] = "rules"
    domain = decision["domain"]
    followup = decision["followup"]
    offer_reply = decision["offer_reply"]
    if card is None and pending_display and online:
        guess = intent.offer_response(
            original, pending_display, context.get("上一轮知伴的回复", ""), model_id)
        if guess == "接受":
            offer_reply = "接受"
        elif guess == "拒绝":
            offer_reply = "拒绝"
        elif guess == "无关" and offer_reply == "接受":
            offer_reply = "无提议"
    accepted = False
    if card is None:
        if offer_reply in {"接受", "拒绝", "无关"} and not pending_display:
            offer_reply = "无提议"
        if offer_reply == "接受":
            if pending_query and _offer_ready(pending_query):
                accepted = True
                domain, followup = "馆务", False
            else:
                domain, followup, offer_reply = "不清楚", False, "无提议"
        elif offer_reply == "拒绝":
            domain, followup = "闲聊", False
        if CONTINUATION.fullmatch(original) and hasattr(world, "continuation"):
            domain, followup, offer_reply, accepted = "馆务", False, "无提议", False
        if domain == "馆务" and followup and offer_reply != "接受" and not _read_only_request(original):
            followup = False
    if domain == "学习" and learning is None and card is None:
        domain, followup = "馆务", False
    decision.update(domain=domain, followup=followup, offer_reply=offer_reply)
    ui_domain = "学习" if domain == "学习" else "图书馆" if domain == "馆务" else "对话"
    yield {
        "type": "run",
        "model": model_id if online else "离线规则",
        "domain": ui_domain,
        "intent": "界面操作" if card is not None else domain,
        "intent_source": decision["source"],
        "followup": bool(followup),
        "offer_reply": offer_reply,
        "seed": DEMO_SEED,
        "date": today.isoformat(),
        "time": clock(world.minute),
        "limit": 7 if isinstance(world, StudentLibrary) else 5,
    }
    if domain == "学习":
        _discard_continuation(world, student, token, conversation)
        events = study_events(learning, student, original, online, card, world, token, selected)
        yield from _study_turn(events, turn, original)
        return
    if domain in {"闲聊", "其他"}:
        _discard_continuation(world, student, token, conversation)
        result = None
        if online:
            # Chat replies must not turn library facts into casual claims.
            chat_context = {key: value for key, value in context.items()
                            if key not in {"图书馆状态", "正在学习"}}
            result = model_chat(original, chat_context, previous, model_id,
                                domain=domain, offer_reply=offer_reply)
        if result is None:
            if domain == "其他":
                result = {
                    "answer": SCOPE, "offer": "", "display": "",
                    "source": "fallback" if online else "rules",
                }
            else:
                hint = ("decline" if offer_reply == "拒绝"
                        else decision.get("hint") or social_hint(original) or "chat")
                result = offline_chat(original, hint, previous)
                if result is None:
                    result = {"answer": "我在呢。", "offer": "", "display": "", "source": "rules"}
                if online:
                    result["source"] = "fallback"
        yield _social_event(result, turn, original, domain)
        return
    if domain == "不清楚":
        _discard_continuation(world, student, token, conversation)
        yield _clarify_done(original, context, online, model_id, turn)
        return

    resolved = ""
    followup_mode = False
    fsource = None
    context_previous = ""
    if accepted:
        resolved = pending_query
        fsource = "offer"
        context_previous = pending_display
    elif followup and (previous or pending_query):
        candidates = []
        if pending_query:
            base = _topic_from_query(pending_query)
            if base:
                expected = base.resolve(original)
                if expected:
                    candidates.append((base, expected))
        if previous:
            expected = previous.resolve(original)
            if expected:
                candidates.append((previous, expected))
        if decision["source"] == "model":
            model_query = intent.resolve_followup(
                original,
                _followup_context(original, previous, pending_display, pending_query,
                                  context.get("图书馆状态", "")),
                model_id,
            )
            if model_query:
                if candidates:
                    for base, expected in candidates:
                        candidate, source = intent.validate_followup(
                            original, model_query, expected, base)
                        if source == "model":
                            resolved, fsource = candidate, "model"
                            break
                    if not resolved:
                        resolved, fsource = candidates[0][1], "fallback"
                else:
                    candidate, source = intent.validate_followup(original, model_query, "", None)
                    if candidate:
                        resolved, fsource = candidate, "model"
            elif candidates:
                resolved, fsource = candidates[0][1], "rules"
        else:
            if decision.get("resolved"):
                resolved, fsource = decision["resolved"], "rules"
            elif candidates:
                resolved, fsource = candidates[0][1], "rules"
        if resolved:
            followup_mode = True
            context_previous = _previous_context_text(previous, pending_display)
    tentative_followup = bool(followup and not resolved)
    if resolved:
        yield {
            "type": "context", "previous": context_previous, "current": original,
            "resolved": resolved, "offer": accepted, "source": fsource,
        }
    run_query = resolved or original
    model = create_model(model_id) if online else RuleModel(model_id="离线规则")
    with model.client if online else nullcontext():
        agent = create_agent(model, DEMO_SEED, today, scenario, world, student, token)
        agent.request.conversation = conversation
        if followup_mode:
            agent.followup = (context_previous, original)
        if not online:
            agent.open_first = False
            model.agent = agent
        stream = agent.run(run_query, stream=True)
        if agent.request.normalized != unicodedata.normalize("NFKC", run_query).strip():
            yield {"type": "normalized", "value": agent.request.normalized}
        message = agent.scope_message(run_query)
        if message:
            stream.close()
            if tentative_followup and message == SCOPE:
                _discard_continuation(world, student, token, conversation)
                yield _clarify_done(original, context, online, model_id, turn)
                return
            if turn:
                turn.record(original, message, "其他" if message == SCOPE else "馆务")
            yield {
                "type": "done", "answer": message, "limited": False, "guard": True,
                "exit": agent.request.management == "exit",
            }
            return
        step = 1
        text_final = False
        try:
            for item in stream:
                if isinstance(item, DecisionStep):
                    step = item.step
                    yield {"type": "step", "step": step, "choices": item.choices,
                           "mode": item.mode if online else "rules"}
                elif isinstance(item, IncompleteStep):
                    yield {"type": "review", "step": item.step, "message": item.reason}
                elif isinstance(item, ToolCall):
                    yield {
                        "type": "call", "step": step, "id": item.id,
                        "name": item.name, "arguments": item.arguments,
                    }
                elif isinstance(item, ToolOutput):
                    yield {
                        "type": "result", "step": step, "id": item.id,
                        "value": observation_value(item.observation),
                        "final": item.is_final_answer,
                    }
                elif isinstance(item, ActionStep) and item.step_number == step:
                    if item.is_final_answer and not item.tool_calls:
                        text_final = True
                    if item.error:
                        yield {"type": "step_error", "step": step,
                               "message": "工具或参数未通过校验，本轮没有可用结果。"}
                elif isinstance(item, FinalAnswerStep):
                    limited = isinstance(agent.memory.steps[-1].error, AgentMaxStepsError)
                    answer = str(item.output)
                    if turn and not limited:
                        turn.remember(agent)
                    if turn:
                        turn.record(original, answer, "馆务")
                    if text_final:
                        yield {"type": "text_final", "step": step, "value": answer}
                    yield {"type": "done", "answer": answer, "limited": limited,
                           "enter": "outside" in agent._facts()[1] and not agent.request.management}
        except AgentGenerationError:
            logging.exception("Library model generation failed")
            if agent.query_cache or agent.request.committed or agent.request.released:
                answer = agent._answer()
                if turn:
                    turn.record(original, answer, "馆务")
                yield {"type": "done", "answer": answer, "limited": False, "recovered": True}
            else:
                message = "模型暂时无法响应，未取得查询结果。请检查本机 Ollama 服务后重试。"
                if turn:
                    turn.record(original, message, "馆务")
                yield {"type": "error", "message": message}
        finally:
            stream.close()


class CampusHandler(SimulatorHandler):
    def do_GET(self):
        if not self._is_local():
            self.send_error(403)
            return
        path = urlsplit(self.path).path
        if path in ("/api/course","/api/study"):
            try:
                service = self.server.learning
                profile = service.profile(self.headers.get("X-Student"))
                if path == "/api/study":
                    dashboard = profile.dashboard()
                    for item in dashboard["courses"]:
                        item["books"] = materials(item["id"])
                    return self._json(dashboard)
                cid = profile.check(parse_qs(urlsplit(self.path).query).get("course",[profile.enrolled[0]])[0])
                index = service.indices[cid]
                self._json({"documents": index.docs, "warnings": index.warnings, "books": materials(cid)})
            except ValueError as exc:
                self._json({"error":str(exc)},400)
        elif path == "/api/config":
            self._json({"model": self.server.model_id, "facilities": FACILITIES,
                        "shelves": SHELVES,
                        "online": self.server.online(),
                        "catalog": [{"title":b["title"], "author":b["author"]} for b in BOOKS]})
        elif path == "/api/summary":
            state = self.playback.state()
            snapshot = state["snapshot"]
            world = self.playback.world
            try:
                me = world.personal(self.headers.get("X-Student"), self.headers.get("X-Visit"))
            except SimulatorError:
                me = None
            self._json({"me": me, "students": world.roster(), "time": clock(snapshot["minute"]), "playing": state["playing"], "speed": state["speed"],
                        "available": snapshot["available"], "minute": snapshot["minute"], "phase": snapshot["phase"],
                        "assigned": snapshot["assigned"], "closed": snapshot["minute"] >= snapshot["end"]})
        elif path in STATIC:
            name, content_type = STATIC[path]
            self._reply((WEB_DIR / name).read_bytes(), content_type)
        elif path.startswith("/library/") and path[8:] in MAP_FILES:
            name, content_type = MAP_FILES[path[8:]]
            self._reply((MAP_DIR / name).read_bytes(), content_type)
        else:
            super().do_GET()

    def do_POST(self):
        if not self._is_local():
            self.send_error(403)
            return
        if self.path != "/api/agent":
            return super().do_POST()
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if self.headers.get_content_type() != "application/json" or not 0 < length <= 8192:
                raise ValueError
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict):
                raise ValueError
            question = request["question"].strip()
            conversation = request.get("conversation")
            if conversation is not None and (not isinstance(conversation, str) or not 1 <= len(conversation) <= 80):
                raise ValueError
            if not 0 < len(question) <= 1000:
                raise ValueError
        except (ValueError, TypeError, AttributeError, KeyError):
            self._reply(encode_json({"error": "请输入有效的问题。"}), "application/json", 400)
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        events = agent_events(question, "random", self.server.model_id, self.playback.world,
                              self.headers.get("X-Student"), self.headers.get("X-Visit"),
                              dialogues=self.server.dialogues, conversation=conversation,
                              learning=self.server.learning, card=request.get("card"), selected=request.get("course"), online=self.server.online())
        try:
            for event in events:
                self.write_event(event)
        except (ValueError, SimulatorError) as error:
            self.write_event({"type": "error", "message": str(error)})
        except AgentGenerationError as error:
            self.log_error("%s", error)
            try:
                self.write_event({"type": "error", "message": "模型请求失败，请检查本机 Ollama 服务后重试。"})
            except (BrokenPipeError, ConnectionResetError):
                pass
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            logging.exception("CampusStudy request failed")
            self.write_event({"type":"error","message":"服务暂时无法完成请求。如涉及选座，请先查看“我的座位”，确认结果后再操作。"})
        finally:
            events.close()

    def write_event(self, event):
        self.wfile.write(encode_json(event) + b"\n")
        self.wfile.flush()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8878)
    parser.add_argument("--browser", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--data", type=Path, default=WEB_DIR.parent / "user-data")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()
    playback = Playback(DEMO_SEED, library=StudentLibrary)
    playback.world.seek(600)
    serve(args.port, args.model, playback, args.data, args.offline, args.browser)


def serve(port, model_id, playback, root=WEB_DIR.parent / "user-data", offline=False, browser=False):
    with ThreadingHTTPServer(("127.0.0.1", port), CampusHandler) as server:
        server.model_id = model_id
        server.dialogues = Dialogues()
        checked = 0
        def online():
            nonlocal checked
            if not offline and (not checked or time.monotonic() - checked >= 15):
                ollama_client.OFFLINE = not model_available(model_id)
                checked = time.monotonic()
            return not ollama_client.OFFLINE
        server.online = online
        server.learning = Learning(root, mode="tfidf" if offline else "hybrid")
        ollama_client.MODEL = model_id
        ollama_client.OFFLINE = offline
        online()
        server.playback = playback
        playback.learning = server.learning
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"CampusStudy  {url}", flush=True)
        if browser:
            threading.Timer(0.4, webbrowser.open, (url,)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            playback.close()


if __name__ == "__main__":
    main()
