import {element, fmtStamp, renderDetail, renderOverview, request} from "./shared.js?v=20261206-robot-state";

const form = document.querySelector("#shift-filter");
const date = document.querySelector("#shift-date");
const kind = document.querySelector("#shift-kind");
const notice = document.querySelector("#history-notice");
const overview = document.querySelector("#shift-overview");
const panel = document.querySelector("#history-panel");
const detail = document.querySelector("#history-detail");
const line = document.querySelector("#history-line");
const revision = document.querySelector("#history-revision");
let selectedShift = null;
let listRequest = 0;
let detailRequest = 0;

function message(text = "") {
  notice.textContent = text;
  notice.hidden = !text;
}

async function loadDetail() {
  if (!selectedShift) return;
  const requestId = ++detailRequest;
  const version = revision.value;
  const query = version ? `?revision=${encodeURIComponent(version)}` : "";
  try {
    const response = await request(`/api/w6/shifts/${selectedShift.day}/${selectedShift.kind}/${line.value}${query}`);
    if (requestId !== detailRequest) return;
    const options = response.revisions.map((entry) => {
      const option = element("option", null, `修订 ${entry.revision} · ${fmtStamp(entry.computed_at)}`);
      option.value = entry.revision;
      return option;
    });
    const latest = element("option", null, "最新结果");
    latest.value = "";
    revision.replaceChildren(latest, ...options);
    revision.value = version;
    panel.hidden = false;
    renderDetail(detail, response.summary);
    message();
  } catch {
    if (requestId !== detailRequest) return;
    message("该线班次明细读取失败，请稍后重试。");
  }
}

async function loadShifts(query = "") {
  const requestId = ++listRequest;
  detailRequest += 1;
  message("正在读取班次");
  try {
    const response = await request(`/api/w6/shifts${query}`);
    if (requestId !== listRequest) return;
    selectedShift = response.shift;
    date.value = response.shift.day;
    kind.value = response.shift.kind;
    renderOverview(overview, response.lines, (number) => {
      line.value = String(number);
      revision.value = "";
      loadDetail();
    });
    revision.value = "";
    await loadDetail();
  } catch {
    if (requestId !== listRequest) return;
    message("班次汇总读取失败，请稍后重试。");
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const query = new URLSearchParams({date: date.value, shift: kind.value});
  loadShifts(`?${query}`);
});
line.addEventListener("change", () => {
  revision.value = "";
  loadDetail();
});
revision.addEventListener("change", loadDetail);

loadShifts();
