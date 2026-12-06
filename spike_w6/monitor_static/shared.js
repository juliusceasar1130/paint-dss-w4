const lineNames = {1: "1 线 · MEB", 2: "2 线 · Mix", 3: "3 线"};
const shiftNames = {day: "日班", mid: "中班", between: "班间"};
const reasons = {
  CONFIRMED_BATCH: "确认喷涂批次",
  NO_ROBOT_JOBS: "观察窗口内无机器人作业",
  NO_USABLE_POSITIVE_COMPLETION: "无可用正耗漆完工",
  ISOLATED_VALID_SPRAY: "孤立喷涂作业",
  POSITIVE_COMPLETIONS_WITHOUT_BATCH: "有正耗漆完工，批次待确认",
  ROBOT_SYNC_UNKNOWN: "缺少机器人同步水位",
  ROBOT_SYNC_STALE: "机器人同步超时",
  ROBOT_READ_ERROR: "机器人数据读取失败",
  ROBOT_HISTORY_INCOMPLETE: "机器人镜像缺行，台数待核",
  COLLECTOR_STARTING: "等待首个采集结果",
  COLLECTOR_STALE: "采集停更",
  CONNECTION_LOST: "页面连接中断",
  SHIFT_IN_PROGRESS: "班中尚未确认生产",
  AWAITING_SHIFT_OBSERVATION: "班末观察期",
  SHIFT_COVERAGE_INCOMPLETE: "观测未覆盖，待补数据",
  SHIFT_ATTRIBUTION_PENDING: "跨班归属待核",
  BATCHES_ATTRIBUTED_OTHER_SHIFT: "喷涂作业已归其他班次",
  BETWEEN_SHIFTS: "班间实况",
  EARLY_START: "提前开线",
  OPENED_EARLY: "提前开线后续喷涂",
  OPENED_HERE: "本班开线",
  CROSS_SHIFT_CONTINUATION: "跨班续喷",
  PREVIOUS_BATCH_TAIL: "前班尾批",
  EARLY_ATTRIBUTION_PENDING: "提前开线待核",
  TAIL_ATTRIBUTION_PENDING: "尾批待核",
  OUTSIDE_SHIFT: "班间喷涂",
};

const timeFormat = new Intl.DateTimeFormat("zh-CN", {
  hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: "Asia/Shanghai",
});
const dateTimeFormat = new Intl.DateTimeFormat("zh-CN", {
  month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
  hourCycle: "h23", timeZone: "Asia/Shanghai",
});

export function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

export async function request(path) {
  const response = await fetch(path, {cache: "no-store", signal: AbortSignal.timeout(10000)});
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

export const lineName = (line) => lineNames[line];
export const shiftName = (shift) => `${shift.day} ${shiftNames[shift.kind]}`;
export const reasonText = (reason) => reasons[reason] ?? "证据不足";
export const fmtTime = (stamp) => stamp ? timeFormat.format(new Date(stamp)) : "—";
export const fmtStamp = (stamp) => stamp ? dateTimeFormat.format(new Date(stamp)) : "—";
export function confirmedCount(summary, disconnected = false) {
  if (summary.confirmed_bodies === null) return {number: "—", suffix: ""};
  const observed = summary.confirmed_bodies > 0 && (summary.confirmed_bodies_observed || disconnected);
  return {number: summary.confirmed_bodies.toLocaleString("zh-CN"), suffix: observed ? " 台 · 观察量" : " 台"};
}

function summaryCountText(summary, disconnected = false) {
  const {number, suffix} = confirmedCount(summary, disconnected);
  return number + suffix;
}

function dayWindowUnverified(summary) {
  return summary.shift.kind === "day" && (summary.day_reference?.reason === "REFERENCE_UNVERIFIED"
    || (!summary.coverage.observed_until && !summary.first_started_at));
}

function shiftReference(summary) {
  const reference = summary.day_reference;
  const start = reference?.start ?? fmtTime(summary.shift.start_at);
  return dayWindowUnverified(summary) ? `待验证 · 默认 ${start}` : start;
}

export function statusBadge(status, isShift = false, reason = null) {
  if (status === "PRODUCTION") return element("span", "status active", isShift ? "生产" : "近期有喷涂");
  if (status === "NON_PRODUCTION") return element("span", "status stopped", isShift ? "不生产" : "停喷");
  const label = isShift && reason === "SHIFT_IN_PROGRESS" ? "尚未确认生产" : "证据不足";
  return element("span", "status pending", label);
}

export function shiftStatusBadge(summary) {
  if (summary.reason === "SHIFT_ATTRIBUTION_PENDING" && summary.spray_in_window?.confirmed_bodies > 0) {
    return element("span", "status pending", "已喷涂 · 待归班");
  }
  return statusBadge(summary.shift_production_status, true, summary.reason);
}

export function duration(seconds) {
  const minutes = Math.floor(seconds / 60);
  if (minutes === 0 && seconds > 0) return "不足 1 分钟";
  const hours = Math.floor(minutes / 60);
  return hours ? `${hours} 小时 ${minutes % 60} 分钟` : `${minutes} 分钟`;
}

function table(headings, rows) {
  const wrapper = element("div", "table-wrap");
  const grid = element("table");
  const head = element("tr");
  headings.forEach((heading) => {
    const cell = element("th", null, heading);
    cell.scope = "col";
    head.append(cell);
  });
  const header = element("thead");
  header.append(head);
  const body = element("tbody");
  rows.forEach((cells) => {
    const row = element("tr");
    cells.forEach((value) => {
      const cell = element("td");
      cell.append(value);
      row.append(cell);
    });
    body.append(row);
  });
  grid.append(header, body);
  wrapper.append(grid);
  return wrapper;
}

const categories = {
  activity: "确认喷涂", transfer: "跨班归属", idle: "停喷", unassigned: "班间或待核", missing: "缺数",
};

function timeline(summary) {
  const segments = [
    ...summary.stops.map((span) => ["idle", span]),
    ...summary.batches.map((span) => [["EARLY_START", "PREVIOUS_BATCH_TAIL"].includes(span.reason) ? "transfer" : "activity", span]),
    ...summary.unassigned.map((span) => ["unassigned", span]),
    ...summary.coverage.gaps.map((span) => ["missing", span]),
  ];
  const start = Math.min(Date.parse(summary.shift.start_at), ...segments.map(([, span]) => Date.parse(span.start_at)));
  const end = Math.max(Date.parse(summary.shift.end_at), ...segments.map(([, span]) => Date.parse(span.end_at)));
  const position = (stamp) => (Date.parse(stamp) - start) / (end - start) * 100;
  const track = element("div", "timeline");
  track.setAttribute("aria-label", "按喷涂作业发生时刻绘制的班次时间轴");
  segments.forEach(([category, span]) => {
    const bar = element("span", category);
    const offset = position(span.start_at);
    bar.style.left = `${offset}%`;
    bar.style.width = `${position(span.end_at) - offset}%`;
    bar.title = `${categories[category]} · ${fmtStamp(span.start_at)} 至 ${fmtStamp(span.end_at)}`;
    track.append(bar);
  });
  const axis = element("div", "timeline-axis meta");
  [0, .25, .5, .75, 1].forEach((fraction) => {
    axis.append(element("span", null, fmtTime(start + fraction * (end - start))));
  });
  const legend = element("div", "legend meta");
  Object.entries(categories).forEach(([category, label]) => {
    const item = element("span");
    item.append(element("i", category), label);
    legend.append(item);
  });
  const fragment = document.createDocumentFragment();
  fragment.append(track, axis, legend);
  return fragment;
}

export const stageLabel = (stage) => ({OPEN: "班中", PREVIEW: "班末预览", PENDING: "待核或待补", FINAL: "已汇总"})[stage];

export function renderOverview(target, summaries, onSelect) {
  const rows = summaries.map((summary) => {
    const name = element("button", "text-button", lineName(summary.line));
    name.type = "button";
    name.addEventListener("click", () => onSelect(summary.line));
    return [name, shiftStatusBadge(summary),
      summaryCountText(summary), String(summary.batch_count), shiftReference(summary),
      fmtStamp(summary.first_started_at), fmtStamp(summary.last_completed_at), stageLabel(summary.summary_stage)];
  });
  target.replaceChildren(table(["面漆线", "班次结论", "确认台数", "确认批次数", "班次参考", "首台进站", "末台完工", "汇总阶段"], rows));
  target.hidden = false;
}

function batchSection(title, parts) {
  const section = element("section", "batch-list");
  section.setAttribute("aria-label", title);
  const ordered = [...parts].sort((a, b) => a.start_at.localeCompare(b.start_at));
  section.append(element("h3", null, title), table(["首台进站", "末台完工", "车身数", "归属"], ordered.map((batch) => [
    fmtStamp(batch.start_at), fmtStamp(batch.end_at), String(batch.distinct_bodies), reasonText(batch.reason),
  ])));
  return section;
}

export function renderDetail(target, summary, disconnected = false) {
  const head = element("div", "detail-head");
  head.append(element("h2", null, `${lineName(summary.line)} · ${shiftName(summary.shift)}`),
    shiftStatusBadge(summary));
  const coverage = summary.coverage.complete ? "班内覆盖完整" : "班内覆盖不完整";
  const revision = summary.revision ? ` · 修订 ${summary.revision} · ${fmtStamp(summary.computed_at)}` : "";
  const describe = [stageLabel(summary.summary_stage), coverage, reasonText(summary.reason)].join(" · ");
  const meta = element("p", "meta", describe + revision);
  const observed = summary.coverage.observed_from && summary.coverage.observed_until
    ? `${fmtStamp(summary.coverage.observed_from)} 至 ${fmtStamp(summary.coverage.observed_until)}` : "暂无观测";
  let reference = "";
  if (dayWindowUnverified(summary)) {
    reference = `默认日班窗口 ${fmtTime(summary.shift.start_at)}–${fmtTime(summary.shift.end_at)} · `;
    if (!summary.first_started_at) reference += "实际开工时间未知 · ";
  } else if (summary.shift.kind === "day") {
    reference = `日班归班参考 ${shiftReference(summary)} · `;
  }
  const coverageMeta = element("p", "meta", `${reference}覆盖起止 ${observed} · 规则版本 ${summary.rule_version}`);
  const stats = element("div", "stats");
  [
    ["归属本班", summaryCountText(summary, disconnected)],
    ["确认批次数", String(summary.batch_count)],
    ["首台进站", fmtStamp(summary.first_started_at)],
    ["末台完工", fmtStamp(summary.last_completed_at)],
    ["批次观察时长", summary.confirmed_bodies === null ? "—" : duration(summary.observed_spray_seconds)],
  ].forEach(([name, value]) => {
    const block = element("div", "stat");
    block.append(element("div", "meta", name), element("strong", null, value));
    stats.append(block);
  });
  const contents = [head, meta, coverageMeta, stats];
  const physical = summary.spray_in_window;
  if (physical?.confirmed_bodies > 0) {
    contents.push(element("p", "meta", `班窗内确认喷涂 ${physical.confirmed_bodies} 台 · ${fmtStamp(physical.first_started_at)}–${fmtStamp(physical.last_completed_at)}`));
  }
  if (summary.mirror_missing_jobs) {
    contents.push(element("p", "meta", `镜像缺失 ${summary.mirror_missing_jobs} 条已见作业 · 班次结果待复核`));
  }
  contents.push(timeline(summary));
  if (summary.batches.length) {
    contents.push(batchSection("确认喷涂批次", summary.batches));
  }
  if (summary.unassigned.length) {
    contents.push(batchSection("班间或归属待核", summary.unassigned));
  }
  if (summary.coverage.gaps.length > 0) {
    const gaps = summary.coverage.gaps.map(({start_at, end_at}) => `${fmtStamp(start_at)}–${fmtStamp(end_at)}`);
    contents.push(element("p", "meta", `缺数区间 · ${gaps.join(" · ")}`));
  }
  if (summary.coverage.observation_gaps?.length) {
    const gaps = summary.coverage.observation_gaps.map(({start_at, end_at}) => `${fmtStamp(start_at)}–${fmtStamp(end_at)}`);
    contents.push(element("p", "meta", `班末观察缺数 · ${gaps.join(" · ")}`));
  }
  target.replaceChildren(...contents);
  target.hidden = false;
}
