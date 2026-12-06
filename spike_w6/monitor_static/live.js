import {confirmedCount, duration, element, fmtStamp, lineName, reasonText, renderDetail, request, shiftName, shiftStatusBadge, statusBadge} from "./shared.js?v=20261206-robot-state";

const cards = document.querySelector("#line-cards");
const panel = document.querySelector("#live-detail");
const collector = document.querySelector("#collector-health");
const lastRefresh = document.querySelector("#last-refresh");
const notice = document.querySelector("#live-notice");
let selectedLine = 1;
let snapshot = null;
let connected = true;
let intervalSeconds = 15;

function lineCard(line) {
  const summary = line.shift_summary;
  const card = element("button", "line-card");
  card.type = "button";
  card.dataset.line = line.line;
  card.setAttribute("aria-pressed", String(line.line === selectedLine));
  card.setAttribute("aria-controls", panel.id);
  card.addEventListener("click", () => {
    selectedLine = line.line;
    renderCards();
  });

  const head = element("span", "line-head");
  head.append(element("strong", null, lineName(line.line)), statusBadge(connected ? line.production_status : "PROVISIONAL"));
  const note = element("span", "meta line-note", `当前喷涂 · ${reasonText(connected ? line.reason : "CONNECTION_LOST")}`);
  const caption = element("span", "line-caption");
  caption.append(element("span", "meta", line.shift.kind === "between" ? "班间" : "本班实况"));
  if (line.shift.kind !== "between") {
    const mark = shiftStatusBadge(summary);
    mark.classList.add("small");
    caption.append(mark);
  }
  const count = element("span", "line-count");
  const {number, suffix} = confirmedCount(summary, !connected);
  count.append(number);
  if (suffix) count.append(element("small", null, suffix));
  const body = element("span", "line-main");
  body.append(caption, count, element("span", "meta", shiftName(line.shift)));
  const times = element("span", "line-times meta");
  const age = Number.isFinite(line.last_confirmed_completion_age_seconds)
    ? ` · 距今 ${duration(line.last_confirmed_completion_age_seconds)}` : "";
  times.append(element("span", null, `末次确认完工 ${fmtStamp(line.last_confirmed_completion_at)}${age}`),
    element("br"), element("span", null, `机器人同步 ${fmtStamp(line.last_sync_at)}`));
  const trusted = line.last_trusted;
  if ((!connected || line.production_status === "PROVISIONAL") && trusted) {
    times.append(element("br"), element("span", null, `上次可信状态 ${trusted.production_status === "PRODUCTION" ? "近期有喷涂" : "停喷"} · ${fmtStamp(trusted.as_of)}`));
  }
  card.append(head, note, body, times);
  return card;
}

function renderCards() {
  const focused = document.activeElement?.dataset.line;
  cards.replaceChildren(...snapshot.lines.map(lineCard));
  if (focused) cards.querySelector(`[data-line="${focused}"]`)?.focus({preventScroll: true});
  const line = snapshot.lines.find(({line: number}) => number === selectedLine);
  renderDetail(panel, line.shift_summary, !connected);
}

function updateHealth(label, style, explanation = "") {
  collector.textContent = label;
  collector.className = `status ${style}`;
  notice.textContent = explanation;
  notice.hidden = !explanation;
}

async function poll() {
  try {
    snapshot = await request("/api/w6/live");
    intervalSeconds = snapshot.poll_interval_seconds;
    connected = true;
    if (snapshot.collector_status === "STALE") {
      updateHealth("采集停更", "pending", "页面保留最后发布的班次实况。当前喷涂证据不足。");
    } else if (snapshot.source_read_ok === false) {
      updateHealth("读库失败", "pending", "机器人数据读取失败。页面保留已确认的班次产量。");
    } else if (snapshot.collector_status === "WAITING") {
      updateHealth("等待采集", "quiet");
    } else {
      updateHealth("采集在线", "active");
    }
    lastRefresh.textContent = snapshot.as_of ? `最近采集 ${fmtStamp(snapshot.as_of)} · 北京时间` : "等待首个采集结果";
    renderCards();
  } catch {
    connected = false;
    updateHealth("连接中断", "pending", "实时接口暂时不可用。页面会继续重试。");
    if (snapshot) renderCards();
  }
  setTimeout(poll, intervalSeconds * 1000);
}

poll();
