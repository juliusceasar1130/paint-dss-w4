import {clock} from "./api.js";

const series = {
  actual: {color: "#067568", dash: [], stepped: true},
  increment: {color: "#067568", dash: []},
  target: {color: "#526784", dash: [2, 4]},
  plan_anchor: {color: "#155db1", dash: []},
  shadow: {color: "#067568", dash: [7, 4]},
};

export function bindTrend(actualCanvas, predictionCanvas, onSelect) {
  const canvases = [actualCanvas, predictionCanvas];
  let points = [];
  let anchors = [];
  let selection = -1;
  let increment = false;
  let bounds = [0, 1];

  function draw(canvas, keys) {
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = width * ratio;
    canvas.height = height * ratio;
    const ctx = canvas.getContext("2d");
    ctx.scale(ratio, ratio);
    const left = 48, right = width - 15, top = 12, bottom = height - 26;
    const x = at => left + (Date.parse(at) - bounds[0]) / (bounds[1] - bounds[0]) * (right - left);
    const maximum = Math.max(1, ...points.flatMap(point => keys.map(key => point[key] ?? 0)));
    const step = Math.max(1, Math.ceil(maximum / 4 / 10) * 10);
    const y = value => bottom - value / (step * 4) * (bottom - top);
    ctx.font = '12px "Microsoft YaHei UI", sans-serif';
    ctx.fillStyle = "#465971";
    if (!points.some(point => keys.some(key => point[key] != null))) {
      ctx.fillText("此范围暂无数据", left, 35);
      return;
    }

    const tickCount = width < 480 ? 2 : 4;
    for (let i = 0; i <= 4; i++) {
      const heightAt = y(i * step);
      ctx.strokeStyle = "#dfe7ef";
      ctx.beginPath();
      ctx.moveTo(left, heightAt);
      ctx.lineTo(right, heightAt);
      ctx.stroke();
      ctx.fillText(String(i * step), 5, heightAt + 4);
    }
    ctx.textAlign = "center";
    for (let i = 0; i <= tickCount; i++) {
      const instant = bounds[0] + (bounds[1] - bounds[0]) * i / tickCount;
      const position = left + (right - left) * i / tickCount;
      ctx.fillText(clock(instant).slice(-5), position - (i === tickCount ? 6 : 0), height - 6);
    }
    ctx.save();
    ctx.beginPath();
    ctx.rect(left, top, right - left, bottom - top + 2);
    ctx.clip();
    points.forEach((point, index) => {
      if (point.guard !== "STALE") return;
      const next = points[index + 1];
      const stop = next && Date.parse(next.at) - Date.parse(point.at) <= 360000
        ? x(next.at) : x(new Date(Date.parse(point.at) + 300000));
      ctx.fillStyle = "#e3e8ef";
      ctx.fillRect(x(point.at), top, Math.max(2, stop - x(point.at)), bottom - top);
    });
    for (const anchor of anchors) {
      if (!anchor.expected_at) continue;
      const position = x(anchor.expected_at);
      ctx.strokeStyle = "#875b21";
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(position, top);
      ctx.lineTo(position, bottom);
      ctx.stroke();
      ctx.fillStyle = "#68440e";
      ctx.fillText(`${anchor.hour}h`, Math.min(position + 12, right - 10), top + 12);
    }
    for (const key of keys) {
      const style = series[key];
      ctx.strokeStyle = style.color;
      ctx.fillStyle = style.color;
      ctx.lineWidth = 2;
      ctx.setLineDash(style.dash);
      let previous = null;
      for (const point of points) {
        if (point[key] == null) { previous = null; continue; }
        const px = x(point.at), py = y(point[key]);
        if (previous && Date.parse(point.at) - Date.parse(previous.at) <= 360000 && point.kind === previous.kind) {
          ctx.beginPath();
          ctx.moveTo(x(previous.at), y(previous[key]));
          if (style.stepped) ctx.lineTo(px, y(previous[key]));
          ctx.lineTo(px, py);
          ctx.stroke();
        } else {
          ctx.fillRect(px - 2, py - 2, 4, 4);
        }
        previous = point;
      }
    }
    if (points[selection]) {
      const position = x(points[selection].at);
      ctx.strokeStyle = "#12243b";
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(position, top);
      ctx.lineTo(position, bottom);
      ctx.stroke();
    }
    ctx.restore();
  }

  function render() {
    draw(actualCanvas, [increment ? "increment" : "actual"]);
    draw(predictionCanvas, ["target", "plan_anchor", "shadow"]);
  }

  function select(index, commit = false) {
    if (!points.length) return;
    selection = Math.min(points.length - 1, Math.max(0, index));
    render();
    onSelect(points[selection], commit);
  }

  for (const canvas of canvases) {
    canvas.addEventListener("pointermove", event => {
      if (!points.length || event.pointerType === "touch") return;
      const at = bounds[0] + (event.offsetX - 48) / Math.max(1, canvas.clientWidth - 63) * (bounds[1] - bounds[0]);
      const index = points.reduce((best, point, i) =>
        Math.abs(Date.parse(point.at) - at) < Math.abs(Date.parse(points[best].at) - at) ? i : best, 0);
      if (index !== selection) select(index);
    });
    canvas.addEventListener("click", event => {
      if (!points.length) return;
      const at = bounds[0] + (event.offsetX - 48) / Math.max(1, canvas.clientWidth - 63) * (bounds[1] - bounds[0]);
      const index = points.reduce((best, point, i) =>
        Math.abs(Date.parse(point.at) - at) < Math.abs(Date.parse(points[best].at) - at) ? i : best, 0);
      select(index, true);
    });
    canvas.addEventListener("keydown", event => {
      if (event.key === "Enter" && selection >= 0) { select(selection, true); return; }
      if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
      event.preventDefault();
      select(selection + (event.key === "ArrowLeft" ? -1 : 1));
    });
  }
  const resize = new ResizeObserver(render);
  canvases.forEach(canvas => resize.observe(canvas));
  return {
    update(data, chosen) {
      points = data.points;
      anchors = data.anchors;
      const times = points.map(point => Date.parse(point.at));
      bounds = [times[0] ?? 0, times.at(-1) ?? 0];
      if (bounds[0] === bounds[1]) bounds[1] += 300000;
      if (!points.length) { selection = -1; render(); onSelect(null, false); return; }
      const index = points.findIndex(point => point.at === chosen);
      select(index < 0 ? points.length - 1 : index);
    },
    selectTime(at) {
      const index = points.findIndex(point => point.at === at);
      if (index >= 0) select(index, true);
    },
    showIncrement(value) { increment = value; render(); },
  };
}
