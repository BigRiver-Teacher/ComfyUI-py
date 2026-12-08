"use strict";

const $ = (id) => document.getElementById(id);
const state = {
  report: null,
  online: false,
  selected: new Set(),
  jobId: null,
  pollTimer: null,
  pollToken: 0,
};

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let payload = null;
  try {
    payload = await response.json();
  } catch (err) {
    payload = null;
  }
  if (!response.ok) {
    const message = payload && payload.error ? payload.error : `请求失败（HTTP ${response.status}）`;
    const error = new Error(message);
    error.payload = payload;
    throw error;
  }
  return payload;
}

function badge(el, text, cls = "") {
  el.textContent = text;
  el.className = "badge" + (cls ? " " + cls : "");
}

function alertBox(kind, text) {
  const div = document.createElement("div");
  div.className = "alert " + kind;
  div.textContent = text;
  return div;
}

async function checkHealth() {
  try {
    const data = await api("/api/health");
    state.online = Boolean(data.online);
    badge($("serverBadge"), state.online ? "ComfyUI 已连接" : "ComfyUI 未连接",
      state.online ? "ok" : "bad");
  } catch (err) {
    state.online = false;
    badge($("serverBadge"), "工具服务不可用", "bad");
  }
  updateRunButton();
}

function setBusy(button, busy, text) {
  button.disabled = busy;
  if (text) button.textContent = text;
}

function stateInfo(loc) {
  if (!loc.active) return { text: "bypass / mute", cls: "warn", dot: "warn" };
  if (!loc.reachable) return { text: "未连接输出", cls: "bad", dot: "bad" };
  return { text: "可用", cls: "ok", dot: "ok" };
}

function renderReport(data) {
  const report = data.report;
  state.report = report;
  state.selected.clear();
  $("scanAlerts").replaceChildren();

  const meta = $("workflowMeta");
  meta.replaceChildren();
  const parts = [
    ["格式", report.format.toUpperCase()],
    ["节点数", String(report.nodes_total)],
    ["种子位置", String(report.seed_count)],
    ["SHA256", report.sha256.slice(0, 16) + "…"],
  ];
  parts.forEach(([key, value]) => {
    const span = document.createElement("span");
    span.textContent = `${key}: `;
    const b = document.createElement("b");
    b.textContent = value;
    span.appendChild(b);
    meta.appendChild(span);
    meta.appendChild(document.createTextNode("　"));
  });

  if (!data.online) {
    $("scanAlerts").appendChild(alertBox("info", "ComfyUI 未连接：已完成离线静态扫描，修复服务后才能执行。"));
  }
  (report.blockers || []).forEach((text) => {
    $("scanAlerts").appendChild(alertBox("blocker", "阻断：" + text));
  });
  (report.warnings || []).forEach((text) => {
    $("scanAlerts").appendChild(alertBox("warning", "警告：" + text));
  });

  const rows = $("seedRows");
  rows.replaceChildren();
  let available = 0;
  (report.seed_locations || []).forEach((loc) => {
    const info = stateInfo(loc);
    const selectable = loc.active && loc.reachable;
    if (selectable) available += 1;

    const tr = document.createElement("tr");
    if (!selectable) tr.className = "disabled";

    const checkCell = document.createElement("td");
    checkCell.className = "check-col";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.disabled = !selectable;
    checkbox.dataset.key = `${loc.node_id}|${loc.input_name}`;
    if (selectable) {
      checkbox.checked = true;
      state.selected.add(checkbox.dataset.key);
    }
    checkbox.addEventListener("change", () => {
      if (checkbox.checked) state.selected.add(checkbox.dataset.key);
      else state.selected.delete(checkbox.dataset.key);
      updateRunButton();
    });
    checkCell.appendChild(checkbox);

    const nodeCell = document.createElement("td");
    nodeCell.textContent = `#${loc.node_id}`;
    const typeCell = document.createElement("td");
    typeCell.textContent = loc.node_type;
    const inputCell = document.createElement("td");
    inputCell.textContent = loc.input_name;
    const valueCell = document.createElement("td");
    valueCell.className = "value";
    valueCell.textContent = loc.current_value_text || String(loc.current_value);
    const stateCell = document.createElement("td");
    const span = document.createElement("span");
    span.className = "state";
    const dot = document.createElement("i");
    dot.className = "dot " + info.dot;
    const label = document.createElement("span");
    label.textContent = info.text;
    span.appendChild(dot);
    span.appendChild(label);
    stateCell.appendChild(span);

    tr.append(checkCell, nodeCell, typeCell, inputCell, valueCell, stateCell);
    rows.appendChild(tr);
  });

  badge($("seedCountBadge"), `${report.seed_count} 个（可用 ${available}）`,
    report.seed_count ? "" : "warn");
  $("seedsCard").hidden = false;
  $("configCard").hidden = false;
  $("selectAll").checked = available > 0 && state.selected.size === available;

  const first = (report.seed_locations || []).find((loc) => loc.active && loc.reachable);
  if (first) {
    $("seedStart").value = first.current_value_text || String(first.current_value);
    $("seedEnd").value = first.current_value_text || String(first.current_value);
  }
  updateRunButton();
}

async function scanWorkflow() {
  const path = $("workflowPath").value.trim();
  if (!path) {
    $("scanAlerts").replaceChildren(alertBox("info", "请先填写工作流 JSON 的完整路径，或上传文件。"));
    return;
  }
  setBusy($("scanBtn"), true, "扫描中…");
  try {
    const data = await api("/api/scan", {
      method: "POST",
      body: JSON.stringify({ path }),
    });
    state.online = Boolean(data.online);
    badge($("serverBadge"), state.online ? "ComfyUI 已连接" : "ComfyUI 未连接",
      state.online ? "ok" : "bad");
    renderReport(data);
  } catch (err) {
    state.report = null;
    $("seedsCard").hidden = true;
    $("configCard").hidden = true;
    $("scanAlerts").replaceChildren(alertBox("blocker", err.message));
    updateRunButton();
  } finally {
    setBusy($("scanBtn"), false, "扫描工作流");
  }
}

async function uploadWorkflow(file) {
  if (!file) return;
  if (file.size > 20 * 1024 * 1024) {
    $("scanAlerts").replaceChildren(alertBox("blocker", "文件超过 20MB 限制。"));
    return;
  }
  setBusy($("scanBtn"), true, "上传中…");
  try {
    const content = await file.text();
    const data = await api("/api/upload", {
      method: "POST",
      body: JSON.stringify({ filename: file.name, content }),
    });
    $("workflowPath").value = data.path;
    setBusy($("scanBtn"), false, "扫描工作流");
    await scanWorkflow();
  } catch (err) {
    $("scanAlerts").replaceChildren(alertBox("blocker", err.message));
    setBusy($("scanBtn"), false, "扫描工作流");
  }
}

function validInteger(text) {
  return /^\d+$/.test(String(text).trim());
}

function timingError() {
  if ($("timing").value === "now") return "";
  const runAt = $("runAt").value;
  if (runAt) {
    const when = new Date(runAt).getTime();
    if (Number.isNaN(when)) return "绝对时间格式无效";
    if (when <= Date.now() + 1000) return "绝对时间必须晚于当前时间";
    return "";
  }
  const value = $("delayValue").value.trim();
  if (!validInteger(value) || Number(value) <= 0) return "延迟时间必须是大于 0 的整数";
  return "";
}

function timingPayload() {
  if ($("timing").value === "now") return {};
  const runAt = $("runAt").value;
  if (runAt) return { run_at: new Date(runAt).toISOString() };
  const value = Number($("delayValue").value.trim());
  const unit = Number($("delayUnit").value);
  return { delay_seconds: value * unit };
}

function updateTimingFields() {
  $("delayFields").hidden = $("timing").value !== "delay";
  updateRunButton();
}

function updateRunButton() {
  const report = state.report;
  const start = $("seedStart").value.trim();
  const end = $("seedEnd").value.trim();
  const step = $("seedStep").value.trim();
  let reason = "";
  if (!report) reason = "请先扫描工作流";
  else if (!report.ok) reason = "预检未通过，不能执行";
  else if (!state.online) reason = "ComfyUI 未连接，不能执行";
  else if (state.selected.size === 0) reason = "请至少选择一个种子位置";
  else if (!validInteger(start) || !validInteger(end) || !validInteger(step)) reason = "种子范围和步长必须是整数";
  else if (Number(step) === 0 && step !== "") reason = "步长必须大于 0";
  else reason = timingError();

  $("runBtn").disabled = Boolean(reason);
  $("configHint").textContent = reason || `已选 ${state.selected.size} 个 seed 位置，准备串行执行`;
}

function jobBadge(status) {
  const map = {
    scheduled: ["已排期", "warn"],
    queued: ["排队中", "warn"],
    running: ["运行中", "warn"],
    success: ["已完成", "ok"],
    failed: ["有失败/中止", "bad"],
    missed: ["已错过", "bad"],
  };
  return map[status] || [status, ""];
}

function appendLog(text, cls = "") {
  const div = document.createElement("div");
  if (cls) div.className = cls;
  div.textContent = text;
  $("logList").appendChild(div);
}

function renderJob(job) {
  const [label, cls] = jobBadge(job.status);
  badge($("jobStatusBadge"), label, cls);
  $("doneCount").textContent = String(job.done || 0);
  $("totalCount").textContent = String(job.total || 0);
  $("successCount").textContent = String((job.success || []).length);
  $("failedCount").textContent = String((job.failed || []).length);
  $("currentSeed").textContent = job.current_seed_text || "—";
  const percent = Math.max(0, Math.min(100, Number(job.progress || 0)));
  $("progressBar").style.width = `${percent}%`;

  const summary = $("jobSummary");
  summary.replaceChildren();
  if (job.error) summary.appendChild(alertBox("blocker", job.error));
  if (job.abort_reason) summary.appendChild(alertBox("blocker", "批次中止：" + job.abort_reason));
  if (job.workflow) {
    const line = document.createElement("div");
    line.textContent = `工作流：${job.workflow}`;
    summary.appendChild(line);
  }
  if (job.out_dir) {
    const line = document.createElement("div");
    line.textContent = `输出目录：${job.out_dir}`;
    summary.appendChild(line);
  }
  if (job.due_at_text) {
    const line = document.createElement("div");
    line.textContent = `计划执行：${job.due_at_text}`;
    summary.appendChild(line);
  }
  if (job.note) summary.appendChild(alertBox("info", job.note));

  const log = $("logList");
  log.replaceChildren();
  (job.success || []).forEach((record) => {
    appendLog(`成功 seed=${record.seed_text || record.seed} → ${(record.files || []).join(", ")}`, "ok");
  });
  (job.failed || []).forEach((record) => {
    appendLog(`失败 seed=${record.seed_text || record.seed}：${record.reason || "未知原因"}`, "bad");
  });
  if (job.status === "running" && job.current_seed_text) {
    appendLog(`正在处理 seed=${job.current_seed_text}…`);
  }
  log.scrollTop = log.scrollHeight;

  const results = $("results");
  results.replaceChildren();
  (job.success || []).forEach((record) => {
    (record.files || []).forEach((filePath) => {
      const card = document.createElement("div");
      card.className = "result";
      const img = document.createElement("img");
      img.loading = "lazy";
      img.alt = `seed ${record.seed_text || record.seed}`;
      img.src = `/api/preview?job_id=${encodeURIComponent(job.id)}&path=${encodeURIComponent(filePath)}`;
      const caption = document.createElement("div");
      caption.className = "caption";
      caption.textContent = filePath;
      card.append(img, caption);
      results.appendChild(card);
    });
  });
  (job.failed || []).forEach((record) => {
    const box = document.createElement("div");
    box.className = "failure";
    box.textContent = `seed=${record.seed_text || record.seed}：${record.reason || "未知原因"}`;
    results.appendChild(box);
  });
}

async function pollJob(token) {
  if (token !== state.pollToken || !state.jobId) return;
  try {
    const job = await api(`/api/job/${encodeURIComponent(state.jobId)}`);
    renderJob(job);
    if (job.status === "scheduled" || job.status === "queued" || job.status === "running") {
      state.pollTimer = setTimeout(() => pollJob(token), 1000);
    } else {
      setBusy($("runBtn"), false, "开始抽卡");
      updateRunButton();
      refreshJobs();
    }
  } catch (err) {
    appendLog("获取任务状态失败：" + err.message, "bad");
    state.pollTimer = setTimeout(() => pollJob(token), 2000);
  }
}

async function startRun() {
  if ($("runBtn").disabled) return;
  setBusy($("runBtn"), true, "提交中…");
  $("jobCard").hidden = false;
  $("logList").replaceChildren();
  $("results").replaceChildren();
  const targets = Array.from(state.selected).map((key) => key.split("|"));
  let timing;
  try {
    timing = timingPayload();
  } catch (err) {
    $("jobSummary").replaceChildren(alertBox("blocker", err.message));
    setBusy($("runBtn"), false, "开始抽卡");
    return;
  }
  try {
    const data = await api("/api/run", {
      method: "POST",
      body: JSON.stringify({
        path: $("workflowPath").value.trim(),
        seed_start: $("seedStart").value.trim(),
        seed_end: $("seedEnd").value.trim(),
        step: $("seedStep").value.trim(),
        out_dir: $("outDir").value.trim(),
        targets,
        ...timing,
      }),
    });
    state.jobId = data.job_id;
    state.pollToken += 1;
    renderJob(data.job);
    setBusy($("runBtn"), false, "开始抽卡");
    updateRunButton();
    refreshJobs();
    pollJob(state.pollToken);
  } catch (err) {
    $("jobSummary").replaceChildren(alertBox("blocker", err.message));
    if (err.payload && err.payload.report) {
      const report = err.payload.report;
      (report.blockers || []).forEach((text) => {
        $("jobSummary").appendChild(alertBox("blocker", "阻断：" + text));
      });
    }
    setBusy($("runBtn"), false, "开始抽卡");
  }
}

function renderJobs(jobs) {
  const rows = $("jobRows");
  rows.replaceChildren();
  jobs.forEach((job) => {
    const tr = document.createElement("tr");
    tr.style.cursor = "pointer";
    const statusCell = document.createElement("td");
    const status = document.createElement("span");
    const [label, cls] = jobBadge(job.status);
    badge(status, label, cls);
    statusCell.appendChild(status);
    const workflowCell = document.createElement("td");
    workflowCell.textContent = job.workflow_name || job.workflow;
    const seedsCell = document.createElement("td");
    seedsCell.textContent = job.seed_range_text || "—";
    const timeCell = document.createElement("td");
    timeCell.textContent = job.started_at_text || job.due_at_text || "—";
    const progressCell = document.createElement("td");
    progressCell.textContent = `${job.done || 0}/${job.total || 0}`;
    tr.append(statusCell, workflowCell, seedsCell, timeCell, progressCell);
    tr.addEventListener("click", () => {
      state.jobId = job.id;
      $("jobCard").hidden = false;
      state.pollToken += 1;
      renderJob(job);
      pollJob(state.pollToken);
    });
    rows.appendChild(tr);
  });
  $("jobsCard").hidden = jobs.length === 0;
}

async function refreshJobs() {
  try {
    const data = await api("/api/jobs");
    renderJobs(data.jobs || []);
  } catch (err) {
    // 任务列表刷新失败不打断当前页面操作
  }
}

async function init() {
  try {
    const defaults = await api("/api/defaults");
    if (defaults.out_dir) $("outDir").value = defaults.out_dir;
  } catch (err) {
    $("scanAlerts").replaceChildren(alertBox("blocker", "无法读取默认配置：" + err.message));
  }
  ["seedStart", "seedEnd", "seedStep", "outDir", "delayValue", "runAt"].forEach((id) => {
    $(id).addEventListener("input", updateRunButton);
  });
  $("delayUnit").addEventListener("change", updateRunButton);
  $("timing").addEventListener("change", updateTimingFields);
  $("refreshJobs").addEventListener("click", refreshJobs);
  $("scanBtn").addEventListener("click", scanWorkflow);
  $("workflowPath").addEventListener("keydown", (event) => {
    if (event.key === "Enter") scanWorkflow();
  });
  $("workflowFile").addEventListener("change", (event) => {
    uploadWorkflow(event.target.files && event.target.files[0]);
    event.target.value = "";
  });
  $("selectAll").addEventListener("change", (event) => {
    const checked = event.target.checked;
    document.querySelectorAll("#seedRows input[type=checkbox]:not(:disabled)").forEach((box) => {
      box.checked = checked;
      if (checked) state.selected.add(box.dataset.key);
      else state.selected.delete(box.dataset.key);
    });
    updateRunButton();
  });
  $("runBtn").addEventListener("click", startRun);
  await checkHealth();
  const params = new URLSearchParams(window.location.search);
  const initialPath = params.get("path");
  if (initialPath) {
    $("workflowPath").value = initialPath;
    await scanWorkflow();
  }
  if (params.get("timing") === "delay") {
    $("timing").value = "delay";
    updateTimingFields();
  }
  const initialJob = params.get("job");
  if (initialJob) {
    state.jobId = initialJob;
    $("jobCard").hidden = false;
    state.pollToken += 1;
    pollJob(state.pollToken);
  }
  updateTimingFields();
  await refreshJobs();
  setInterval(refreshJobs, 3000);
  setInterval(checkHealth, 15000);
}

window.addEventListener("DOMContentLoaded", init);
