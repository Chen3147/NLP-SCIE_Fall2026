const $ = (id) => document.getElementById(id);
const statusNames = { available: "空闲", occupied: "在座", assigned: "已分配" };
const number = new Intl.NumberFormat("zh-CN");
const time = (minute) => [Math.floor(minute / 60), minute % 60].map((x) => String(x).padStart(2, "0")).join(":");

const params = new URLSearchParams(location.search);
const integrated = location.pathname.startsWith("/library/");
const student = params.get("student") || sessionStorage.getItem("student") || "20260001";
if (integrated) {
  $("chat").hidden = false;
  $("people").value = 1;
  document.querySelector(".assignment h2").textContent = "实名选座 · " + student;
  $("notice").textContent = "请先在选座助手刷脸入馆。实名座位由本人退座或验证离馆后释放。";
}
const times = [...document.querySelectorAll("[data-minute]")];
for (const button of times) {
  button.addEventListener("click", () => act("seek", {minute: Number(button.dataset.minute)}));
}
let directory, shelves = {};
if (integrated) fetch("/api/config").then(r=>r.json()).then(data=>{
  directory=data.facilities;
  shelves=data.shelves || {};
  if (state) render();
}).catch(()=>{});
let state;
let floorNumber = 1;
let zoneCode;
let selectedSeat = params.get("seat");
const initialSeat = selectedSeat?.match(/^([1-5])F-([A-Z])\d+$/);
if (initialSeat) {
  floorNumber = Number(initialSeat[1]);
  zoneCode = initialSeat[2];

}

function attributes(seat) {
  return [seat.restroom && "近卫生间", seat.window && "靠窗", seat.aisle && "靠过道", seat.cubicle ? "隔间" : "开放座",
    seat.power ? "有电源" : "无电源"].filter(Boolean).join(" · ");
}
$("feature").addEventListener("change", render);
let busy = false;
let generation = 0;
let floorButtons = new Map();
let zoneButtons = new Map();
let seatButtons = new Map();
let renderedFloor;
let renderedZone;
let renderedAssignments;

function node(tag, text) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  return element;
}

function button(label, action) {
  const element = node("button", label);
  element.type = "button";
  element.addEventListener("click", action);
  return element;
}

function selectionButton(label, action) {
  const control = button(label, action);
  const stats = node("span");
  control.append(stats);
  return { control, stats };
}

function notify(message, error = false) {
  $("notice").textContent = message;
  $("notice").classList.toggle("error", error);
}

function renderControls() {
  for (const button of times) {
    button.disabled = busy;
    button.setAttribute("aria-pressed", state.snapshot.minute === Number(button.dataset.minute));
  }
  const closed = state.snapshot.minute >= state.snapshot.end;
  $("play").textContent = state.playing ? "暂停" : "播放";
  for (const id of ["play", "step", "assign-group"]) $(id).disabled = busy || closed;
  for (const id of ["reset", "speed"]) $(id).disabled = busy;
  $("speed").value = state.speed;
  $("progress").max = state.snapshot.end - state.snapshot.start;
  $("progress").value = state.snapshot.minute - state.snapshot.start;
}

function renderFloors(snapshot) {
  for (const floor of snapshot.floors) {
    if (!floorButtons.has(floor.floor)) {
      const item = selectionButton(`${floor.floor}F ${floor.name}`, () => {
        floorNumber = floor.floor;
        zoneCode = undefined;
        selectedSeat = undefined;
        render();
      });
      floorButtons.set(floor.floor, item);
      $("floors").append(item.control);
    }
    const { control, stats } = floorButtons.get(floor.floor);
    control.setAttribute("aria-pressed", floorNumber === floor.floor);
    stats.textContent = `在座 ${floor.occupied} · 空闲 ${floor.available} / ${floor.capacity}`;
  }
}

function renderZones(floor) {
  if (renderedFloor !== floor.floor) {
    renderedFloor = floor.floor;
    zoneButtons = new Map();
    $("zones").replaceChildren();
    for (const zone of floor.zones) {
      const item = selectionButton(zone.name, () => {
        zoneCode = zone.code;
        selectedSeat = undefined;
        render();
      });
      zoneButtons.set(zone.code, item);
      $("zones").append(item.control);
    }
  }
  for (const zone of floor.zones) {
    const { control, stats } = zoneButtons.get(zone.code);
    control.setAttribute("aria-pressed", zone.code === zoneCode);
    stats.textContent = `在座 ${zone.occupied} · 已分配 ${zone.assigned} · 空闲 ${zone.available}`;
  }
}

function renderSeats(floor, zone) {
  const map = $("seat-map");
  const view = `${floor.floor}-${zone.code}`;
  if (renderedZone !== view) {
    renderedZone = view;
    seatButtons = new Map();
    map.style.setProperty("--cols", zone.columns);
    map.replaceChildren();
    for (const seat of zone.seats) {
      const control = button(seat.seat_id.split("-")[1], () => {
        selectedSeat = seat.seat_id;
        renderSeats(floor, state.snapshot.floors.find((item) => item.floor === floorNumber)
          .zones.find((item) => item.code === zoneCode));
      });
      control.className = "seat";
      control.dataset.seat = seat.seat_id;
      seatButtons.set(seat.seat_id, control);
      map.append(control);
    }
    map.scrollTop = 0;
    if (selectedSeat) seatButtons.get(selectedSeat)?.scrollIntoView({block: "nearest", inline: "nearest"});
  }
  $("zone-title").textContent = `${floor.floor}F · ${zone.name}`;
  $("zone-summary").textContent = `在座 ${zone.occupied} · 已分配 ${zone.assigned} · 空闲 ${zone.available} / ${zone.capacity}`;
  for (const seat of zone.seats) {
    const control = seatButtons.get(seat.seat_id);
    const feature = $("feature").value;
    const matches = feature === "no_power" ? !seat.power : seat[feature];
    control.classList.toggle("match", Boolean(feature && matches && seat.status === "available"));
    control.classList.toggle("aisle-edge", seat.column === Math.floor(zone.columns / 2));
    const label = `${seat.seat_id} · ${statusNames[seat.status]} · ${attributes(seat)}`;
    if (control.dataset.status !== seat.status) {
      control.dataset.status = seat.status;
      control.setAttribute("aria-label", label);
      control.title = label;
    }
    control.setAttribute("aria-pressed", seat.seat_id === selectedSeat);
  }
  const active = zone.seats.find((seat) => seat.seat_id === selectedSeat);
  const guides = Object.entries(shelves).filter(([name])=>name.startsWith(floor.floor+"F-"+zone.code+"-"));
  $("shelf-guide").hidden = !guides.length;
  $("shelf-guide").textContent = "模拟书架 · " + guides.map(([name,[row,col]])=>{
    const distance = active ? "（距所选座位 "+(Math.abs(row-active.row)+Math.abs(col-active.column))+" 格）" : "";
    return name+" 在第 "+row+" 排第 "+col+" 席旁"+distance;
  }).join("　");
  $("seat-detail").textContent = active
    ? `${active.seat_id} · 第 ${active.row} 排第 ${active.column} 席 · ${statusNames[active.status]} · ${attributes(active)}`
    : "点击座位可查看编号和状态。";
  $("assign-seat").disabled = busy || active?.status !== "available" || state.snapshot.minute >= state.snapshot.end;
}

function renderAssignments(items) {
  const key = items.map((item) => `${item.assignment_id}:${item.status}`).join(",");
  if (key !== renderedAssignments) {
    renderedAssignments = key;
    $("assignments").replaceChildren();
    for (const item of items) {
      const li = node("li");
      const details = node("div");
      details.append(node("small", item.student ? item.student + " · 在座" : statusNames[item.status]), node("span", item.seat_ids.join("、")));
      li.append(details);
      if (item.student) {
        $("assignments").append(li);
        continue;
      }
      const payload = { assignment_id: item.assignment_id };
      if (item.status === "assigned") li.append(button("签到", () => act("check_in", payload, "已模拟签到。")));
      li.append(button("释放", () => act("release", payload, "已释放这组座位。")));
      $("assignments").append(li);
    }
  }
  for (const control of $("assignments").querySelectorAll("button")) control.disabled = busy;
}

function renderChart() {
  if (!state) return;
  const { snapshot } = state;
  const canvas = $("chart");
  const { width, height } = canvas.getBoundingClientRect();
  if (!width || !height) return;
  const dpi = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * dpi);
  canvas.height = Math.round(height * dpi);
  const ctx = canvas.getContext("2d");
  ctx.scale(dpi, dpi);
  const left = 42, top = 14, right = width - 12, bottom = height - 23;
  const x = (minute) => left + (right - left) * (minute - snapshot.start) / (snapshot.end - snapshot.start);
  const y = (occupied) => bottom - (bottom - top) * occupied / snapshot.capacity;
  ctx.fillStyle = "#fbf0d9";
  for (const [start, end] of [[690, 790], [1040, 1150]]) ctx.fillRect(x(start), top, x(end) - x(start), bottom - top);
  ctx.font = "10px ui-monospace, monospace";
  ctx.fillStyle = "#536862";
  ctx.strokeStyle = "#dce5df";
  for (const level of [0, 500, 1000, 1500]) {
    ctx.beginPath();
    ctx.moveTo(left, y(level));
    ctx.lineTo(right, y(level));
    ctx.stroke();
    ctx.fillText(number.format(level), 4, y(level) + 3);
  }
  for (const tick of [480, 600, 720, 840, 960, 1080, 1200, 1320]) {
    if (width < 435 && tick % 240 !== 0 && tick !== 1320) continue;
    ctx.fillText(time(tick), Math.min(x(tick) - 12, width - 33), height - 6);
  }
  ctx.strokeStyle = "#237360";
  ctx.lineWidth = 2.3;
  ctx.lineJoin = "round";
  ctx.beginPath();
  snapshot.history.forEach(({ minute, occupied }, index) => {
    if (index) ctx.lineTo(x(minute), y(occupied));
    else ctx.moveTo(x(minute), y(occupied));
  });
  ctx.stroke();
  const last = snapshot.history.at(-1);
  ctx.beginPath();
  ctx.arc(x(last.minute), y(last.occupied), 3.5, 0, 2 * Math.PI);
  ctx.fillStyle = "#237360";
  ctx.fill();
}

function render() {
  if (!state) return;
  const snapshot = state.snapshot;
  renderControls();
  $("time").textContent = time(snapshot.minute);
  $("phase").textContent = snapshot.phase;
  for (const metric of ["capacity", "available", "assigned", "occupied"]) {
    $(metric).textContent = number.format(snapshot[metric]);
  }
  const last = snapshot.history.at(-1);
  $("tick-count").textContent = `已模拟 ${snapshot.history.length - 1} 步`;
  $("arrivals").textContent = last.in;
  $("departures").textContent = last.out;
  $("moves").textContent = last.moves;
  const floor = snapshot.floors.find((item) => item.floor === floorNumber);
  const zone = floor.zones.find((item) => item.code === zoneCode) || floor.zones[0];
  zoneCode = zone.code;
  if (directory) {
    const info = $("directions");
    info.hidden = false;
    info.textContent = Object.entries(directory).filter(([name,levels])=>levels[floorNumber])
      .map(([name,levels])=>name + " · " + levels[floorNumber]).join("　 /　");
  }
  renderFloors(snapshot);
  renderZones(floor);
  renderSeats(floor, zone);
  renderAssignments(snapshot.assignments);
  renderChart();
}

async function readResponse(response) {
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.message || "模拟服务请求失败。");
  return payload;
}

async function act(action, body = {}, message = "") {
  if (!state || busy) return;
  if (action === "assign" && integrated) {
    body.student = student;
    body.token = localStorage.getItem("visit-" + student);
  }
  if (action === "reset" && !confirm("重置会清空当天所有入馆和座位记录，确定继续？")) return;
  busy = true;
  generation += 1;
  render();
  try {
    state = await readResponse(await fetch(`/api/${action}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    }));
    if (state.assignment) {
      selectedSeat = state.assignment.seat_ids[0];
      const [floor, zone] = selectedSeat.match(/^(\d+)F-([A-Z])/).slice(1);
      floorNumber = Number(floor);
      zoneCode = zone;
      message = `已分配 ${state.assignment.seat_ids.join("、")}${state.assignment.adjacent ? "" : "（同区非相邻）"}。`;
    }
    notify(message);
  } catch (error) {
    notify(error.message, true);
  } finally {
    busy = false;
    render();
  }
}

async function poll() {
  if (!busy) {
    const version = generation;
    try {
      const payload = await readResponse(await fetch("/api/state"));
      if (generation === version && !busy) {
        state = payload;
        render();
      }
    } catch {
      if (!state) notify("未连接到模拟服务，正在重试。", true);
    }
  }
  window.setTimeout(poll, state?.playing ? 350 : 1000);
}

$("play").addEventListener("click", () => act("playback", { playing: !state.playing, speed: state.speed }));
$("speed").addEventListener("change", (event) => {
  act("playback", { playing: state.playing, speed: Number(event.target.value) });
});
$("step").addEventListener("click", () => act("step"));
$("reset").addEventListener("click", () => act("reset", {}, "已恢复到当天 08:00。"));
$("assign-seat").addEventListener("click", () => act("assign", { seat_id: selectedSeat }));
$("assign-form").addEventListener("submit", (event) => {
  event.preventDefault();
  act("assign", { count: $("people").valueAsNumber, floor: floorNumber, zone: $("same-zone").checked ? zoneCode : null });
});
new ResizeObserver(renderChart).observe($("chart"));
poll();
