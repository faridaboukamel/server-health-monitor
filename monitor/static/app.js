// Dashboard: asks the API for fresh data every few seconds and redraws.
// All text goes in through textContent, so nothing from a monitored site can become HTML.

const REFRESH_MS = 3000;
const $ = (id) => document.getElementById(id);
let selected = null;
let minutes = 15;
const unfolded = new Map(); // incident id -> is its card open?

const STATUS = {
  up: ["Up", "good", "M4 9l3.5 3.5L14 5.5"],
  failing: ["Failing", "warning", "M9 4v6M9 13.5v.5"],
  down: ["Down", "critical", "M5 5l8 8M13 5l-8 8"],
  recovering: ["Recovering", "warning", "M9 14V4M5 8l4-4 4 4"],
  waiting: ["Waiting", "text-quiet", "M5 9h.1M9 9h.1M13 9h.1"],
  stale: ["No data", "critical", "M9 4v6M9 13.5v.5"],
};

// --- small helpers -----------------------------------------------------------

function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  node.append(...children);
  return node;
}

function svg(tag, attributes = {}, text = "") {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  node.textContent = text;
  return node;
}

function statusBadge(key) {
  const [label, color, path] = STATUS[key];
  const icon = svg("svg", { viewBox: "0 0 18 18", "aria-hidden": "true" });
  icon.append(
    svg("circle", { cx: 9, cy: 9, r: 9, fill: `var(--${color})` }),
    svg("path", {
      d: path, fill: "none", "stroke-width": 2, "stroke-linecap": "round",
      stroke: color === "warning" ? "#191919" : "#ffffff",
    }),
  );
  return el("span", { class: "status" }, icon, label);
}

const clock = (at, withDate = false) =>
  new Date(at * 1000).toLocaleString([], {
    ...(withDate ? { day: "numeric", month: "short" } : {}),
    hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
  });

const formatValue = (value, unit) =>
  unit === "%" ? `${value.toFixed(1)}%` : `${value.toFixed(unit === "days" ? 1 : 0)} ${unit}`;

async function getJson(url) {
  const reply = await fetch(url);
  if (!reply.ok) throw new Error(`${url} answered ${reply.status}`);
  return reply.json();
}

// --- monitors ----------------------------------------------------------------

function headline(monitors) {
  const stale = monitors.filter((m) => m.stale).length;
  if (stale) return `${stale} of ${monitors.length} monitors stopped reporting`;
  const down = monitors.filter((m) => ["down", "recovering"].includes(m.status));
  if (down.length === 1) return `${down[0].name} is ${down[0].status}`;
  if (down.length) return `${down.length} of ${monitors.length} monitors have an open incident`;
  if (monitors.some((m) => m.status === "failing")) return "A check is failing, not yet an incident";
  if (monitors.some((m) => m.status === "waiting")) return "Waiting for the first results";
  return `All ${monitors.length} monitors are up`;
}

function monitorRow(m) {
  const strip = el("span", { class: "strip", role: "img" });
  const failed = m.recent.filter((ok) => !ok).length;
  strip.setAttribute("aria-label", `${failed} of the last ${m.recent.length} checks failed`);
  strip.append(...m.recent.map((ok) => el("i", ok ? {} : { class: "bad" })));

  const rate = m.pass_rate_24h;
  // Round down, so 99.97% is never shown as a perfect 100%.
  const rateText = rate === null ? "–" : `${(Math.floor(rate * 10) / 10).toFixed(1)}%`;
  const button = el(
    "button",
    { type: "button", class: "monitor", "aria-pressed": m.name === selected, "data-name": m.name },
    statusBadge(m.stale ? "stale" : m.status),
    el("span", { class: "who" },
      el("span", { class: "name" }, m.name), el("span", { class: "quiet" }, m.target)),
    el("span", { class: "message" }, m.latest ? m.latest.message : "No checks yet"),
    strip,
    el("span", { class: "rate" }, rateText, el("span", { class: "quiet" }, "passed, 24 h")),
  );
  button.addEventListener("click", () => { selected = m.name; refresh(); });
  return el("li", {}, button);
}

function drawMonitors(status) {
  const summary = headline(status.monitors);
  // Only touch it on a change: screen readers announce every update to this line.
  if ($("headline").textContent !== summary) $("headline").textContent = summary;
  document.title = `${summary} · Health monitor`;
  $("updated").textContent = `Updated ${clock(status.now)}`;
  $("sample").hidden = !status.sample_data;
  const focused = document.activeElement?.dataset?.name;
  $("monitors").replaceChildren(...status.monitors.map(monitorRow));
  if (focused) $("monitors").querySelector(`[data-name="${CSS.escape(focused)}"]`)?.focus();
}

// --- chart -------------------------------------------------------------------

function niceCeiling(value) {
  const power = 10 ** Math.floor(Math.log10(value || 1));
  return [1, 2, 4, 5, 10].map((step) => step * power).find((step) => step >= value);
}

function drawChart(monitor, history) {
  const { until, bucket_seconds: bucket, points } = history;
  // A monitor that only just started gets a shorter axis instead of a mostly empty chart.
  const since = Math.min(Math.max(history.since, points[0]?.at ?? 0), until - 60);
  const measured = points.filter((p) => p.value !== null);
  const isMinimum = monitor.unit === "days";
  $("chart-title").textContent = `History: ${monitor.name}`;

  const highest = Math.max(...measured.map((p) => p.value), 0);
  const top = monitor.unit === "%" ? 100 : niceCeiling(highest * 1.1);
  const limitText = `${isMinimum ? "Minimum" : "Limit"} ${monitor.limit} ${monitor.unit}`.replace(" %", "%");
  const limitVisible = monitor.limit <= top;
  const what = { ms: "Response time", days: "Days until the certificate expires", "%": "Percent used" };
  $("chart-caption").textContent =
    `${what[monitor.unit]}. ${limitText}${limitVisible ? "" : " (above this view)"}. ` +
    "Red marks along the bottom show failed checks.";

  const chart = $("chart");
  const width = Math.max(chart.clientWidth - 32, 200);
  const height = 240;
  const area = { left: 48, right: width - 12, top: 12, bottom: height - 30 };
  const x = (at) => area.left + ((at - since) / (until - since)) * (area.right - area.left);
  const y = (value) => area.bottom - (value / top) * (area.bottom - area.top);
  const drawing = svg("svg", {
    viewBox: `0 0 ${width} ${height}`, role: "img", tabindex: 0,
    "aria-label": `${what[monitor.unit]} for ${monitor.name}. Use the arrow keys to read points.`,
  });

  for (const share of [0, 0.5, 1]) {
    const value = top * share;
    drawing.append(
      svg("line", { class: "grid", x1: area.left, x2: area.right, y1: y(value), y2: y(value) }),
      svg("text", { x: area.left - 8, y: y(value) + 4, "text-anchor": "end" }, value.toLocaleString()),
    );
  }
  for (const [share, anchor] of [[0, "start"], [0.5, "middle"], [1, "end"]]) {
    const at = since + (until - since) * share;
    drawing.append(svg("text", { x: x(at), y: height - 6, "text-anchor": anchor }, clock(at).slice(0, 5)));
  }
  if (limitVisible) {
    drawing.append(
      svg("line", { class: "limit", x1: area.left, x2: area.right, y1: y(monitor.limit), y2: y(monitor.limit) }),
      svg("text", { x: area.right, y: y(monitor.limit) - 6, "text-anchor": "end" }, limitText),
    );
  }

  // Break the line wherever there was no value, instead of drawing across the gap.
  let path = "";
  let previous = null;
  for (const point of points) {
    if (point.value !== null) {
      const joined = previous && point.at - previous.at < bucket * 3;
      path += `${joined ? "L" : "M"}${x(point.at).toFixed(1)} ${y(point.value).toFixed(1)}`;
      if (!joined) path += "h.01"; // makes a lone point visible
    }
    previous = point.value === null ? null : point;
    if (point.failed) {
      drawing.append(svg("rect", { class: "failed", x: x(point.at) - 1.5, y: area.bottom - 10, width: 3, height: 10 }));
    }
  }
  drawing.append(svg("path", { class: "value", d: path }));
  chart.replaceChildren(drawing);
  if (!points.length) chart.append(el("p", { class: "quiet" }, "No checks in this period yet."));
  else addReadout(chart, drawing, points, monitor, x, y, area);

  $("chart-table").replaceChildren(
    el("tr", {}, ...["Time", "Highest value", "Checks", "Failed"].map((t) => el("th", { scope: "col" }, t))),
    ...points.toReversed().map((p) =>
      el("tr", {}, ...[
        clock(p.at, true), p.value === null ? "no value" : formatValue(p.value, monitor.unit), p.checks, p.failed,
      ].map((text) => el("td", {}, String(text))))),
  );
}

function addReadout(chart, drawing, points, monitor, x, y, area) {
  const cursor = svg("line", { class: "cursor", y1: area.top, y2: area.bottom, visibility: "hidden" });
  const dot = svg("circle", { class: "dot", r: 5, visibility: "hidden" });
  const tooltip = el("div", { class: "tooltip", hidden: "" });
  drawing.append(cursor, dot);
  chart.append(tooltip);
  let index = points.length - 1;

  const show = (next) => {
    index = Math.min(Math.max(next, 0), points.length - 1);
    const p = points[index];
    const px = x(p.at);
    cursor.setAttribute("x1", px);
    cursor.setAttribute("x2", px);
    cursor.setAttribute("visibility", "visible");
    dot.setAttribute("visibility", p.value === null ? "hidden" : "visible");
    if (p.value !== null) { dot.setAttribute("cx", px); dot.setAttribute("cy", y(p.value)); }
    tooltip.replaceChildren(
      el("strong", {}, p.value === null ? "No value" : formatValue(p.value, monitor.unit)),
      p.failed ? `${p.failed} of ${p.checks} failed, ` : "", clock(p.at, true),
    );
    tooltip.hidden = false;
    const left = px > (area.left + area.right) / 2 ? px - tooltip.offsetWidth : px + 32;
    tooltip.style.left = `${left}px`;
  };
  const hide = () => {
    tooltip.hidden = true;
    cursor.setAttribute("visibility", "hidden");
    dot.setAttribute("visibility", "hidden");
  };

  drawing.addEventListener("pointermove", (event) => {
    const px = event.clientX - drawing.getBoundingClientRect().left;
    const distance = (p) => Math.abs(x(p.at) - px);
    show(points.reduce((best, p, i) => (distance(p) < distance(points[best]) ? i : best), 0));
  });
  drawing.addEventListener("pointerleave", hide);
  drawing.addEventListener("focus", () => show(index));
  drawing.addEventListener("blur", hide);
  drawing.addEventListener("keydown", (event) => {
    if (event.key === "ArrowLeft") show(index - 1);
    if (event.key === "ArrowRight") show(index + 1);
  });
}

// --- incidents ---------------------------------------------------------------

function timeline(incident) {
  const events = [
    { at: incident.started_at, text: `First failed check: ${incident.cause}` },
    ...incident.notes,
    ...incident.alerts.map((a) => ({
      at: a.at,
      text: `${a.kind === "open" ? "Outage" : "Recovery"} alert by ${a.channel}: ` +
        (a.delivered ? "sent" : `not delivered (${a.detail})`),
    })),
  ];
  if (incident.resolved_at) events.push({ at: incident.resolved_at, text: "First good check" });
  events.sort((a, b) => a.at - b.at);
  return el("ol", { class: "timeline" }, ...events.map((e) =>
    el("li", {}, el("time", {}, clock(e.at)),
      el("span", { class: e.author || "system" }, e.author === "operator" ? `Note: ${e.text}` : e.text))));
}

function noteForm(incident) {
  const input = el("input", {
    name: "text", maxlength: 1000, required: "", placeholder: "Add a note",
    "aria-label": `Add a note to the ${incident.monitor} incident`,
  });
  const form = el("form", { class: "note-form" }, input, el("button", {}, "Save note"));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const reply = await fetch(`/api/incidents/${incident.id}/notes`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: input.value }),
    }).catch(() => null);
    if (!reply?.ok) {
      input.setCustomValidity("The note was not saved. Try again.");
      input.reportValidity();
      input.addEventListener("input", () => input.setCustomValidity(""), { once: true });
      return;
    }
    input.value = "";
    input.blur();
    refresh();
  });
  return form;
}

function incidentCard(incident) {
  const ongoing = !incident.resolved_at;
  const card = el("details", { class: `incident${ongoing ? " ongoing" : ""}` },
    el("summary", {},
      el("h3", {}, incident.monitor),
      el("span", { class: "quiet" }, `Started ${clock(incident.started_at, true)}`),
      el("span", { class: "duration" },
        ongoing ? `Open for ${incident.duration}` : `Resolved, lasted ${incident.duration}`)),
    timeline(incident),
    noteForm(incident));
  // Ongoing incidents start unfolded. After that, keep whatever the reader chose.
  card.open = unfolded.get(incident.id) ?? ongoing;
  card.querySelector("summary").addEventListener("click", () => unfolded.set(incident.id, !card.open));
  card.dataset.id = incident.id;
  return card;
}

function drawIncidents(incidents) {
  const box = $("incidents");
  // Do not redraw while someone is writing a note.
  const writing = [...box.querySelectorAll("input")].some(
    (input) => input.value || input === document.activeElement);
  if (writing) return;
  const focused = document.activeElement.closest?.(".incident summary")?.parentElement.dataset.id;
  if (incidents.length) box.replaceChildren(...incidents.map(incidentCard));
  else box.replaceChildren(el("p", { class: "quiet" }, "No incidents yet. To make one, run: docker compose stop demo"));
  if (focused) box.querySelector(`[data-id="${focused}"] summary`)?.focus();
}

// --- refresh loop ------------------------------------------------------------

async function refresh() {
  try {
    const status = await getJson("/api/status");
    selected ??= status.monitors[0].name;
    const query = new URLSearchParams({ monitor: selected, minutes });
    const [history, incidents] = await Promise.all([
      getJson(`/api/history?${query}`), getJson("/api/incidents"),
    ]);
    drawMonitors(status);
    // Hold the chart still while someone is reading it.
    if (!$("chart").matches(":hover, :focus-within") || $("chart").dataset.for !== query.toString()) {
      drawChart(status.monitors.find((m) => m.name === selected), history);
      $("chart").dataset.for = query.toString();
    }
    drawIncidents(incidents);
  } catch (error) {
    console.error(error);
    $("headline").textContent = "Cannot reach the monitor";
    $("updated").textContent = "The numbers below may be out of date. Trying again…";
  }
}

for (const button of $("ranges").children) {
  button.setAttribute("aria-pressed", Number(button.dataset.minutes) === minutes);
  button.addEventListener("click", () => {
    minutes = Number(button.dataset.minutes);
    for (const other of $("ranges").children) other.setAttribute("aria-pressed", other === button);
    refresh();
  });
}

refresh();
setInterval(refresh, REFRESH_MS);
