"use strict";

const $ = (id) => document.getElementById(id);
const nav = [...document.querySelectorAll("nav [data-panel]")];
const charts = new WeakMap();
const stages = {
  database: "正在查询数据库", charts: "正在分析数据并整理图表", office: "正在生成报告",
  research: "正在读取竞品调研", knowledge: "正在检索知识库",
  social: "正在分析自媒体数据", learning: "正在处理学习与面试任务",
};
let chatRunning = false;
let interviewTopic = null;
let followWhenChatReturns = false;

function node(tag, value, className) {
  const element = document.createElement(tag);
  if (value !== undefined && value !== null) element.textContent = value;
  if (className) element.className = className;
  return element;
}

function link(label, href, external = false) {
  const a = node("a", label);
  if (external) {
    if (!/^https:\/\//i.test(href)) return node("span", label);
    a.target = "_blank";
    a.rel = "noreferrer";
  } else if (!/^\/api\/files\//.test(href)) return node("span", label);
  a.href = href;
  return a;
}

function panel(id) {
  if (!nav.some((button) => button.dataset.panel === id)) id = "chat";
  for (const button of nav) {
    const current = button.dataset.panel === id;
    $(button.dataset.panel).hidden = !current;
    button.classList.toggle("selected", current);
    if (current) {
      button.setAttribute("aria-current", "page");
      $("breadcrumb").textContent = button.childNodes[1].textContent.trim();
    } else button.removeAttribute("aria-current");
  }
  if (id === "chat" && followWhenChatReturns) {
    followWhenChatReturns = false;
    scrollChat(true);
  }
}

async function api(path, data) {
  const options = data === undefined ? {} : {
    method: "POST", body: JSON.stringify(data), headers: {"Content-Type": "application/json"},
  };
  const response = await fetch(path, options);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.detail || "请求失败（" + response.status + "）");
  return payload;
}

async function runTask(request, status, onStep) {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: {"Content-Type": "application/json", "Accept": "application/x-ndjson"},
    body: JSON.stringify(request),
  });
  if (!response.ok) throw new Error((await response.json()).detail || "工具调用失败。");
  if (response.headers.get("Content-Type")?.startsWith("application/json")) return response.json();
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (true) {
      const {value, done} = await reader.read();
      if (done) throw new Error("连接已中断，未收到任务结果。");
      buffer += value;
      let end;
      while ((end = buffer.indexOf("\n")) !== -1) {
        const event = JSON.parse(buffer.slice(0, end));
        buffer = buffer.slice(end + 1);
        if (event.error) throw new Error(event.error);
        if (event.response) return event.response;
        if (event.step) onStep?.(event.step);
        if (stages[event.stage]) status(stages[event.stage] + "…");
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

function chart(target, data) {
  if (!data) {
    target.textContent = "该批次没有图表。";
    return;
  }
  target.replaceChildren(node("h3", data.title));
  const meta = node("div", null, "chart-meta");
  meta.append(node("span", data.origin));
  if (data.subtitle) meta.append(node("span", data.subtitle));
  target.append(meta);
  const canvas = node("div", null, "chart-canvas");
  const values = data.points.map((p) => p.label + " " + (p.value === null ? "待验证" : p.value + p.unit));
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", values.join("，"));
  target.append(canvas);
  if (window.echarts) {
    let instance;
    const observer = new ResizeObserver(() => {
      if (!canvas.clientWidth) return;
      if (instance) {
        instance.resize();
        return;
      }
      instance = echarts.init(canvas);
      instance.setOption({
        animation: false,
        grid: {top: 14, right: 12, bottom: 40, left: 54},
        xAxis: {type: "category", data: data.points.map((p) => p.label), axisLabel: {width: 130, overflow: "truncate"}},
        yAxis: {type: "value"},
        series: [{type: "bar", data: data.points.map((p) => p.value), itemStyle: {color: "#207a68"}, barMaxWidth: 68}],
      });
    });
    observer.observe(canvas);
    charts.set(target, () => {
      observer.disconnect();
      instance?.dispose();
    });
  } else canvas.hidden = true;
  const valuesList = node("ul", null, "chart-values");
  data.points.forEach((point, index) => {
    const item = node("li", values[index]);
    const source = data.sources[point.source];
    if (source) item.append(" · ", link("来源 ↗", source, true));
    valuesList.append(item);
  });
  target.append(valuesList);
  if (data.note) target.append(node("small", data.note));
}

function fileRow(item) {
  const row = node("div", null, "file-row");
  const kind = (item.filename.split(".").at(-1) || "文件").toUpperCase();
  const download = link("下载", item.url);
  download.setAttribute("aria-label", "下载 " + item.filename);
  if (download instanceof HTMLAnchorElement) download.download = item.filename;
  row.append(node("span", kind, "file-type"), node("strong", item.filename), download);
  return row;
}

function renderFiles(jobs) {
  $("all-reports").replaceChildren();
  if (!jobs.length) {
    $("all-reports").append(node("p", "暂无已生成的文件。"));
  }
  for (const job of jobs) {
    const section = node("section");
    section.append(node("p", "生成时间 " + new Date(job.created * 1000).toLocaleString("zh-CN")));
    section.append(...job.artifacts.map(fileRow));
    $("all-reports").append(section);
  }
}

function renderDocs(docs) {
  $("documents").replaceChildren(...docs.map((doc) => {
    const row = node("div", null, "file-row");
    row.append(node("span", doc.kind === "project" ? "项目" : "本地", "file-type"),
      node("strong", doc.source === doc.name ? doc.name : doc.kind === "project" ? doc.source : doc.name));
    return row;
  }));
}

async function overview() {
  const data = await api("/api/overview");
  $("connection").textContent = "本地服务已连接";
  if ($("full-chart")) chart($("full-chart"), data.chart);
  renderFiles(data.files);
  renderDocs(data.documents);
  for (const [id, key] of [["dify-link", "workspace"], ["knowledge-link", "knowledge"]]) {
    $(id).href = data.dify[key];
    $(id).hidden = false;
  }
}

function addLinks(container, items) {
  const list = node("ul");
  for (const [label, url] of items) {
    const row = node("li");
    row.append(link(label, url, true));
    list.append(row);
  }
  container.append(list);
}

function resultContent(box, data) {
  const r = data.result;
  if (!r) {
    box.append(node("p", data.detail || (data.required?.length ? "请补充：" + data.required.join("、") : "未取得结果。")));
    if (data.tool === "social" && data.status === "needs_input") {
      const button = node("button", "前往数据导入", "secondary");
      button.dataset.panel = "imports";
      box.append(button);
    }
  } else if (data.tool === "research") {
    box.append(node("h3", r.report.title), node("p", "资料日期 " + r.as_of_date), node("p", r.report.summary));
    for (const section of r.report.sections || []) {
      const details = node("details");
      details.append(node("summary", section.title || section.heading || ("第 " + section.number + " 节")));
      for (const block of section.blocks || []) {
        const value = block.text || (block.rows || []).map((row) => row.join(" ｜ ")).join("\n");
        if (value) details.append(node("pre", value));
      }
      box.append(details);
    }
    addLinks(box, Object.entries(r.report.sources));
  } else if (data.tool === "office") {
    const attachments = node("div", null, "attachments");
    attachments.append(...r.artifacts.map(fileRow));
    box.append(node("h3", "报告已生成"), attachments);
  } else if (data.tool === "knowledge") {
    box.append(node("pre", r.answer));
    if (r.evidence.length) {
      const list = node("ul");
      r.evidence.forEach((item, i) => list.append(node("li", "[" + (i + 1) + "] " + item.source + " · 第 " + item.line + " 行")));
      box.append(list);
    }
  } else if (data.tool === "social") {
    box.append(node("h3", "自媒体样本分析"),
      node("p", r.observations + " 条观测 · " + r.analysis.length + " 个分组 · 来源 " + r.source));
    for (const group of r.analysis) {
      const title = [group.format, group.age, group.valid_count + " 条有值"];
      if (group.high_count) title.push(group.high_count + " 条组内高互动");
      const details = node("details");
      details.append(node("summary", title.join(" · ")));
      if (group.median !== undefined) details.append(node("p", group.metric + " 中位数 " + group.median));
      for (const feature of [...(group.content_features || []), ...(group.patterns || [])]) {
        details.append(node("p", (feature.feature || feature.tag) + " · " + feature.topic_idea));
        addLinks(details, (feature.examples || []).map((url) => ["打开样本", url]));
      }
      box.append(details);
    }
  } else if (data.tool === "database") {
    const s = r.statistics;
    box.append(node("h3", "MySQL 批次统计"), node("p",
      "共 " + s.total + " 条，有值 " + s.known + " 条，待验证 " + s.unknown + " 条。"));
    if (s.share_total_pct !== null) box.append(node("p", "两个已披露份额合计 " + s.share_total_pct +
      "%，相差 " + s.share_gap_percentage_points + " 个百分点。"));
    for (const spec of r.charts || []) {
      const figure = node("section", null, "chart embedded-chart");
      box.append(figure);
      chart(figure, spec);
    }
  } else if (data.tool === "learning") {
    box.append(node("h3", r.question ? "模拟面试" : "复盘已记录"), node("p", r.question || r.topic));
    if (r.reference) box.append(node("p", "参考 " + r.reference));
    if (r.mentioned) box.append(node("p", "已提及 " + (r.mentioned.join("、") || "暂无")),
      node("p", "建议补充 " + (r.revisit.join("、") || "暂无")));
    if (r.question && r.topic && !r.mentioned) {
      const answer = node("button", "回答这道题", "secondary");
      answer.addEventListener("click", () => {
        if (chatRunning) return;
        setInterview(r.topic);
        $("message").focus();
      });
      box.append(answer);
    }
    if (r.assessment) box.append(node("p", r.assessment));
    if (r.next_action) box.append(node("p", "下一步 " + r.next_action));
  }
}

function setInterview(topic) {
  interviewTopic = topic;
  $("interview-context").hidden = !topic;
  $("message").placeholder = topic ? "输入你的面试回答" : "输入需求，按 Enter 发送";
}

function scrollChat(force = false) {
  const scroll = document.querySelector(".chat-scroll");
  if ($("chat").hidden) return;
  if (force || scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop < 80) scroll.scrollTop = scroll.scrollHeight;
}

async function chat(request) {
  if (chatRunning) return;
  chatRunning = true;
  $("send").disabled = true;
  $("chat-busy").hidden = false;
  $("chat-error").textContent = "";
  $("chat-intro").hidden = true;
  const box = node("article", null, "message assistant-message");
  $("messages").append(node("div", request.message, "message user"), box);
  const status = node("div", "正在识别需求…", "task-status");
  status.setAttribute("role", "status");
  box.replaceChildren(status);
  scrollChat(true);
  let rendered = 0;
  function showStep(step) {
    const scroll = document.querySelector(".chat-scroll");
    const atEnd = scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop < 80;
    const section = node("section", null, "task-result");
    if (step.status !== "completed" && step.message) section.append(node("h3", step.message));
    resultContent(section, step);
    box.insertBefore(section, status);
    rendered += 1;
    if (atEnd) scrollChat(true);
    if (step.tool === "office" && step.status === "completed") refreshReports();
  }
  try {
    const result = await runTask(request, (text) => { status.textContent = text; }, showStep);
    const scroll = document.querySelector(".chat-scroll");
    const atEnd = $("chat").hidden || scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop < 80;
    if (result.steps) {
      result.steps.slice(rendered).forEach(showStep);
      const completed = result.steps.filter((step) => step.status === "completed").length;
      status.textContent = `已完成 ${completed} / ${result.steps.length} 项任务。`;
    } else {
      status.remove();
      resultContent(box, result);
      if (result.tool === "office" && result.status === "completed") refreshReports();
    }
    if ($("chat").hidden) followWhenChatReturns = true;
    else if (atEnd) scrollChat(true);
  } catch (error) {
    status.textContent = error.message;
    if ($("chat").hidden) followWhenChatReturns = true;
    else scrollChat();
  } finally {
    chatRunning = false;
    $("send").disabled = false;
    $("chat-busy").hidden = true;
  }
}

function refreshReports() {
  return api("/api/files").then(renderFiles).catch((error) => {
    $("all-reports").prepend(node("p", "更新报告清单失败。" + error.message));
  });
}

async function uploadFile(file, limit) {
  if (!file || file.size > limit) throw new Error("请选择符合大小限制的文件。");
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve({filename: file.name, content: reader.result.split(",")[1]});
    reader.onerror = () => reject(new Error("文件无法读取。"));
    reader.readAsDataURL(file);
  });
}

document.addEventListener("click", (event) => {
  const navigation = event.target.closest("button[data-panel]");
  if (navigation && location.hash !== "#" + navigation.dataset.panel) location.hash = navigation.dataset.panel;
  const prompt = event.target.closest("button[data-prompt]");
  if (prompt) chat({message: prompt.dataset.prompt, tool: prompt.dataset.promptTool || null, params: {}});
});
window.addEventListener("hashchange", () => panel(location.hash.slice(1)));
$("cancel-answer").addEventListener("click", () => setInterview(null));
$("message").addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing || event.keyCode === 229) return;
  event.preventDefault();
  if (!chatRunning) $("chat-form").requestSubmit();
});
$("chat-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (chatRunning) return;
  try {
    const message = $("message").value.trim();
    if (!message) return;
    let tool = $("tool").value || null;
    let params;
    if (interviewTopic) {
      tool = "learning";
      params = {mode: "interview", topic: interviewTopic, answer: message};
    } else {
      params = $("params").value.trim() ? JSON.parse($("params").value) : {};
      if (!params || typeof params !== "object" || Array.isArray(params)) throw new Error("工具参数需为 JSON 对象。");
      $("params").value = "";
      $("tool").value = "";
    }
    $("message").value = "";
    setInterview(null);
    chat({message, tool, params});
  } catch (error) {
    $("chat-error").textContent = error instanceof SyntaxError ? "工具参数的 JSON 格式有误。" : error.message;
  }
});

$("query-data").addEventListener("click", async () => {
  const button = $("query-data");
  const previous = $("data-result");
  const status = node("p", "正在查询数据库…", "task-status");
  previous.querySelector(".task-status")?.remove();
  previous.prepend(status);
  button.disabled = true;
  try {
    const result = await runTask({message: "查询当前批次的数据库统计", tool: "database", params: {}},
      (text) => { status.textContent = text; });
    for (const figure of previous.querySelectorAll(".chart")) charts.get(figure)?.();
    previous.replaceChildren();
    resultContent(previous, result);
  } catch (error) { status.textContent = error.message; }
  finally { button.disabled = false; }
});

$("generate").addEventListener("click", async () => {
  $("generate").disabled = true;
  $("report-status").textContent = "正在生成报告…";
  try {
    const result = await runTask({message: "从归档调研生成报告", tool: "office", params: {archived_snapshot: true}},
      (text) => { $("report-status").textContent = text; });
    $("report-status").textContent = result.status === "completed" ? "报告已生成，可以下载。" : result.detail || result.status;
    if (result.status === "completed") await refreshReports();
  } catch (error) { $("report-status").textContent = error.message; }
  finally { $("generate").disabled = false; }
});
for (const [form, input, status, path, limit] of [
  ["document-form", "document-file", "document-status", "/api/documents", 512 * 1024],
  ["import-form", "data-file", "import-status", "/api/import", 10 * 1024 * 1024],
]) {
  $(form).addEventListener("submit", async (event) => {
    event.preventDefault();
    event.submitter.disabled = true;
    $(status).textContent = "正在校验…";
    try {
      const body = await uploadFile($(input).files[0], limit);
      if (path === "/api/import") {
        body.mapping = JSON.parse(await $("mapping-file").files[0].text());
        body.authorized = $("authorized").checked;
      }
      const result = await api(path, body);
      if (path === "/api/documents") {
        $(status).textContent = "已收录 " + result.name;
        renderDocs(await api("/api/documents"));
      } else $(status).textContent = "已导入 " + result.observations + " 条观测。可在助手对话中分析 " + result.platform + "。";
      $(form).reset();
    } catch (error) { $(status).textContent = error.message; }
    finally { event.submitter.disabled = false; }
  });
}

panel(location.hash.slice(1));
if (!nav.some((button) => "#" + button.dataset.panel === location.hash)) history.replaceState(null, "", "#chat");
overview().catch((error) => {
  $("connection").textContent = "服务连接异常";
  if ($("full-chart")) $("full-chart").textContent = error.message;
});
