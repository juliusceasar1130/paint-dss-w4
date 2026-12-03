const API = new URL("./api/v1/", document.baseURI);
const factoryTime = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
export const kindName = {day: "日班", mid: "中班", total: "全天合计"};
export const statusName = {
  NORMAL: "数据正常", STALE: "数据冻结", RECOVERY: "数据恢复中",
  observed: "已出帧", final: "已收账", pending_settlement: "待收账",
  unavailable: "暂无数据", not_started: "待开班", not_due: "未到锚点",
  waiting: "等待出帧", anchor_missing: "锚点缺帧", shift_unknown: "班型待核",
  stale: "锚点冻结", actual_zero: "实绩为零", prediction_missing: "预测缺失",
  scored: "可评", gated: "已验收", shadow_unavailable: "影子预测缺失或未对齐",
  plan_anchor_unavailable: "计划量锚缺失", shadow_config_unverified: "影子配置待核",
};
export const sourceName = {plan_anchor: "计划量锚", plan_anchor_gated: "计划量锚 · 已门控"};
export const count = value => value == null ? "—" : Math.round(value).toLocaleString("zh-CN");
export const pct = value => value == null ? "—" : `${(value * 100).toFixed(1)}%`;
export const clock = value => value != null ? factoryTime.format(new Date(value)) : "—";

export function element(tag, value, className) {
  const result = document.createElement(tag);
  if (value != null) result.textContent = value;
  if (className) result.className = className;
  return result;
}

export async function get(path, params = {}) {
  const url = new URL(path, API);
  for (const [key, value] of Object.entries(params)) {
    if (value !== "" && value != null) url.searchParams.set(key, value);
  }
  const response = await fetch(url, {cache: "no-store"});
  if (!response.ok) {
    const message = {404: "找不到该运行批次", 422: "查询参数无效", 503: "快照目录暂不可读"};
    throw new Error(message[response.status] || "暂时无法读取看板数据");
  }
  return response.json();
}

export function selectOptions(select, entries, chosen) {
  select.replaceChildren(...entries.map(([value, title]) => new Option(title, value)));
  if (entries.some(([value]) => value === chosen)) select.value = chosen;
}

export function notice(text) {
  const box = document.querySelector("#notice");
  box.textContent = text;
  box.hidden = !text;
}
