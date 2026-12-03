import {clock, count, element, get, kindName, notice, pct, selectOptions, sourceName, statusName} from "./api.js";
import {bindTrend} from "./trend.js";

const filter = new URLSearchParams(location.search);
const runInput = document.querySelector("#run");
const dateInput = document.querySelector("#day");
const tabs = [...document.querySelectorAll("[data-kind]")];
let selection = filter.get("at");
let requestedKind = filter.get("kind");
let latestOverview;
let sequence = 0;
let pollSeconds = 30;
let live;
let commits = 0;

function showCards(data, selected) {
  const label = data.shadow_is_legacy ? "逐车投影 · 老方法" : "逐车投影 · 影子参考";
  const cards = data.rows.map(row => {
    const name = kindName[row.kind];
    const active = row.kind === data.active_kind;
    const card = element("article", null, active ? "card active" : "card");
    const heading = element("div", null, "card-title");
    const status = row.guard === "STALE" ? "数据冻结" : statusName[row.status];
    heading.append(element("h2", name), element("span", [row.shift_type, status].filter(Boolean).join(" · "), "meta"));
    const number = element("p", count(row.final_actual ?? row.actual), "count");
    number.append(element("span", row.final_actual != null ? "台 · 班末实绩" : "台 · 已完工", "unit"));
    const metrics = element("dl", null, "metrics");
    const beforeMid = row.kind === "total" && data.active_kind === "day";
    const pairs = [["目标", count(row.target)], ["预计收班 · 计划量锚", beforeMid ? "待中班预测" : count(row.plan_anchor)],
      [label, count(row.shadow)], ["快照时刻", clock(row.at)]];
    if (row.basis != null) pairs.push(["全天计划基准", count(row.basis)]);
    if (row.derived) pairs.push(["预测来源", "日班实绩 + 中班预测"]);
    if (row.prediction != null && row.plan_anchor == null) pairs.push(["主预测", count(row.prediction)]);
    if (row.gap != null) {
      const prefix = row.gap < 0 ? "预计少" : row.gap > 0 ? "预计多" : "持平";
      pairs.push(["主预测对目标", row.gap === 0 ? prefix
        : `${prefix} ${count(Math.abs(row.gap))} 台 ${row.target > 0 ? `（${pct(row.gap / row.target)}）` : ""}`]);
    }
    for (const [key, value] of pairs) {
      const metric = element("div");
      metric.append(element("dt", key), element("dd", value));
      metrics.append(metric);
    }
    card.append(heading, number, metrics);
    return card;
  });
  document.querySelector("#overview").replaceChildren(...cards);
  const mode = selected || data.historical ? "历史回看" : "实时";
  document.querySelector("#context").textContent = [
    mode, data.production_date, data.active_kind ? kindName[data.active_kind] : "无活跃班",
    !data.active_kind && data.next_shift ? `下一班 ${kindName[data.next_shift.kind]} ${data.next_shift.attr_hm}` : "",
    `快照 ${clock(data.frame_at)}`, `源数据截至 ${clock(data.source_at)}`, statusName[data.guard],
  ].filter(Boolean).join(" · ");
}

const chart = bindTrend(document.querySelector("#actual-chart"), document.querySelector("#prediction-chart"),
  async (point, commit) => {
    const detail = document.querySelector("#frame-detail");
    detail.textContent = point ? [
      clock(point.at), statusName[point.guard], sourceName[point.source],
      `已完工 ${count(point.actual)} 台`, `计划量锚 ${count(point.plan_anchor)} 台`,
      `逐车投影 ${count(point.shadow)} 台`, `目标 ${count(point.target)} 台`,
    ].filter(Boolean).join(" · ") : "该范围暂无快照";
    if (!commit || !point || !latestOverview) return;
    selection = point.at;
    const view = sequence;
    const commitId = ++commits;
    try {
      const data = await get("overview", {run: runInput.value, production_date: latestOverview.production_date, at: selection});
      if (view === sequence && commitId === commits) showCards(data, true);
    } catch (error) {
      if (view === sequence && commitId === commits) notice(error.message);
    }
  });

function showTrend(data) {
  chart.update(data, selection);
  document.querySelector("#anchors").replaceChildren(...data.anchors.map(anchor => {
    const state = statusName[anchor.status] || anchor.status;
    const caption = `${kindName[anchor.kind]} ${anchor.hour}h · ${clock(anchor.frame_at || anchor.expected_at)}`;
    const button = element("button", anchor.frame_at && !["stale", "actual_zero"].includes(anchor.status)
      ? caption : `${caption} · ${state}`);
    button.type = "button";
    button.disabled = !anchor.frame_at;
    button.addEventListener("click", () => chart.selectTime(anchor.frame_at));
    return button;
  }));
  document.querySelector("#events").replaceChildren(...(data.events.length
    ? data.events.map(event => {
      const alert = event.alert;
      const text = alert
        ? [alert.scope === "day_total" ? "全天" : "班次", {red: "红色告警", yellow: "黄色告警", green: "恢复正常"}[alert.level],
            alert.gap_n == null ? "" : `预计缺口 ${count(alert.gap_n)} 台`].filter(Boolean).join(" · ")
        : statusName[event.text] || event.text;
      return element("li", `${clock(event.at)} · ${text}`);
    })
    : [element("li", "该范围暂无事件")]));
}

async function refresh() {
  const refreshId = ++sequence;
  try {
    const data = await get("runs");
    if (refreshId !== sequence) return;
    pollSeconds = data.poll_seconds;
    selectOptions(runInput, data.runs.map(run => [run.id, run.label]), runInput.value || filter.get("run"));
    live = data.runs.find(run => run.id === runInput.value);
    const date = dateInput.value || filter.get("production_date");
    selectOptions(dateInput, [["", "最新生产日"], ...live.dates.map(day => [day, day])], date);
    const overview = await get("overview", {run: live.id, production_date: dateInput.value});
    if (refreshId !== sequence) return;
    latestOverview = overview;
    const kind = Object.hasOwn(kindName, requestedKind) ? requestedKind : overview.active_kind || "total";
    for (const tab of tabs) tab.setAttribute("aria-pressed", String(tab.dataset.kind === kind));
    document.querySelector("#trend-title").textContent = kind === "total" ? "全天趋势" : `${kindName[kind]}趋势`;
    const warnings = [];
    if (overview.snapshot_issue) warnings.push(`快照读取异常 · 最近成功 ${clock(overview.last_success_at)}`);
    if (overview.stopped) warnings.push("快照未更新");
    if (overview.guard === "STALE") warnings.push(`源数据冻结，缺口评级暂停 · 上次有效快照 ${clock(overview.last_valid_at)}`);
    if (overview.acceptance_issue) warnings.push("收账文件暂不可用");
    if (!overview.frame_at) warnings.push("该生产日暂无快照");
    notice(warnings.join(" · "));
    showCards(overview, false);
    const response = await get("trend", {run: live.id, production_date: overview.production_date, kind});
    if (refreshId !== sequence) return;
    showTrend(response);
    if (selection) chart.selectTime(selection);
  } catch (error) {
    if (refreshId === sequence) notice(error.message);
  }
}

for (const button of tabs) button.addEventListener("click", () => {
  requestedKind = button.dataset.kind;
  selection = null;
  refresh();
});
for (const input of [runInput, dateInput]) input.addEventListener("change", () => {
  if (input === runInput) dateInput.value = "";
  filter.delete("run");
  filter.delete("production_date");
  selection = requestedKind = null;
  refresh();
});
document.querySelector("#filters").addEventListener("submit", event => event.preventDefault());
document.querySelector("#increment").addEventListener("change", event => chart.showIncrement(event.target.checked));

async function poll() {
  if (!live || live.mode === "live") await refresh();
  window.setTimeout(poll, pollSeconds * 1000);
}
poll();
