import {fmtStamp, request} from "./shared.js?v=20261206-robot-state";

function timeSeconds(time) {
  const [hours, minutes, seconds = 0] = time.split(":").map(Number);
  return hours * 3600 + minutes * 60 + seconds;
}

function clockLabel(seconds) {
  const hour = String(Math.floor(seconds / 3600)).padStart(2, "0");
  const minute = String(Math.floor(seconds / 60) % 60).padStart(2, "0");
  const remainder = seconds % 60;
  return remainder ? `${hour}:${minute}:${String(remainder).padStart(2, "0")}` : `${hour}:${minute}`;
}

function earlyReferenceText(rules) {
  const morning = timeSeconds(rules.early_day_start);
  const standard = timeSeconds(rules.day_start);
  if (morning === standard) return `日班固定用 ${clockLabel(standard)} 作为参考。`;

  const start = Math.max(timeSeconds(rules.middle_end), morning - rules.early_lookback_minutes * 60);
  const latestStart = (morning + standard) / 2;
  const finish = Math.max(standard, morning + rules.early_min_after_minutes * 60);
  const countEnd = morning + rules.early_after_check_minutes * 60;
  return `确认批次在 ${clockLabel(start)} 至 ${clockLabel(latestStart)} 前开始，持续到 ${clockLabel(finish)} 或以后，`
    + `且 ${clockLabel(morning)} 至 ${clockLabel(countEnd)} 前至少有 ${rules.early_min_bodies} 台不同车身完工，`
    + `该线当日参考改为 ${clockLabel(morning)}。`;
}

const notice = document.querySelector("#rules-notice");
try {
  const {parameters, source, snapshot_at, rule_version} = await request("/api/w6/rules");
  const values = {...parameters};
  values.live_stop_minutes ??= parameters.batch_gap_minutes;
  for (const key of ["day_start", "middle_start", "middle_end"]) {
    values[key] = clockLabel(timeSeconds(parameters[key]));
  }
  values.standard_duration = `${parameters.standard_min_seconds}–${parameters.max_duration_seconds} 秒`;
  values.roof_duration = `${parameters.roof_min_seconds}–${parameters.max_duration_seconds} 秒`;
  document.querySelectorAll("[data-rule]").forEach((node) => {
    node.textContent = values[node.dataset.rule];
  });
  document.querySelector("#early-reference-rule").textContent = earlyReferenceText(parameters);
  document.querySelector("#rule-version").textContent = `规则版本 ${rule_version}`;
  notice.textContent = source === "collector_snapshot"
    ? `参数来自 ${fmtStamp(snapshot_at)} 的采集快照 · 历史班次请对照该班修订与规则版本`
    : "当前显示 Web 服务配置。暂无快照参数记录，历史班次请对照该班修订与规则版本。";
  document.querySelector("#rules-content").hidden = false;
} catch {
  notice.textContent = "计算参数读取失败，请刷新页面重试。";
}
