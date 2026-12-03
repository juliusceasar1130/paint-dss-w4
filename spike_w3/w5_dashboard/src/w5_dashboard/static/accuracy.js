import {clock, count, element, get, kindName, notice, pct, selectOptions, sourceName, statusName} from "./api.js";

const run = document.querySelector("#run");
const start = document.querySelector("#start");
const end = document.querySelector("#end");
const kind = document.querySelector("#kind");
const sort = document.querySelector("#sort");
const query = new URLSearchParams(location.search);
let runs;
let current;
let sequence = 0;

function reasonsText(reasons) {
  return Object.entries(reasons).map(([reason, n]) => `${statusName[reason] || reason} ${n}`).join(" · ");
}

function renderSummary(summary) {
  document.querySelector("#summary").replaceChildren(...["5", "8"].map(hour => {
    const stat = summary[hour];
    const card = element("article", null, "card");
    card.append(
      element("h2", hour === "5" ? "5h · G2 验收" : "8h · 精度观察"),
      element("p", stat.scored ? pct(stat.hits / stat.scored) : "无可评班次", "count"),
      element("p", `命中 ${stat.hits} / ${stat.scored} 班${hour === "8" ? "（±10%）" : ""}`, "muted"),
      element("p", reasonsText(stat.excluded), "meta"),
    );
    const metrics = element("dl", null, "metrics");
    for (const [label, median, hits] of [
      ["计划量锚", stat.plan_median, stat.plan_hits], ["老方法", stat.legacy_median, stat.legacy_hits],
    ]) {
      const metric = element("div");
      metric.append(element("dt", `${label} · 配对绝对误差中位数`),
        element("dd", stat.paired ? `${pct(median)} · 命中 ${hits} / ${stat.paired}` : "—"));
      metrics.append(metric);
    }
    card.append(metrics, element("p", `配对 ${stat.paired} 班${Object.keys(stat.pair_excluded).length ? ` · ${reasonsText(stat.pair_excluded)}` : ""}`, "meta"));
    return card;
  }));
}

function details(entry, hour, verified) {
  const cell = element("td");
  const status = entry.status === "scored"
    ? (entry.hit ? (hour === "5" ? "PASS" : "命中") : (hour === "5" ? "FAIL" : "超出 ±10%"))
    : statusName[entry.status] || entry.status;
  const signed = entry.error == null ? "—" : `${entry.error > 0 ? "+" : ""}${pct(entry.error)}`;
  cell.append(element("strong", status, entry.status === "scored" ? (entry.hit ? "ok" : "danger") : "muted"),
    element("small", `取帧 ${clock(entry.frame_at)}${entry.expected_at ? ` · 锚点 ${clock(entry.expected_at)}` : ""}`),
    element("div", `主预测 ${count(entry.prediction)} 台 · 误差 ${count(entry.error_units)} 台（${signed}）`),
    element("small", `${sourceName[entry.source] || "主方法未确认"} · ${verified ? "老方法" : "逐车影子"} ${count(entry.shadow)} 台${entry.shadow_error == null ? "" : ` · 误差 ${pct(entry.shadow_error)}`}`));
  return cell;
}

function renderRows() {
  if (!current) return;
  const rows = [...current.rows];
  rows.sort((a, b) => {
    const key = sort.value;
    if (key !== "date") {
      const rank = row => row.anchors[key].error == null ? -1 : Math.abs(row.anchors[key].error);
      return rank(b) - rank(a);
    }
    return b.production_date.localeCompare(a.production_date);
  });
  const rendered = rows.map(row => {
    const tr = element("tr");
    const link = element("a", `${row.production_date} · ${kindName[row.kind]}`);
    link.href = `./?${new URLSearchParams({run: run.value, production_date: row.production_date, kind: row.kind})}`;
    const day = element("td");
    day.append(link);
    tr.append(day, element("td", row.actual == null ? "待收账" : `${count(row.actual)} 台`),
      details(row.anchors["5"], "5", current.shadow_is_legacy), details(row.anchors["8"], "8", current.shadow_is_legacy));
    return tr;
  });
  if (!rendered.length) {
    const row = element("tr");
    const empty = element("td", "所选范围暂无已结束班次");
    empty.colSpan = 4;
    row.append(empty);
    rendered.push(row);
  }
  document.querySelector("#rows").replaceChildren(...rendered);
}

function defaults() {
  const item = runs.find(item => item.id === run.value);
  const today = new Intl.DateTimeFormat("sv-SE", {timeZone: "Asia/Shanghai"}).format(new Date());
  end.value = item.dates[0] || today;
  const previous = new Date(`${end.value}T00:00:00Z`);
  previous.setUTCDate(previous.getUTCDate() - 13);
  start.value = previous.toISOString().slice(0, 10);
}

async function update() {
  const id = ++sequence;
  try {
    const data = await get("accuracy", {run: run.value, start: start.value, end: end.value, kind: kind.value});
    if (id !== sequence) return;
    current = data;
    notice([data.snapshot_issue && "快照读取异常", data.acceptance_issue && "收账文件暂不可用"].filter(Boolean).join(" · "));
    renderSummary(current.summary);
    renderRows();
  } catch (error) {
    if (id !== sequence) return;
    current = null;
    document.querySelector("#summary").replaceChildren();
    document.querySelector("#rows").replaceChildren();
    notice(error.message);
  }
}

document.querySelector("#filters").addEventListener("submit", event => { event.preventDefault(); update(); });
run.addEventListener("change", () => { defaults(); update(); });
sort.addEventListener("change", renderRows);
try {
  ({runs} = await get("runs"));
  selectOptions(run, runs.map(item => [item.id, item.label]), query.get("run"));
  defaults();
  await update();
} catch (error) {
  notice(error.message);
}
