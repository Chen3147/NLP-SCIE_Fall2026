const messages = document.querySelector("#messages");
const composer = document.querySelector("#composer");
const question = document.querySelector("#question");
const runStatus = document.querySelector("#run-status");
const runMeta = document.querySelector("#run-meta");
const steps = document.querySelector("#steps");
const traceBody = document.querySelector("#trace-body");
const emptyTrace = document.querySelector("#empty-trace");
const welcome = messages.querySelector(".welcome");
const stages = [...document.querySelectorAll("[data-stage]")];
const times = [...document.querySelectorAll("[data-minute]")];
const play = document.querySelector("#play");
const summary = document.querySelector("#summary");
let selectedRun;
let conversation = crypto.randomUUID();
let busy = false;
let changingTime = false;
let version = 0;
let current, study, selectedCourse, pendingPlan;
let studyVersion = 0;
const courseSelect = document.getElementById("my-course");

function updateControls() {
  for (const button of times) {
    button.disabled = busy || changingTime;
    button.setAttribute("aria-pressed", Number(button.dataset.minute) === current?.minute);
  }
  play.disabled = !current || current.closed || changingTime || busy;
  play.textContent = current?.playing ? "暂停" : "播放";
  composer.querySelector("button").disabled = busy || changingTime;
  byId("catalog-open").disabled = busy || changingTime || verifying;
  byId("progress").disabled = busy || changingTime || verifying;
  courseSelect.disabled = busy || Boolean(study?.active) || changingTime;
  student.disabled = busy || changingTime || verifying;
  gate.disabled = !current || current.closed || busy || changingTime || verifying;
  byId("verify-button").disabled = busy || changingTime || verifying;
  document.querySelector("#record").disabled = busy || changingTime || verifying;
}

async function syncSummary() {
  const ticket = ++version;
  try {
    const response = await fetch("/api/summary", {headers: identityHeaders()});
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (ticket !== version) return;
    current = data;
    showStudent();
    document.querySelector("#clock").textContent = data.time;
    byId("time-info").textContent = "模拟馆 · " + data.time;
    byId("vacancies").textContent = data.closed ? "已闭馆" : "空位 " + data.available;
    summary.textContent = data.closed ? "已闭馆" : `${data.playing ? "播放中" : "暂停"} · 全馆空位 ${data.available}`;
    updateControls();
  } catch {
    if (ticket === version) summary.textContent = "暂时无法同步座位";
  }
}

async function changeTime(action, params) {
  if (changingTime) return;
  changingTime = true;
  version++;
  updateControls();
  try {
    const response = await fetch("/api/" + action, {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(params),
    });
    if (!response.ok) throw new Error();
    await response.json();
    await syncSummary();
  } catch {
    summary.textContent = "时间切换失败，请重试";
  } finally {
    changingTime = false;
    updateControls();
  }
}
times.forEach((button) => button.addEventListener("click", () => {
  changeTime("seek", {minute: Number(button.dataset.minute)});
}));
play.addEventListener("click", () => changeTime("playback", {playing: !current.playing, speed: current.speed}));
const byId = id => document.getElementById(id);
const student = byId("student"), gate = byId("gate"), pass = byId("pass");
let verifying = false;
let active = sessionStorage.getItem("student") || "20260001";
const visit = () => localStorage.getItem("visit-" + active) || "";
function identityHeaders() { return {"X-Student": active, "X-Visit": visit()}; }
function showStudent() {
  const {students, me, closed} = current;
  if (!students) return;
  if (!students.some(item => item.id === active)) active = students[0].id;

  if (!student.options.length) {
    for (const item of students) {
      const option = new Option(item.name + " · " + item.id, item.id);
      option.dataset.name = item.name;
      student.add(option);
    }
    student.value = active;
  }
  const profile = students.find(p => p.id === active);
  byId("avatar").textContent = profile.name[0];
  byId("presence").textContent = closed ? "已闭馆" : me ? "在馆" : "未入馆";
  byId("presence").dataset.status = me ? "done" : "";
  byId("record").hidden = !me;
  gate.textContent = me ? "验证离馆" : "刷脸入馆";
  const seat = byId("seat-state");
  if (me?.seat) {
    const link = element("a", "locate", me.zone + " · " + me.seat.id + " ↗");
    link.href = "/library/?seat=" + encodeURIComponent(me.seat.id) + "&student=" + active;
    link.target = "_blank";
    link.rel = "noopener";
    seat.replaceChildren(link);
  } else {
    seat.textContent = closed ? "今日座位已清空" : me ? "还没有座位，直接说出想坐哪里" :
      profile.inside ? "该学生已在其他会话入馆" : "刷脸入馆后可选座，离馆自动退座";
  }
  byId("map").href = "/library/?student=" + active;
}
function openGate(mode, text="") {
  pendingPlan = null;
  const leaving = mode === "exit", record = mode === "history";
  pass.dataset.mode = mode;
  const me = current.me;
  byId("pass-title").textContent = record ? "我的记录" : leaving ? "验证离馆" : "刷脸入馆";
  byId("pass-note").textContent = student.selectedOptions[0].textContent +
    (record ? " · 当日最近记录" : leaving ? (me?.seat ? " · 仅释放 " + me.seat.id : " · 当前无座位") : " · 同行者分别验证，一人一座");
  byId("history").hidden = !record;
  byId("pass-body").hidden = record;
  byId("verify-error").textContent = "";
  if (record) {
    byId("history").replaceChildren(...me.history.slice().reverse().map(e =>
      element("li", "", [Math.floor(e.minute / 60), e.minute % 60].map(n => String(n).padStart(2,"0")).join(":") + "　" + e.action + "　" + e.details)));
  } else {
    byId("arrival").hidden = leaving;
    byId("departure").hidden = !leaving;
    byId("method").value = "face";
    byId("credential").replaceChildren(...current.students.map(p => new Option(p.name + " · " + p.id, p.id)), new Option("识别失败", ""));
    byId("credential").value = active;
    byId("preference").value = text;
    byId("party").replaceChildren();
    for (const p of current.students.filter(p => !p.inside && p.id !== active)) {
      const label = document.createElement("label"), box = document.createElement("input");
      box.type = "checkbox";
      box.value = p.id;
      label.append(box, p.name + " · " + p.id);
      byId("party").append(label);
    }
    byId("party").parentElement.open = false;
    updatePass();
  }
  if (!pass.open) pass.showModal();
}
function updatePass() {
  const count = document.querySelectorAll("#party input:checked").length;
  byId("party-count").textContent = "同行刷脸 · " + (count ? "共 " + (count + 1) + " 人" : "仅本人");
  byId("verify-button").textContent = pass.dataset.mode === "exit"
    ? (byId("method").value === "card" ? "模拟刷学生证离馆" : "模拟刷脸离馆")
    : (byId("preference").value.trim() ? "模拟刷脸并选座" : "模拟刷脸入馆");
}
function initGate() {
  student.onchange = () => {
    conversation = crypto.randomUUID();
    active = student.value;
    sessionStorage.setItem("student", active);
    selectedCourse = study = pendingPlan = null;
    messages.replaceChildren(welcome);
    byId("quick-start").replaceChildren();
    byId("records").replaceChildren();
    byId("chapters").replaceChildren();
    refreshStudy();
    selectedRun = null;
    steps.replaceChildren();
    runMeta.hidden = true;
    emptyTrace.hidden = false;
    runStatus.textContent = "等待运行";
    runStatus.dataset.status = "";
    question.value = "";
    byId("gate-message").hidden = true;
    current = null;
    updateControls();
    syncSummary();
  };
  gate.onclick = () => openGate(current.me ? "exit" : "enter");
  byId("record").onclick = () => openGate("history");
  byId("dismiss").onclick = () => pass.close();
  byId("verify").oninput = updatePass;
  byId("verify").onsubmit = async e => {
    e.preventDefault();
    if (busy || changingTime || verifying || pass.dataset.mode === "history") return;
    const entering = pass.dataset.mode === "enter";
    const text = entering ? byId("preference").value.trim() : "";
    const body = {student:active, token:visit(), scanned:byId("credential").value,
      direction:pass.dataset.mode, method:entering ? "face" : byId("method").value,
      companions: entering ? [...document.querySelectorAll("#party input:checked")].map(n=>n.value) : []};
    verifying = true;
    byId("verify-button").disabled = true;
    updateControls();
    try {
      const response = await fetch("/api/gate", {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
      const result = await response.json();
      if (!response.ok) throw new Error(result.message);
      for (const [id, token] of Object.entries(result.tickets || {})) localStorage.setItem("visit-" + id, token);
      pass.close();
      byId("gate-message").hidden = false;
      byId("gate-message").textContent = result.message;
      await syncSummary();
      if (result.summary) {
        const s = result.summary;
        byId("gate-message").textContent += " · 已保存" + s.course + "自习，答对 " + s.correct + "/" + s.total + " 题。下次从" + s.next + "开始。";
      }
      if (entering && pendingPlan && !text) {
        const id = pendingPlan;
        pendingPlan = null;
        await send("确认座位并开始自习", {action:"start", id});
      } else if (text) { question.value = ""; await send(text); }
      else await refreshStudy();
    } catch (err) {
      byId("verify-error").textContent = err.message;
    } finally {
      verifying = false;
      byId("verify-button").disabled = false;
      updateControls();
    }
  };
}
initGate();
syncSummary();
setInterval(() => { if (!changingTime) syncSummary(); }, 1000);
document.querySelectorAll(".examples button").forEach((button) => {
  button.addEventListener("click", () => send(button.textContent));
});


function element(tag, className, content) {
  const node = document.createElement(tag);
  node.className = className;
  if (content !== undefined) node.textContent = content;
  return node;
}

function field(label, value) {
  const box = element("div", "field");
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  box.append(element("h4", "", label), element("pre", "", text));
  return box;
}

function renderTrace(run) {
  const statusLabels = {
    running: "运行中",
    done: "已完成",
    limited: "达到步数上限",
    error: "运行失败",
  };
  runStatus.textContent = statusLabels[run.status];
  runStatus.dataset.status = run.status === "limited" ? "error" : run.status;
  runMeta.hidden = false;
  const metadata = run.meta ? `${run.meta.domain} · ${run.meta.model} · ${run.steps.size} / ${run.meta.limit || 5} 轮` : "";
  runMeta.textContent = metadata;
  emptyTrace.hidden = true;

  steps.replaceChildren();
  if (run.meta?.intent) {
    const sources = {model: "模型", fallback: "模型不可用，回退本地规则", rules: "本地规则", card: "界面操作"};
    steps.append(element("li", "step-info",
      (run.meta.intent_source === "card" ? "界面操作" : "意图判断 · " + run.meta.intent + " · " + (sources[run.meta.intent_source] || "本地规则"))
      + (run.meta.followup ? " · 依赖上文" : "")));
  }
  if (run.context) {
    steps.append(element("li", "step-info", (run.context.offer ? "上次提议 · " : "上次查询主题 · ") + run.context.previous),
                 element("li", "step-info", "本次追问 · " + run.context.current),
                 element("li", "step-info", "只读上下文 · " + run.context.resolved));
    if (run.context.source) {
      const labels = {model: "模型补全", fallback: "模型补全未通过核对，改用本地规则", rules: "本地规则补全", offer: "确认上一轮提议"};
      steps.append(element("li", "step-info", "补全方式 · " + (labels[run.context.source] || run.context.source)));
    }
  } else if (run.text) {
    steps.append(element("li", "step-info", "用户提问 · " + run.text));
  }
  if (run.normalized) steps.append(element("li", "step-info", "按以下内容理解 · " + run.normalized));
  if (run.guard) steps.append(element("li", "step-info", "范围检查 · " + run.answer.textContent));
  if (run.social) {
    const label = run.social === "model" ? "模型接话"
      : run.social === "fallback" ? "模型不可用，本地兜底" : "本地对话回复";
    steps.append(element("li", "step-info", label + " · 未调用业务工具" +
      (run.keptTopic ? "，保留上次查询主题" : "")));
  }
  if (run.clarify) {
    const label = run.clarify === "model" ? "模型追问"
      : run.clarify === "fallback" ? "模型不可用，本地兜底" : "本地澄清";
    steps.append(element("li", "step-info", label + " · 未调用业务工具" +
      (run.keptTopic ? "，保留上次查询主题" : "")));
  }
  if (run.recovered) steps.append(element("li", "step-info", "模型中断，已根据本次工具返回整理结果，未重复提交。"));
  for (const [number, step] of run.steps) {
    const card = element("li", "step");
    card.dataset.step = number;
    card.append(element("h3", "step-title", `第 ${number} 轮`));
    if (step.choices?.length) {
      const menu = element("details", "raw");
      const tag = step.mode === "rules" ? "离线或规则选择" : step.mode === "open" ? "模型自主选择" : step.mode === "decision" ? "模型根据结果选择" : step.mode === "retry" ? "校验后重试" : "按执行结果限定";
      menu.append(element("summary", "", tag + " · " + step.choices.length + " 个可选动作"),
                  field("本轮可选动作", step.choices.join("、")));
      card.append(menu);
    }
    if (step.textFinal) card.append(field("最终回答 · 根据工具结果整理", step.textFinal));
    if (step.review) card.append(element("p", "step-info", "完成核验 · " + step.review + "已交回模型判断。"));
    if (!step.review && !step.textFinal && !step.calls.size && !step.error && run.status === "running") {
      card.append(element("p", "step-info", "等待模型选择下一步…"));
    }
    for (const call of step.calls.values()) {
      const body = element("div", "call");
      body.dataset.tool = call.name;
      body.append(element("code", "", call.name));
      if (!call.final) body.append(element("span", "args", " " + JSON.stringify(call.arguments)));
      const fields = element("div", "fields");
      fields.append(
        field("参数", call.arguments),
        field(call.final ? "最终输出" : "返回结果", call.result ?? (step.error || run.status !== "running" ? "未取得结果" : "等待工具返回…")),
      );
      if (call.final) {
        body.append(field("最终回答 · 已核对工具结果", call.result));
        const raw = element("details", "raw");
        raw.append(element("summary", "", "查看模型提交的参数"), field("参数", call.arguments));
        body.append(raw);
      } else {
        const result = call.result;
        const quick = result?.shelf || (result?.records && "匹配书目 " + result.records.length + " 条")
          || (result?.locations && result.facility + " · " + Object.values(result.locations)[0])
          || result?.floors?.map((floor) => floor.floor + "F 空位 " + floor.available).join(" · ")
          || result?.assignment?.seat_ids.join("、")
          || result?.prompt || (result?.options && "找到 " + result.options.length + " 组候选")
          || result?.message || result?.source
          || (Array.isArray(result) && "返回 " + result.length + " 项");
        if (quick) body.append(element("p", "quick", quick));
        if (result?.corrected) body.append(element("p", "quick", run.meta.domain === "学习"
          ? "复习记录已修正。" : "已按原问题校正参数，详见返回结果。"));
        const details = element("details", "raw");
        details.open = call.expanded ?? Boolean(result && !quick);
        const summary = element("summary", "", "参数与返回结果");
        summary.addEventListener("click", () => { call.expanded = !details.open; });
        details.append(summary, fields);
        body.append(details);
      }
      card.append(body);
    }
    if (step.error) card.append(element("p", "step-info step-error", step.error));
    steps.append(card);
  }
  if (run.status !== "running" && !run.guard &&
      (run.social || run.clarify || run.meta?.domain === "学习" || run.recovered || run.status !== "done")) {
    steps.append(element("li", "step-info", (run.status === "error" ? "失败提示 · " : "实际回复 · ") + run.answer.textContent));
  }
  for (const stage of stages) {
    stage.classList.toggle("active", run.status === "running" && stage.dataset.stage === run.stage);
  }
}

function selectRun(run) {
  selectedRun?.button.setAttribute("aria-pressed", "false");
  selectedRun = run;
  run.button.setAttribute("aria-pressed", "true");
  renderTrace(run);
  traceBody.scrollTop = 0;
}

function addTurn(text) {
  messages.querySelector(".welcome")?.remove();
  const turn = element("article", "turn");
  const header = element("div", "turn-meta");
  const button = element("button", "history-button", "查看轨迹");
  button.type = "button";
  button.setAttribute("aria-label", `查看轨迹 · 第 ${messages.children.length + 1} 次运行`);
  const timestamp = element("span", "", current?.time);
  header.append(element("span", "", student.selectedOptions[0]?.dataset.name), timestamp, button);
  const answer = element("p", "answer", "正在查询…");
  turn.append(header, element("p", "question", text), answer);
  messages.append(turn);
  messages.scrollTop = messages.scrollHeight;
  const run = { timestamp, button, answer, steps: new Map(), status: "running", stage: "model" };
  button.addEventListener("click", () => {selectRun(run); byId("trace").showModal();});
  selectRun(run);
  return run;
}

function applyEvent(run, event) {
  const step = run.steps.get(event.step);
  switch (event.type) {
    case "run":
      run.meta = event;
      byId("model").textContent = event.model;
      run.timestamp.textContent = event.domain === "学习" ? "学习" : event.time;
      break;
    case "normalized":
      run.normalized = event.value;
      break;
    case "context":
      run.context = event;
      break;
    case "step":
      run.steps.set(event.step, { calls: new Map(), mode: event.mode, choices: event.choices });
      run.stage = "model";
      break;
    case "call":
      step.calls.set(event.id, event);
      run.stage = "tool";
      break;
    case "result": {
      const call = step.calls.get(event.id);
      call.result = event.value;
      if (event.value?.assignment) {
        const link = element("a", "locate", "在座位图中查看 ↗");
        link.href = "/library/?seat=" + encodeURIComponent(event.value.assignment.seat_ids[0]) + "&student=" + active;
        link.target = "_blank";
        link.rel = "noopener";
        run.answer.after(link);
        syncSummary();
      }
      call.final = event.final;
      run.stage = event.final ? null : "observation";
      break;
    }
    case "text_final":
      step.textFinal = event.value;
      break;
    case "step_error":
      step.error = event.message;
      break;
    case "review":
      step.review = event.message;
      break;
    case "error":
      run.status = "error";
      run.answer.textContent = event.message;
      break;
    case "done":
      run.social = event.social;
      run.clarify = event.clarify;
      run.keptTopic = event.kept_topic;
      run.guard = event.guard;
      if (event.exit && current?.me) openGate("exit");
      if (event.enter && !current?.me && !current?.closed) openGate("enter", run.text);
      run.recovered = event.recovered;
      run.status = event.limited ? "limited" : "done";
      run.answer.textContent = event.limited
        ? `达到步数上限。\n${event.answer}`
        : event.answer;
      if (event.gate_plan) {
        openGate("enter");
        pendingPlan = event.gate_plan;
        byId("pass-note").textContent += " · 验证后按已确认计划选座";
      }
      if (event.course) selectedCourse = event.course;
      addLearningActions(run, event);
      break;
  }

  if (selectedRun === run) {
    const follow = traceBody.scrollHeight - traceBody.scrollTop - traceBody.clientHeight < 50;
    renderTrace(run);
    if (follow) traceBody.scrollTop = traceBody.scrollHeight;
  }
  if (run.status !== "running") {
    messages.scrollTop = messages.scrollHeight;
    if (selectedRun === run && traceBody.scrollHeight <= traceBody.clientHeight + 8) traceBody.scrollTop = 0;
  }
}

async function readEvents(response, onEvent) {
  let buffer = "";
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      const lines = (buffer + value).split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        if (line) onEvent(JSON.parse(line));
      }
    }
    if (buffer.trim()) onEvent(JSON.parse(buffer));
  } finally {
    await reader.cancel();
    reader.releaseLock();
  }
}

function setBusy(value) {
  busy = value;
  updateControls();
}

async function send(text, card) {
  if (busy || changingTime || !text) return;
  const run = addTurn(text);
  run.text = text;
  setBusy(true);
  try {
    const response = await fetch("/api/agent", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...identityHeaders() },
      body: JSON.stringify({ question: text, card, course:selectedCourse, conversation }),
    });
    if (!response.ok) {
      const payload = await response.json();
      applyEvent(run, { type: "error", message: payload.error });
      return;
    }
    await readEvents(response, (event) => applyEvent(run, event));
    if (run.status === "running") throw new Error("Execution stream ended early");
    return run.status === "done";
  } catch {
    applyEvent(run, { type: "error", message: "连接中断。若刚才提交了选座、换座或退座，请先查询“我的座位”，确认结果后再操作。" });
  } finally {
    await Promise.all([syncSummary(),refreshStudy()]);
    setBusy(false);
  }
}

composer.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = question.value.trim();
  if (text && !busy && !changingTime) {
    question.value = "";
    send(text);
  }
});
question.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (!busy) composer.requestSubmit();
  }
});
const catalog = byId("catalog"), titleField = byId("book-title"), authorField = byId("book-author");
let books = [];
function filterBooks() {
  const term = titleField.value.trim().replace(/[《》]/g, "").toLowerCase();
  const author = authorField.value.trim().replace("钟", "锺");
  const matches = books.filter(b => b.title.toLowerCase().includes(term) && b.author.includes(author));
  const box = byId("book-options");
  box.replaceChildren();
  for (const b of matches) {
    const button = element("button", "", "《" + b.title + "》");
    button.type = "button";
    button.append(element("span", "", b.author));
    button.onclick = () => {titleField.value = b.title; authorField.value = b.author; filterBooks();};
    box.append(button);
  }
  if (!matches.length) box.append(element("p", "", "未找到完全匹配的条目，可提交查询相近书名。"));
}
byId("catalog-open").onclick = () => { filterBooks(); catalog.showModal(); titleField.focus(); };
byId("catalog-close").onclick = () => catalog.close();
byId("book-form").oninput = () => { titleField.setCustomValidity(""); filterBooks(); };
byId("book-form").onsubmit = event => {
  event.preventDefault();
  const title = titleField.value.replace(/[《》]/g, "").trim();
  const author = authorField.value.trim();
  const returning = event.submitter?.value === "return";
  if (!title && !author && !returning) {
    titleField.setCustomValidity("请先输入书名或作者");
    titleField.reportValidity();
    return;
  }
  const query = title ? "《" + title + "》" + author + (returning ? " 还到哪" : " 在哪") :
    returning ? "还书点在哪" : "查书 作者" + author;
  catalog.close();
  send(query);
};
fetch("/api/config")
  .then((response) => response.json())
  .then((config) => {
    byId("model").textContent = config.online ? config.model : "离线规则";
    books = config.catalog || [];
    byId("catalog-notice").textContent = "模拟馆藏 · " + books.length + " 条书目 · 点选书目可填入作者";
    filterBooks();
  })
  .catch(() => { document.querySelector("#model").textContent = "暂时无法连接"; });
function actionButton(label, action, color="secondary") {
  const button = element("button", "button " + color, label);
  button.type = "button";
  button.onclick = () => { if (!busy && !changingTime) action(); };
  return button;
}

const currentCourse = () => study.courses.find(c => c.id === selectedCourse);
const reviewLabels = {new:"未练习", weak:"待加强", learning:"巩固中", mastered:"已掌握"};
function requestPlan(cid, minutes = 60) {
  const course = study.courses.find(c => c.id === cid);
  send("安排 " + minutes + " 分钟的" + course.name + "自习", {action:"plan",course:cid});
}
function quizButton(cid, topic, label="来一道练习") {
  return actionButton(label, () => send(topic ? "练习「"+topic+"」" : "下一题", {action:"quiz",course:cid,topic}));
}
function locateBook(book) {
  return send("《"+book.title+"》"+book.author+" 在哪");
}
function bookList(books) {
  const list = element("div","book-list");
  for (const book of books) {
    const button = actionButton("", () => locateBook(book),"book");
    const location = book.available ? book.shelf+" · 第 "+book.tier+" 层" : "已借完";
    button.append(element("span","role",book.role),element("span","book-title",book.title),
                  element("small","",book.author+" · "+location),element("span","arrow","›"));
    list.append(button);
  }
  return list;
}
function stagesList(plan) {
  const list = element("ol","stages");
  for (const stage of plan.stages) {
    const row = element("li","",stage.label);
    row.append(element("span","",stage.minutes+" 分钟"));
    list.append(row);
  }
  return list;
}
function drawStudy() {
  const c = currentCourse(), session = study.active;
  const topic = session?.topic || c.recommended;
  const title = c.name+" · "+topic;
  byId("major").textContent = study.major;
  byId("session-label").textContent = session ? "自习进行中" : "我的课程";
  courseSelect.replaceChildren(...study.courses.map(i => new Option(i.name,i.id)));
  courseSelect.value = c.id;
  courseSelect.disabled = !!session || busy;
  welcome.querySelector("#greet").textContent = study.name+"，"+(session ? "继续自习吧" : "今天学点什么？");
  const reason = c.weak.includes(topic) ? "这部分上次答错了，建议再练一次。" :
                  c.last===topic ? "上次学到了这里，可以接着学。" : "我可以帮你查教材、找座位、安排练习。";
  welcome.querySelector("#tip").textContent = title+"。"+reason;
  const quick = welcome.querySelector("#quick-start");
  const read = () => openCourse(c.id,topic);
  quick.replaceChildren(
    session ? actionButton("阅读本节讲义",read) : actionButton("安排两小时自习",()=>requestPlan(c.id,120)),
    actionButton("讲讲"+topic,()=>send("请解释"+topic,{action:"read",course:c.id})),
    quizButton(c.id,topic,"考考我"));
  const focus = byId("focus");
  focus.replaceChildren();
  const meta = element("div","course-meta");
  meta.append(element("span","",c.exam.slice(5).replace("-"," / ")+" 模拟考试"),
              element("span","",c.practiced+" / "+c.topics.length+" 个知识点已练"));
  const bar = element("progress","coverage");
  bar.max = c.topics.length;
  bar.value = c.practiced;
  focus.append(meta,bar);
  if (session) {
    focus.append(element("h3","","当前 · "+topic),stagesList(session.plan),
      element("p","subtext","计划 "+session.minutes+" 分钟 · 已提问 "+session.questions+" 次 · 作答 "+session.total+" 题"));
    const buttons = element("div","session-actions");
    buttons.append(actionButton("阅读讲义",read),quizButton(c.id,topic,"专项练习"));
    focus.append(buttons,actionButton("结束自习并总结",()=>send("结束自习",{action:"finish",id:session.id}),"primary wide"));
  } else {
    focus.append(element("h3","",c.weak.includes(topic)?"优先复习 · "+topic:"建议学习 · "+topic),
        element("p","subtext",c.last ? "上次停在「"+c.last+"」 · "+c.weak.length+" 项待加强" : "根据课程进度推荐，生成计划后再确认座位。"));
    const row = element("div","session-actions");
    const time = element("select","duration");
    time.setAttribute("aria-label","自习时长");
    for (const min of [30,45,60,90,120,150,180]) time.add(new Option(min+" 分钟",min,false,min===60));
    row.append(time,actionButton("生成自习计划",()=>requestPlan(c.id,Number(time.value)),"primary"));
    focus.append(row);
  }
  byId("shelves").replaceChildren(bookList(c.books));
  byId("shortcuts").replaceChildren(
    session ? actionButton("看本节讲义",read) : actionButton("安排自习",()=>requestPlan(c.id)),
    quizButton(c.id,topic,"练一题"),
    actionButton("我的薄弱项",()=>send("查看我的薄弱知识点")),
    actionButton("找附近的书",()=>send("查看本课教材",{action:"materials",course:c.id})));
}

async function refreshStudy() {
  const ticket = ++studyVersion;
  try {
    const res = await fetch("/api/study",{headers:identityHeaders()});
    if (!res.ok) throw new Error();
    const data = await res.json();
    if (ticket !== studyVersion) return;
    study = data;
    selectedCourse = data.active?.course || (data.courses.some(c=>c.id===selectedCourse) ? selectedCourse : data.suggested);
    drawStudy();
  } catch (error) {
    if (ticket!==studyVersion) return;
    byId("focus").textContent = "暂时无法读取课程。请确认新版服务已启动。";
    byId("shelves").replaceChildren();
    courseSelect.replaceChildren();
  }
}

function addLearningActions(run, event) {
  const box = element("div","learning-actions");
  const cid = event.course;
  async function submit(label,card) {
    if (box.dataset.sent) return;
    box.dataset.sent = "1";
    const buttons = box.querySelectorAll("button");
    buttons.forEach(b=>b.disabled=true);
    const ok = await send(label,card);
    if (!ok) {
      delete box.dataset.sent;
      buttons.forEach(b=>b.disabled=false);
    }
  }
  if (event.plan) {
    const plan = event.plan, offer = plan.offer;
    box.classList.add("plan");
    const first = element("strong","",plan.name+" · "+plan.topic+"　"+plan.reason);
    box.append(first,stagesList(plan));
    if (offer.seat) {
      const label = (offer.keep ? "当前座位 " : "推荐座位 ")+offer.seat.id;
      const link = element("a","locate",label+" · "+offer.seat.features.join(" / ")+" ↗");
      link.href = "/library/?seat="+encodeURIComponent(offer.seat.id)+"&student="+active;
      link.target="_blank"; link.rel="noopener";
      box.append(link);
      const guide = offer.nearby?.find(b=>b.book===plan.books[1]?.title);
      if (guide) box.append(element("small","",offer.zone+" · 距辅导书架约 "+guide.grid_distance+" 格（模拟布局）"));
    }
    for (const b of plan.books.slice(0,2)) {
      box.append(element("small","",b.role+"《"+b.title+"》 · "+(b.available?b.shelf+" 第 "+b.tier+" 层":"已借完")));
    }
    const row = element("div","session-actions");
    if (offer.seat) {
      const label = offer.keep ? "用当前座位开始" : "确认选座并开始";
      row.append(actionButton(label,()=>submit(label,{action:"start",id:plan.id}),"primary"));
    }
    row.append(actionButton("仅在线自习",()=>submit("仅在线自习",{action:"remote",id:plan.id})));
    box.append(row);
  }
  if (event.retry) box.append(actionButton("重新安排",()=>requestPlan(event.retry)));
  if (event.books) box.append(bookList(event.books));
  if (event.quiz) {
    const quiz = event.quiz;
    box.classList.add("quiz");
    box.append(element("strong","",quiz.prompt));
    quiz.options.forEach((option,value)=>{
      const label = String.fromCharCode(65+value)+" · "+option;
      box.append(actionButton(label,()=>submit(label,{action:"answer",id:quiz.id,value})));
    });
  }
  if (event.grade) {
    const grade = event.grade;
    const label = grade.corrected ? "撤销修正" : grade.correct ? "改为待加强" : "改为答对";
    box.append(actionButton(label,()=>submit(label+" · "+grade.topic,{
      action:"correct",id:grade.id,value:grade.corrected?null:!grade.correct})),
      grade.correct ? quizButton(cid,undefined,"下一题") : quizButton(cid,grade.topic,"换题再练"));
  }
  if (event.started) box.append(actionButton("阅读本节讲义",()=>openCourse(cid,event.practice)));
  if (event.sources?.length) box.append(actionButton("查看原文",()=>openCourse(cid,null,event.sources[0])));
  if (event.practice) box.append(quizButton(cid,event.practice));
  if (event.grade || event.sources?.length) {
    const guide = study?.courses.find(c=>c.id===cid)?.books.find(b=>b.role==="辅导书");
    if (guide) box.append(actionButton("查辅导书位置",()=>locateBook(guide)));
  }
  if (event.summary) {
    box.append(actionButton("安排下一次自习", () => requestPlan(event.summary.course_id)));
    if (current?.me) box.append(actionButton("验证离馆",()=>openGate("exit")));
  }
  if (box.children.length) run.answer.after(box);
}

courseSelect.onchange = () => { selectedCourse = courseSelect.value; drawStudy(); };
byId("show-trace").onclick=()=>byId("trace").showModal();
byId("progress").onclick = () => {
  if (!study) return;
  const records = byId("records");
  records.replaceChildren(element("p","course-hint",study.name+" · "+study.major+" · 练习按课程独立记录"));
  for (const c of study.courses) {
    const item = element("details","chapter");
    item.open = selectedCourse === c.id;
    item.append(element("summary","",c.name+" · 答对 "+c.correct+"/"+c.total+" 题"));
    for (const t of c.topics) {
      const row = element("div","topic-row");
      const due = t.due_at ? " · "+(t.due?"已到期":"下次 "+t.due_at.slice(5,16).replace("T"," ")) : "";
      row.append(element("span","",t.topic+" · "+reviewLabels[t.status]),
        element("small","","答错 "+t.wrong+"/"+t.attempts+" 次"+due));
      if (!study.active || c.id === selectedCourse) row.append(actionButton("练习",()=>{
        byId("archive").close();
        send("练习「"+t.topic+"」",{action:"quiz",course:c.id,topic:t.topic});
      }));
      item.append(row);
    }
    records.append(item);
  }
  records.append(element("h3","","最近自习"));
  if (!study.history.length) records.append(element("p","course-hint","结束一次自习后，这里会显示学习记录。"));
  for (const s of study.history) {
    const name = study.courses.find(c=>c.id===s.course)?.name || s.course;
    const row = element("div","history-row",new Date(s.started).toLocaleString("zh-CN")+" · "+name+" · "+s.topic+" · 答对 "+s.correct+"/"+s.total+" 题");
    if (!study.active && study.courses.some(c => c.id === s.course)) {
      row.append(actionButton("继续这门课", () => {
        byId("archive").close();
        requestPlan(s.course);
      }));
    }
    records.append(row);
  }
  byId("archive").showModal();
};
const course = byId("course");
byId("course-open").onclick = () => { if (study) openCourse(selectedCourse); };
byId("course-close").onclick = () => course.close();
async function openCourse(cid,topic,target) {
  const chapters = byId("chapters");
  byId("course-title").textContent = study.courses.find(c=>c.id===cid).name+" · 课程讲义";
  chapters.textContent="读取讲义…";
  course.showModal();
  try {
    const response = await fetch("/api/course?course="+encodeURIComponent(cid),{headers:identityHeaders()});
    if (!response.ok) throw new Error();
    const data = await response.json();
    chapters.replaceChildren();
    for (const warning of data.warnings) chapters.append(element("p","",warning));
    if (!data.documents.length) chapters.append(element("p","","暂无课程资料。"));
    let selected;
    for (const doc of data.documents) {
      const item = element("details","chapter");
      item.append(element("summary","",doc.section),element("small","",doc.source),
                  element("p","",doc.text),actionButton("根据本节提问",()=>{
        course.close();
        question.value="请解释 "+doc.section.replace(/^\d+\s*/,"")+" ";
        question.focus();
      }));
      if ((target && target.source===doc.source && target.text===doc.text) || (topic && doc.section.includes(topic))) {
        item.open=true;
        selected=item;
      }
      chapters.append(item);
    }
    if (selected) selected.scrollIntoView({block:"nearest"});
    else chapters.scrollTop=0;
  } catch { chapters.textContent="暂时无法读取讲义，请关闭后重试。"; }
}
refreshStudy();
