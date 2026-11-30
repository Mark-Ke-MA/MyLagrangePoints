/* HomeHost Observatory: buildless, read-only UI. No conversation text enters this app. */
"use strict";
const $ = (selector) => document.querySelector(selector);
const escapeHTML = (value) => String(value ?? "—").replace(/[&<>"']/g, (char) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[char]));
const london = new Intl.DateTimeFormat("zh-CN", {timeZone:"Europe/London", month:"2-digit", day:"2-digit", hour:"2-digit", minute:"2-digit", hour12:false});
const number = new Intl.NumberFormat("zh-CN");
const dailyNumber = new Intl.NumberFormat("zh-CN", {maximumFractionDigits:1});
let data = null;
let source = "snapshot";
let range = "all";
let visible = new Set(["system","pathway","coding","research","life"]);
const diagramPages = ["architecture", "system", "pathway", "coding", "research"];
function pageFromHash() {
  const value = location.hash.slice(1);
  return ["overview", "activity", ...diagramPages].includes(value) ? value : "overview";
}
let page = pageFromHash();
function isDiagramPage(value = page) { return diagramPages.includes(value); }
let refreshTimer = null;
let offline = false;
let loading = false;
let chartDates = [];
let samplingDays = 5;
let chartBins = [];
let chartSeries = new Map();
let tooltipIndex = -1;
let detailId = null;
let tooltipPinned = false;

function dateText(value) {
  if (!value || !Number.isFinite(Date.parse(value))) return "未提供";
  return london.format(new Date(value));
}
function age(value) {
  if (!value || !Number.isFinite(Date.parse(value))) return Infinity;
  const seconds = (Date.now() - Date.parse(value)) / 1000;
  return seconds < -120 ? Infinity : Math.max(0, seconds);
}
function ageText(value) {
  const seconds = age(value);
  if (!Number.isFinite(seconds)) return "无采样";
  if (seconds < 60) return `${Math.floor(seconds)} 秒前`;
  if (seconds < 3600) return `${Math.floor(seconds/60)} 分钟前`;
  if (seconds < 86400) return `${Math.floor(seconds/3600)} 小时前`;
  return `${Math.floor(seconds/86400)} 天前`;
}
function health(persona) {
  if (!persona.connected) return {kind:"unknown", label:"未接入", reason:persona.reason};
  if (offline) return {kind:"unknown", label:"连接中断", reason:"保留的是最后一次成功读取的数据"};
  const runtime = persona.components.runtime || {};
  if (age(persona.sampled_at) > 120 || age(persona.gui_sampled_at) > 120) {
    return {kind:"unknown", label:"采样过期", reason:`健康采样 ${ageText(persona.sampled_at)}，当前状态未知`};
  }
  if (runtime.status !== "passed" || runtime.gui_phase !== "running" || runtime.binding_matches === false) {
    return {kind:"warning", label:runtime.gui_phase === "starting" ? "恢复中" : "需处理", reason:"GUI、后台或 main 绑定需要核对"};
  }
  const problems = [];
  for (const [key, label] of [["memory","记忆"],["backup","备份"],["cleanup","清理"]]) {
    const component = persona.components[key] || {};
    if (component.enabled === false) continue;
    if (["failed","error","blocked","interrupted"].includes(component.status)) problems.push(`${label} ${component.status}`);
    if (["unknown",undefined].includes(component.status)) problems.push(`${label}状态未知`);
  }
  if (persona.components.memory?.pending_days?.length) problems.push("记忆覆盖待补齐");
  if (persona.components.memory?.enabled && persona.day) {
    const expected = new Date(persona.day+"T12:00:00Z");expected.setUTCDate(expected.getUTCDate()-1);
    if (!persona.components.memory.through || persona.components.memory.through < expected.toISOString().slice(0,10)) problems.push("记忆尚未覆盖最近闭日");
  }
  if (persona.components.backup?.enabled && persona.components.backup.coverage && persona.components.backup.coverage !== "complete") problems.push("备份记忆覆盖不完整");
  if (persona.components.cleanup?.unresolved_deletes > 0) problems.push("存在未决删除");
  const significantIssues = persona.issues.filter((issue) => issue.source !== "live_count");
  if (significantIssues.length) problems.push("部分摘要读取失败");
  return problems.length ? {kind:"warning", label:"需留意", reason:problems.join(" · ")} :
    persona.details.active_component ? {kind:"normal", label:"维护中", reason:`正在处理 ${persona.details.active_component}`} :
    {kind:"normal", label:"运行正常", reason:"健康与维护结果正常"};
}
function badge(status) {
  return `<span class="status-badge ${status.kind === "normal" ? "" : status.kind}"><i></i>${escapeHTML(status.label)}</span>`;
}
function avatar(persona) {
  if (persona.id === "tester" && !persona.avatar) return '<span class="avatar avatar-tester" role="img" aria-label="TESTER 字母头像"><span aria-hidden="true">T</span></span>';
  return persona.avatar ? `<span class="avatar"><img src="${escapeHTML(persona.avatar)}" alt="${persona.name}头像"></span>` :
    `<span class="avatar" role="img" aria-label="${persona.name}头像待提供"><span class="avatar-placeholder" aria-hidden="true"></span></span>`;
}
function componentValue(persona, key) {
  if (!persona.connected) return ["等待接入", "dim"];
  const c = persona.components[key] || {};
  if (c.enabled === false) return ["未启用", "dim"];
  if (key === "runtime") {
    const h = health(persona);
    if (h.kind === "unknown") return ["状态未知", "dim"];
    return c.status === "passed" && c.gui_phase === "running" && c.binding_matches !== false ? ["GUI + 后台正常", ""] : ["需要核对", "warn"];
  }
  if (["failed","error","blocked","interrupted"].includes(c.status)) return ["异常 · " + c.status, "negative"];
  if (key === "memory") {
    if (c.pending_days?.length) return [`${c.pending_days.length} 日待补齐`, "warn"];
    return c.through ? [`覆盖至 ${c.through.slice(5)}`, ""] : ["覆盖未知", "dim"];
  }
  if (key === "backup") {
    if (c.pending) return ["交付进行中", "warn"];
    if (c.last_success_at) return [`已交付 ${dateText(c.last_success_at)}`, c.coverage === "complete" ? "" : "warn"];
    if (c.status === "skipped") return ["已跳过 · 详见原因", "dim"];
    return ["交付时间未知", "dim"];
  }
  if (c.unresolved_deletes > 0) return [`${c.unresolved_deletes} 项未决`, "warn"];
  return c.status === "passed" ? ["通过 · 无未决", ""] : [c.status === "skipped" ? "正常跳过" : "状态未知", "dim"];
}
function renderSummary() {
  const statuses = data.personas.map(health);
  const good = statuses.filter((s) => s.kind === "normal").length;
  const warning = statuses.filter((s) => s.kind === "warning").length;
  const unknown = statuses.filter((s) => s.kind === "unknown").length;
  const host = data.host;
  const gb = (host.disk_free_bytes / 1024**3).toFixed(1);
  const used = Math.max(0, Math.min(100, (1-host.disk_free_bytes/host.disk_total_bytes)*100));
  const connected = data.personas.filter((p) => p.connected).length;
  $("#summary").innerHTML = `
    <article class="summary-card"><div class="summary-label">人格运行<span>FLEET</span></div><div class="summary-number accent">${good}<small>/ ${data.personas.length} 正常</small></div><p>${warning} 需留意 <span>·</span> ${unknown} 状态未知</p></article>
    <article class="summary-card"><div class="summary-label">本机磁盘余量<span>STORAGE</span></div><div class="summary-number">${gb}<small>GB</small></div><p>HomeHost 内置卷 · 快照值</p><div class="disk-meter"><span style="width:${used}%"></span></div></article>
    <article class="summary-card"><div class="summary-label">BackupVolume 备份卷<span>ARCHIVE</span></div><div class="summary-number ${host.backupvolume === "mounted" ? "accent" : "warning"}"><span style="font-size:22px;letter-spacing:0">${host.backupvolume === "mounted" ? "已挂载" : host.backupvolume === "unmounted" ? "未挂载" : "未核对"}</span></div><p>${host.backupvolume === "mounted" ? (Number.isFinite(host.backupvolume_free_bytes) ? `剩余 ${(host.backupvolume_free_bytes / 1024 ** 3).toFixed(1)} GiB / ${(host.backupvolume_total_bytes / 1024 ** 3).toFixed(0)} GiB · 快照值` : "外接备份目标可见") : escapeHTML(host.backupvolume_reason || "挂载状态尚未接入")}</p></article>
    <article class="summary-card"><div class="summary-label">摘要接入<span>SOURCES</span></div><div class="summary-number">${connected}<small>/ ${data.personas.length} 单元</small></div><p>${data.mode === "demo" ? "演示数据 · 合成示例" : "只读导出 · 未接入不推断"}</p></article>`;
}
function renderFleet() {
  const issuesOnly = $("#issues-only").checked;
  const personas = data.personas.filter((p) => !issuesOnly || health(p).kind !== "normal");
  $("#empty-filter").hidden = personas.length !== 0;
  $("#fleet").innerHTML = personas.map((p) => {
    const status = health(p);
    const metrics = [["runtime","运行","◈"],["memory","记忆","▤"],["backup","备份","↗"],["cleanup","清理","⌁"]].map(([key,label,icon]) => {
      const [value, tone] = componentValue(p,key);
      return `<div class="metric-row"><span class="metric-label"><span class="metric-icon">${icon}</span>${label}</span><span class="metric-value ${tone}">${escapeHTML(value)}</span></div>`;
    }).join("");
    return `<article class="persona-card ${status.kind}" style="--persona:${p.color}"><div class="card-header"><div class="persona-identity">${avatar(p)}<div><h3 class="persona-name" style="margin:0">${p.name}</h3><div class="persona-english">${p.english.toUpperCase()}</div></div></div>${badge(status)}</div><div class="card-meta">${p.duty}<span>${p.generation ? `MAIN / G${p.generation}` : "MAIN / —"}</span></div><div class="metrics">${metrics}</div><div class="card-footer"><span>${p.sampled_at ? `采样 ${ageText(p.sampled_at)}` : "尚无健康采样"}</span><button data-detail="${p.id}" aria-label="查看${p.name}详情">查看详情<span>↗</span></button></div></article>`;
  }).join("");
}
function renderAttention() {
  const items = data.personas.filter((p) => p.connected && health(p).kind !== "normal");
  const missing = data.personas.filter((p) => !p.connected);
  let html = items.map((p) => `<div class="attention-row"><span class="attention-symbol">${health(p).kind === "warning" ? "!" : "◌"}</span><div class="attention-copy"><strong>${p.name} <span class="attention-label">/ ${health(p).label}</span></strong><p>${escapeHTML(health(p).reason)}</p></div><span class="attention-time">${ageText(p.sampled_at)}</span></div>`).join("");
  if (missing.length) html += `<div class="attention-row"><span class="attention-symbol muted-symbol">◌</span><div class="attention-copy"><strong>${missing.length} 个人格尚未接入摘要</strong><p>${missing.map((p) => p.name).join("、")}。未接入不等于离线。</p></div><span class="attention-label">待接入</span></div>`;
  if (!html) html = `<div class="attention-row"><span class="attention-symbol" style="color:var(--green)">✓</span><div class="attention-copy"><strong>当前没有需要处理的异常</strong><p>判断依据为各摘要的采样时间与组件结果。</p></div><span class="attention-label">ALL CLEAR</span></div>`;
  $("#attention").innerHTML = html;
}
function getSeries() { return data.personas.filter((p) => p.id !== "tester"); }
function getDates() {
  const all = getSeries().flatMap((p) => p.history.map((point) => point.date)).sort();
  if (!all.length) return [];
  const first = new Date(all[0]+"T12:00:00Z");
  const last = new Date(all.at(-1)+"T12:00:00Z");
  if (range !== "all") first.setTime(Math.max(first.getTime(), last.getTime()-(Number(range)-1)*86400000));
  const days = [];
  for (let date = new Date(first); date <= last; date.setUTCDate(date.getUTCDate()+1)) days.push(date.toISOString().slice(0,10));
  return days;
}
function samplingBins(dates, days) {
  const bins = [];
  for (let start=0; start<dates.length; start+=days) {
    const members = dates.slice(start,start+days);
    bins.push({dates:members, start:members[0], end:members.at(-1), position:start+(members.length-1)/2});
  }
  return bins;
}
function sampleHistory(history, bins, historyStart) {
  const byDate = new Map(history.map((point) => [point.date,point]));
  return bins.map((bin) => {
    const points = bin.dates.map((date) => historyStart && date < historyStart ? {count:null,kind:"not_born"} : byDate.get(date));
    const known = points.filter((point) => point && point.count !== null);
    const total = known.reduce((sum,point) => sum+point.count,0);
    const notBornDays = points.filter((point) => point?.kind === "not_born").length;
    const pendingDays = points.filter((point) => point?.count === null && point.kind !== "not_born").length;
    const missingDays = points.filter((point) => !point).length;
    return {count:known.length === bin.dates.length ? total/bin.dates.length : null,
            total, knownDays:known.length, days:bin.dates.length, missingDays, pendingDays, notBornDays,
            kind:known.some((point) => point.kind === "provisional") ? "provisional" :
                 known.some((point) => point.kind === "indexed") ? "indexed" : "complete"};
  });
}
function renderActivity() {
  chartDates = getDates();
  chartBins = samplingBins(chartDates,samplingDays);
  chartSeries = new Map(getSeries().map((persona) => [persona.id,sampleHistory(persona.history,chartBins,persona.history_start)]));
  $("#sampling-days").value = String(samplingDays);
  $("#sampling-value").textContent = `${samplingDays} 天`;
  $("#sampling-days").setAttribute("aria-valuetext",`${samplingDays} 天，${samplingDays === 1 ? "逐日原值" : "区间日均值"}`);
  $("#sampling-note").textContent = samplingDays === 1 ? "逐日原值；向右拖动可按多天日均值查看趋势。" :
    `从当前范围起点每 ${samplingDays} 天合为一点，绘制区间日均值；末段不足 ${samplingDays} 天按实际天数计算。缺失或待完成的区间留空。`;
  const set = new Set(chartDates);
  const allVisible = getSeries().every((p) => visible.has(p.id));
  const selected = getSeries().filter((p) => visible.has(p.id));
  $("#show-all-series").setAttribute("aria-pressed",String(allVisible));
  $("#focus-persona").innerHTML = '<option value="">选择人格…</option>' + getSeries().map((p) => `<option value="${p.id}">${escapeHTML(p.name)}</option>`).join("");
  $("#focus-persona").value = selected.length === 1 ? selected[0].id : "";
  $("#chart-title").textContent = allVisible ? "五人每日对话数总览" : selected.length === 1 ? `${selected[0].name} · 每日对话数` : `已选 ${selected.length} 人 · 同轴比较`;
  const available = getSeries().filter((p) => p.history.some((point) => set.has(point.date) && point.count !== null && (!p.history_start || point.date >= p.history_start)));
  $("#activity-coverage").textContent = data.mode === "demo" ? "五条合成曲线叠加于同一面板，仅用于审阅布局。" :
    `当前范围 ${available.length}/5 人有计数。${available.length < 5 ? "其余来源保留缺口；可切换右上角“演示布局”查看完整五线效果。" : "五人使用同一日期轴与计数轴。"}`;
  $("#activity-totals").innerHTML = getSeries().map((p) => {
    const points = p.history.filter((point) => set.has(point.date) && point.count !== null && (!p.history_start || point.date >= p.history_start));
    const total = points.reduce((sum, point) => sum+point.count,0);
    const provisional = points.some((point) => point.kind === "provisional");
    return `<div class="activity-total" style="--persona:${p.color}"><div class="activity-total-title">${p.name}</div><strong>${points.length ? number.format(total) : "—"}<small>条</small></strong><div class="range-info">${points.length ? `${points.length} 日有值${provisional ? " · 含暂定" : ""}` : "尚无计数数据"}</div></div>`;
  }).join("");
  $("#legend").innerHTML = getSeries().map((p) => `<button data-series="${p.id}" aria-pressed="${visible.has(p.id)}" class="${visible.has(p.id) ? "" : "off"}" style="--persona:${p.color}"><span class="line-key"></span>${p.name}${p.history.length ? "" : '<span class="no-data">未接入</span>'}</button>`).join("");
  $("#chart-scope").textContent = data.mode === "demo" ? "SYNTHETIC DATA" : "MAIN HISTORY";
  $("#chart-period").textContent = chartDates.length ? `${chartDates[0]} — ${chartDates.at(-1)}` : "暂无日期";
  renderChart();
  renderTurnScatter();
}
function coordinates() {
  const points = getSeries().filter((p) => visible.has(p.id)).flatMap((p) => chartSeries.get(p.id).filter((point) => point.count !== null));
  const max = Math.max(5,...points.map((point) => point.count));
  const step = Math.max(1, Math.ceil(max / 5 / 5) * 5);
  const top = step*5;
  const width = Math.max(260,$("#chart-wrap").clientWidth);
  const height = width < 600 ? 270 : 340;
  const left = 80, right = width-13, bottom = height-43;
  return {top, step, width, height, left, right, bottom,
          x:(index) => left+(chartBins[index]?.position ?? 0)*(right-left)/Math.max(1,chartDates.length-1),
          xDay:(index) => left+index*(right-left)/Math.max(1,chartDates.length-1),
          y:(value) => bottom-value*(bottom-20)/top};
}
function renderChart() {
  const {step,x,xDay,y,width,height,left,right,bottom} = coordinates();
  const svg = $("#chart");
  svg.setAttribute("viewBox",`0 0 ${width} ${height}`);
  let html = `<title>五人每日用户消息数${samplingDays > 1 ? ` · ${samplingDays} 天日均值` : ""}</title><desc>以英国时间03:00为日界；${samplingDays}天为一组，按实际天数求日均。缺口不填零，空心点表示包含暂定值。</desc>`;
  html += `<text class="chart-axis-title" transform="translate(16 ${(20+bottom)/2}) rotate(-90)" text-anchor="middle">${samplingDays > 1 ? "日均用户消息数" : "用户消息数"}（条／日）</text>`;
  for (let level=0;level<=5;level++) {
    const value = step*level;
    html += `<line class="chart-grid" x1="${left}" y1="${y(value)}" x2="${right}" y2="${y(value)}"/><text class="chart-axis" x="${left-11}" y="${y(value)+4}" text-anchor="end">${value}</text>`;
  }
  const ticks = Math.min(width < 600 ? 4 : 7,chartDates.length);
  for (let tick=0;tick<ticks;tick++) {
    const index = Math.round(tick*(chartDates.length-1)/Math.max(1,ticks-1));
    html += `<text class="chart-axis" x="${xDay(index)}" y="${height-13}" text-anchor="${tick===0 ? "start" : tick===ticks-1 ? "end" : "middle"}">${chartDates[index].slice(5).replace("-"," / ")}</text>`;
  }
  for (const persona of getSeries().filter((p) => visible.has(p.id))) {
    const points = chartSeries.get(persona.id);
    let path = "";
    let previous = false;
    let circles = "";
    points.forEach((point,index) => {
      if (!point || point.count === null) { previous=false;return; }
      path += `${previous ? "L" : "M"}${x(index).toFixed(1)},${y(point.count).toFixed(1)} `;
      const provisional = point.kind === "provisional";
      if (chartBins.length<=31 || provisional) circles += `<circle cx="${x(index)}" cy="${y(point.count)}" r="${provisional ? 4.5 : 2.8}" fill="${provisional ? "var(--panel)" : persona.color}" stroke="${persona.color}" stroke-width="${provisional ? 1.8 : 0}"/>`;
      previous=true;
    });
    html += `<g data-curve="${persona.id}"><path d="${path}" fill="none" stroke="${persona.color}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>${circles}</g>`;
  }
  const hasValues = getSeries().some((p) => visible.has(p.id) && chartSeries.get(p.id).some((point) => point.count !== null));
  if (!hasValues) html += `<text x="${width/2}" y="${height/2}" text-anchor="middle" fill="var(--muted)" font-size="13">当前范围没有可绘制的计数</text>`;
  html += `<line id="hover-line" x1="0" x2="0" y1="20" y2="${bottom}" stroke="#87956d" stroke-dasharray="4 4" visibility="hidden"/>`;
  svg.innerHTML = html;
  $("#chart-tooltip").hidden = true;
  tooltipPinned = false;
  tooltipIndex = -1;
}
function showTooltip(index) {
  if (!chartBins.length) return;
  tooltipIndex = Math.max(0,Math.min(chartBins.length-1,index));
  const bin = chartBins[tooltipIndex];
  const {x} = coordinates();
  const line = $("#hover-line");
  line.setAttribute("x1",x(tooltipIndex));line.setAttribute("x2",x(tooltipIndex));line.setAttribute("visibility","visible");
  const tooltip = $("#chart-tooltip");
  tooltip.innerHTML = `<div class="tooltip-date">${bin.start}${bin.end !== bin.start ? ` — ${bin.end}` : ""}<span class="tooltip-detail">${samplingDays === 1 ? "03:00 起" : `${bin.dates.length} 个记忆日 · 日均 条/日`}</span></div>`+getSeries().filter((p) => visible.has(p.id)).map((p) => {
    const point = chartSeries.get(p.id)[tooltipIndex];
    const note = point.notBornDays ? (point.notBornDays === point.days ? "尚未诞生" : "跨越诞生日期") : point.pendingDays ? "统计待完成" : point.missingDays ? "无数据" : point.kind === "provisional" ? "含暂定" : point.kind === "indexed" ? "索引值" : "已闭日";
    const detail = samplingDays > 1 ? `<span class="tooltip-detail">${point.count === null ? "已知合计" : "合计"} ${number.format(point.total)} 条 · ${point.knownDays}/${point.days} 日有值${point.notBornDays ? ` · 尚未诞生 ${point.notBornDays} 日` : ""}${point.missingDays ? ` · 缺失 ${point.missingDays} 日` : ""}${point.pendingDays ? ` · 待完成 ${point.pendingDays} 日` : ""}${point.days < samplingDays ? " · 末段" : ""}</span>` : "";
    return `<div class="tooltip-row" style="--persona:${p.color}"><span><i></i>${p.name}</span><span><b>${point.count === null ? "—" : dailyNumber.format(point.count)}</b> <span class="tooltip-kind">${note}</span>${detail}</span></div>`;
  }).join("");
  tooltip.hidden = false;
  const width = $("#chart-wrap").clientWidth;
  tooltip.style.left = Math.max(3,Math.min(width-tooltip.offsetWidth-3,x(tooltipIndex)+12))+"px";
}
function renderDetail(id) {
  const p = data.personas.find((persona) => persona.id===id);
  const d = p.details;
  const pairs = p.connected ? [
    ["健康采样",dateText(p.sampled_at)+" · "+ageText(p.sampled_at)],
    ["摘要生成",dateText(p.collected_at || data.generated_at)],
    ...(p.history_start ? [["诞生日期",p.history_start]] : []),
    ["GUI 阶段",p.components.runtime.gui_phase],
    ["main 绑定一致",p.components.runtime.binding_matches === true ? "是" : "未确认"],
    ["main 代际",p.generation], ["thread ID",d.thread_id], ["固定 backend",d.backend_version], ["设施制品",d.release],
    ["维护结果",d.maintenance_status], ["当前维护阶段",d.active_component || "空闲"],
    ["维护完成",dateText(d.last_maintenance_at)], ["重试次数",d.retry_count ?? "未知"], ["下次重试",d.next_retry_at ? dateText(d.next_retry_at) : "无已安排重试"],
    ["备份说明",p.components.backup.reason || p.components.backup.status],
    ["备份覆盖至",p.components.backup.through],
  ] : [["接入状态",p.reason]];
  const platform = d.platforms?.length ? `<h3 class="detail-section">平台处理记录</h3><p class="detail-note">累计状态计数，不代表当前平台连接健康。</p><dl class="detail-list">${d.platforms.map((item) => `<dt>${escapeHTML(item.platform)}</dt><dd>${escapeHTML(item.state)} · ${item.count}</dd>`).join("")}</dl>` : "";
  const issues = p.issues.length ? `<h3 class="detail-section">读取说明</h3>${p.issues.map((item) => `<p class="detail-note"><strong>${escapeHTML(item.source)}</strong> · ${escapeHTML(item.message)}</p>`).join("")}` : "";
  $("#detail-body").innerHTML = `<div class="detail-header" style="--persona:${p.color}">${avatar(p)}<div><h2 id="detail-title">${p.name}</h2><p>${p.english} · ${p.duty}</p></div>${badge(health(p))}</div><dl class="detail-list">${pairs.map(([label,value]) => `<dt>${label}</dt><dd>${escapeHTML(value)}</dd>`).join("")}</dl>${platform}${issues}`;
}
function renderBanner() {
  if (isDiagramPage()) {
    $("#mode-pill").textContent = "静态图示";
    return;
  }
  const banner = $("#source-banner");
  banner.className = "source-banner"+(offline ? " offline" : data?.mode === "demo" ? " demo" : "");
  if (offline) {
    banner.innerHTML = `<span class="banner-tag">DISCONNECTED</span>摘要连接中断。${data ? `当前保留 ${dateText(data.generated_at)} 的数据，不能据此判断实时健康。` : "尚未取得数据，请重试。"}`;
  } else if (data?.mode === "demo") {
    banner.innerHTML = '<span class="banner-tag">DEMO</span>演示模式：状态、异常和曲线全部为合成示例，不代表实际运行。';
  } else if (data) {
    banner.innerHTML = `<span class="banner-tag">SNAPSHOT</span>真实只读快照 · ${data.personas.filter((p) => p.connected).length}/6 已接入 · ${dateText(data.generated_at)} 生成。刷新只读取已导出的摘要。`;
  } else {
    banner.textContent = "正在读取摘要…";
  }
  $("#mode-pill").textContent = offline ? "连接中断" : data?.mode === "demo" ? "演示模式" : "只读快照";
}
function render() {
  renderBanner();
  if (isDiagramPage() || !data) return;
  renderSummary();renderFleet();renderAttention();renderActivity();
  $("#footer-update").textContent = `摘要 ${ageText(data.generated_at)}${data.collection_ms !== null ? ` · 采集 ${data.collection_ms} ms` : ""}`;
  if (detailId && $("#detail-dialog").open) renderDetail(detailId);
}
function setPage(value) {
  const previousPage = page;
  page = value;
  const diagram = isDiagramPage();
  $("#overview-page").hidden = value !== "overview";
  $("#activity-page").hidden = value !== "activity";
  for (const id of diagramPages) $(`#${id}-page`).hidden = value !== id;
  $("body").classList.toggle("diagram-view", diagram);
  $("#source-banner").hidden = diagram;
  $(".page-heading").hidden = diagram;
  $(".page-footer").hidden = diagram;
  document.querySelectorAll("[data-page]").forEach((link) => {
    link.classList.toggle("active",link.dataset.page === value);
    if (link.dataset.page === value) link.setAttribute("aria-current","page"); else link.removeAttribute("aria-current");
  });
  const titles = {overview:"运行总览", activity:"对话活动", architecture:"架构总览", system:"S System", pathway:"P Pathway", coding:"C Coding", research:"R Research"};
  $("#breadcrumb-title").textContent = titles[value];
  $("#page-title").innerHTML = `${titles[value]}<span class="heading-dot">.</span>`;
  $("#eyebrow").innerHTML = value === "overview" ? 'SYSTEM OVERVIEW <span>01 / 04</span>' : 'CONVERSATION ACTIVITY <span>02 / 04</span>';
  $("#page-subtitle").textContent = value === "overview" ? "六个独立运行单元，一个清晰的视野。" : "把每一天的交流，放在同一条时间轴上。";
  if (diagramPages.some(id => id !== value && document.fullscreenElement === $(`#${id}-page`))) {
    document.exitFullscreen().catch(error => showFullscreenError(error, previousPage));
  }
  if (diagram) {
    if (refreshTimer !== null) clearInterval(refreshTimer);
    refreshTimer = null;
  } else {
    if (refreshTimer === null) refreshTimer = setInterval(refresh, 15000);
    if (isDiagramPage(previousPage)) refresh();
  }
  render();
}
function showFullscreenError(error, id) {
  $(`#${id}-status`).textContent = "浏览器未允许切换全屏。";
  console.error(`${id} fullscreen request failed:`, error);
}
for (const id of diagramPages) {
  $(`#${id}-fullscreen`).hidden = !document.fullscreenEnabled;
  $(`#${id}-fullscreen`).addEventListener("click", async () => {
    $(`#${id}-status`).textContent = "";
    try {
      if (document.fullscreenElement === $(`#${id}-page`)) await document.exitFullscreen();
      else await $(`#${id}-page`).requestFullscreen();
    } catch (error) {
      showFullscreenError(error, id);
    }
  });
}
document.addEventListener("fullscreenchange", () => {
  for (const id of diagramPages) {
    $(`#${id}-status`).textContent = "";
    const active = document.fullscreenElement === $(`#${id}-page`);
    $(`#${id}-fullscreen`).textContent = active ? "退出全屏" : "全屏演示";
    $(`#${id}-fullscreen`).setAttribute("aria-pressed", String(active));
  }
});
async function refresh() {
  if (loading || isDiagramPage()) return;
  loading = true;$("#refresh").disabled = true;$("#source-mode").disabled = true;
  try {
    let next;
    const embedded = document.getElementById("embedded-data");
    if (embedded) {
      next = JSON.parse(embedded.textContent)[source];
      if (source === "demo") {
        const delta = Date.now()-Date.parse(next.generated_at);
        const shift = (object) => {
          for (const [key,value] of Object.entries(object)) {
            if (value && typeof value === "object") shift(value);
            else if (typeof value === "string" && key.endsWith("_at") && value.includes("T") && Number.isFinite(Date.parse(value))) object[key]=new Date(Date.parse(value)+delta).toISOString();
          }
        };
        shift(next);
      }
    } else {
      const response = await fetch(source === "demo" ? "/api/demo" : "/api/summary", {cache:"no-store",signal:AbortSignal.timeout(6000)});
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      next = await response.json();
    }
    if (next.schema !== 1 || !Array.isArray(next.personas) || next.mode !== source) throw new Error("Invalid snapshot contract");
    data = next;offline = false;
  } catch (error) {
    offline = true;
  } finally {
    loading = false;$("#refresh").disabled = false;$("#source-mode").disabled = false;render();
  }
}
$("#source-mode").addEventListener("change",(event) => {
  source = event.target.value;
  // Never keep synthetic values on screen while a real-data request fails.
  data = null;$("#fleet").innerHTML="";$("#summary").innerHTML="";$("#attention").innerHTML="";$("#activity-totals").innerHTML="";$("#chart").innerHTML="";$("#legend").innerHTML="";
  $("#chart-tooltip").hidden=true;$("#source-banner").textContent="正在切换数据来源…";
  renderTurnScatter();
  refresh();
});
$("#refresh").addEventListener("click",refresh);
$("#issues-only").addEventListener("change",() => {if (data) renderFleet();});
$("#fleet").addEventListener("click",(event) => {
  const button = event.target.closest("[data-detail]");
  if (!button) return;
  detailId=button.dataset.detail;renderDetail(detailId);$("#detail-dialog").showModal();
});
$("#close-detail").addEventListener("click",() => $("#detail-dialog").close());
$("#detail-dialog").addEventListener("close",() => {detailId=null;});
$("#legend").addEventListener("click",(event) => {
  const button=event.target.closest("[data-series]");
  if (!button) return;
  const id=button.dataset.series;
  if (visible.has(id)) visible.delete(id);else visible.add(id);
  renderActivity();
});
$("#show-all-series").addEventListener("click",() => {visible=new Set(getSeries().map((p)=>p.id));renderActivity();});
$("#focus-persona").addEventListener("change",(event) => {
  if(event.target.value){visible=new Set([event.target.value]);renderActivity();}
});
$("#sampling-days").addEventListener("input",(event) => {
  samplingDays = Number(event.target.value);
  if(data)renderActivity();
});
document.querySelectorAll("[data-range]").forEach((button) => button.addEventListener("click",() => {
  range=button.dataset.range;document.querySelectorAll("[data-range]").forEach((item) => {item.classList.toggle("selected",item===button);item.setAttribute("aria-pressed",String(item===button));});if(data)renderActivity();
}));
function pointerBin(event) {
  const bounds=$("#chart").getBoundingClientRect(),{x}=coordinates();
  const position=event.clientX-bounds.left;
  return chartBins.reduce((nearest,bin,index) => Math.abs(x(index)-position)<Math.abs(x(nearest)-position) ? index : nearest,0);
}
$("#chart").addEventListener("pointermove",(event) => {showTooltip(pointerBin(event));});
$("#chart").addEventListener("pointerdown",(event) => {
  tooltipPinned=event.pointerType!=="mouse";
  showTooltip(pointerBin(event));
});
$("#chart").addEventListener("pointerleave",() => {if(!tooltipPinned){$("#chart-tooltip").hidden=true;$("#hover-line")?.setAttribute("visibility","hidden");}});
$("#chart").addEventListener("keydown",(event) => {
  if(["ArrowLeft","ArrowRight"].includes(event.key)) {event.preventDefault();showTooltip(tooltipIndex+(event.key==="ArrowLeft" ? -1 : 1));}
});
window.addEventListener("hashchange",() => setPage(pageFromHash()));
function tick() {$("#clock").textContent=new Intl.DateTimeFormat("en-GB",{timeZone:"Europe/London",day:"2-digit",month:"short",hour:"2-digit",minute:"2-digit",hour12:false}).format(new Date()).toUpperCase()+" / UK";}
new ResizeObserver(() => {if(data && page === "activity")renderChart();}).observe($("#chart-wrap"));
/* Numeric-only scatter; all data are precomputed outside the browser. */
let turnDrawn = [];
let turnIndex = -1;
let turnRange = "all";
let turnRadius = 3.2;
let turnOpacity = .75;
const turnClock = new Intl.DateTimeFormat("en-GB",{timeZone:"Europe/London",hourCycle:"h23",hour:"2-digit",minute:"2-digit",second:"2-digit"});

function turnHour(timestamp) {
  const parts=Object.fromEntries(turnClock.formatToParts(new Date(timestamp)).map(part=>[part.type,part.value]));
  return Number(parts.hour)+Number(parts.minute)/60+Number(parts.second)/3600;
}

function turnSelection() {
  const report = data?.turn_lengths;
  if (!report) return {report:null, points:[], start:null, end:null};
  const end = report.before_memory_day;
  const start = turnRange === "all" ? null : new Date(Date.parse(end+"T12:00:00Z")-Number(turnRange)*86400000).toISOString().slice(0,10);
  const points = report.personas.filter(p => p.connected && visible.has(p.id)).flatMap(persona =>
    persona.points.filter(point => (!start || point.memory_date >= start) && point.memory_date < end)
      .map(point => ({...point, persona:persona.id, name:persona.name, color:persona.color}))
  ).sort((a,b) => Date.parse(a.timestamp)-Date.parse(b.timestamp));
  return {report, points, start, end};
}

function turnGeometry(points, width, height, metric, logarithmic) {
  const left = 92, right = width-24, top = 22, bottom = height-44;
  let maximum = 1;
  for (const p of points) maximum=Math.max(maximum,p[metric]);
  const transform = value => logarithmic ? Math.log10(1+value) : value;
  const ymax = logarithmic ? Math.max(1,Math.ceil(transform(maximum))) : Math.ceil(maximum/5)*5;
  return {left,right,top,bottom,ymax,
    xHour:hour => left+hour/24*(right-left),
    x:stamp => left+turnHour(stamp)/24*(right-left),
    y:value => bottom-transform(value)/ymax*(bottom-top),
    inverse:value => logarithmic ? 10**value-1 : value};
}

function renderTurnScatter() {
  const canvas = $("#turn-canvas"), wrap = $("#turn-wrap");
  $("#turn-radius-value").textContent=turnRadius.toFixed(1)+" px";
  $("#turn-opacity-value").textContent=Math.round(turnOpacity*100)+"%";
  const {report,points,start,end} = turnSelection();
  const width = Math.max(260,wrap.clientWidth), height = width < 600 ? 320 : 390;
  const pixelRatio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width*pixelRatio);canvas.height = Math.round(height*pixelRatio);
  canvas.style.height = height+"px";
  const ctx = canvas.getContext("2d");
  ctx.setTransform(pixelRatio,0,0,pixelRatio,0,0);ctx.clearRect(0,0,width,height);
  turnDrawn=[];turnIndex=-1;$("#turn-tooltip").hidden=true;
  if (!report) {
    $("#turn-summary").textContent="未取得往返长度摘要。";
    $("#turn-quality").innerHTML="";$("#turn-legend").innerHTML="";
    $("#turn-period").textContent="—";$("#turn-export-time").textContent="—";
    return;
  }
  const connected=report.personas.filter(p=>p.connected);
  document.querySelectorAll("[data-turn-range]").forEach(button=>{
    const selected=button.dataset.turnRange===turnRange;
    button.classList.toggle("selected",selected);button.setAttribute("aria-pressed",String(selected));
  });
  const metric=$("#turn-metric").value || "total_chars", logarithmic=$("#turn-log").checked;
  const yTitle={total_chars:"双方总字数",user_chars:"用户字数",assistant_chars:"助手字数"}[metric]+"（字／轮）"+(logarithmic ? " · 对数轴" : "");
  const lengths=points.map(p=>p[metric]).sort((a,b)=>a-b);
  const median=lengths.length ? (lengths[Math.floor((lengths.length-1)/2)]+lengths[Math.floor(lengths.length/2)])/2 : null;
  $("#turn-summary").innerHTML=`<strong>${number.format(points.length)}</strong> 个往返 <span>· ${connected.length}/5 人已导出 · ${points.length ? `中位数 ${dailyNumber.format(median)} 字 · 最大 ${number.format(lengths.at(-1))} 字` : "当前筛选无样本"}${data.mode === "demo" ? " · 合成示例" : ""}</span>`;
  $("#turn-legend").innerHTML=report.personas.map(p=>`<button data-turn-series="${p.id}" aria-pressed="${visible.has(p.id)}" class="${visible.has(p.id) ? "" : "off"}" style="--persona:${p.color}"><span class="turn-key"></span>${escapeHTML(p.name)}${p.connected ? "" : '<span class="no-data">未导出</span>'}</button>`).join("");
  $("#turn-period").textContent=`${start || "全部已导出历史"} — ${end}（不含）· 英国 03:00 记忆日`;
  $("#turn-export-time").textContent=`统计摘要 ${dateText(report.generated_at)} · 刷新不重扫`;
  $("#turn-quality").innerHTML=`<table><thead><tr><th>人格</th><th>往返</th><th>纳入消息</th><th>cutoff 消息</th><th>断日</th></tr></thead><tbody>${report.personas.map(p=>`<tr><td>${escapeHTML(p.name)}</td>${p.connected ? `<td>${number.format(p.points.length)}</td><td>${number.format(p.quality.included_messages)}</td><td>${number.format(p.quality.cutoff_messages)}</td><td>${p.quality.gaps}</td>` : `<td colspan="4">${escapeHTML(p.reason)}</td>`}</tr>`).join("")}</tbody></table>`;
  canvas.setAttribute("aria-label",`单轮往返字数与一天中发生时刻散点图，横轴英国当地时间 00:00 至 24:00，纵轴${yTitle}，当前 ${points.length} 个样本。左右方向键查看样本。`);
  const g=turnGeometry(points,width,height,metric,logarithmic);
  ctx.save();ctx.translate(16,(g.top+g.bottom)/2);ctx.rotate(-Math.PI/2);
  ctx.font='14px system-ui, sans-serif';ctx.fillStyle="#485744";ctx.textAlign="center";ctx.textBaseline="middle";
  ctx.fillText(yTitle,0,0);ctx.restore();
  if(!points.length) {
    ctx.font='14px system-ui, sans-serif';ctx.fillStyle="#62705d";ctx.textAlign="center";
    ctx.fillText("当前范围没有完整往返",width/2,height/2);
    return;
  }
  ctx.font='13px ui-monospace, monospace';ctx.lineWidth=1;
  for(let level=0;level<=5;level++) {
    const t=g.ymax*level/5,y=g.bottom-t/g.ymax*(g.bottom-g.top);
    ctx.beginPath();ctx.moveTo(g.left,y);ctx.lineTo(g.right,y);ctx.strokeStyle="#d9dfd2";ctx.setLineDash([3,5]);ctx.stroke();
    ctx.fillStyle="#62705d";ctx.textAlign="right";
    ctx.fillText(number.format(Math.round(g.inverse(t))),g.left-10,y+4);
  }
  ctx.setLineDash([]);
  const ticks=width < 600 ? [0,6,12,18,24] : [0,3,6,9,12,15,18,21,24];
  for(const hour of ticks) {
    const x=g.xHour(hour);
    ctx.beginPath();ctx.moveTo(x,g.top);ctx.lineTo(x,g.bottom);ctx.strokeStyle="#e4e8df";ctx.stroke();
    ctx.textAlign="center";ctx.fillStyle="#62705d";
    ctx.fillText(String(hour).padStart(2,"0")+":00",x,height-14);
  }
  ctx.globalAlpha=turnOpacity;
  for(const point of points) {
    const x=g.x(point.timestamp),y=g.y(point[metric]);
    ctx.beginPath();ctx.arc(x,y,turnRadius,0,Math.PI*2);ctx.fillStyle=point.color;ctx.fill();
    turnDrawn.push({point,x,y});
  }
  ctx.globalAlpha=1;
}

function showTurn(index) {
  if(!turnDrawn.length) return;
  turnIndex=Math.max(0,Math.min(turnDrawn.length-1,index));
  const {point:p,x,y}=turnDrawn[turnIndex],tooltip=$("#turn-tooltip");
  const time=new Intl.DateTimeFormat("zh-CN",{timeZone:"Europe/London",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false}).format(new Date(p.timestamp));
  tooltip.innerHTML=`<div class="tooltip-date">${time} UK</div><strong style="color:${p.color}">${escapeHTML(p.name)}</strong><div class="tooltip-row"><span>用户 + 助手</span><b>${number.format(p.total_chars)} 字</b></div><div class="tooltip-row"><span>用户 / 助手</span><b>${number.format(p.user_chars)} / ${number.format(p.assistant_chars)}</b></div><p class="tooltip-detail">${p.user_messages} 条用户消息 + ${p.assistant_messages} 条助手消息<br>首条用户消息时间 · 来源精度 ${escapeHTML(p.time_precision)}<br>重建往返 ${turnIndex+1} / ${turnDrawn.length}</p>`;
  tooltip.hidden=false;
  tooltip.style.left=Math.max(0,Math.min($("#turn-wrap").clientWidth-tooltip.offsetWidth,x+12))+"px";
  tooltip.style.top=Math.max(0,y-80)+"px";
}

function nearestTurn(event) {
  const bounds=$("#turn-canvas").getBoundingClientRect();
  const x=event.clientX-bounds.left,y=event.clientY-bounds.top;
  let index=-1,distance=144;
  turnDrawn.forEach((p,i)=>{const d=(p.x-x)**2+(p.y-y)**2;if(d<distance){distance=d;index=i;}});
  if(index>=0)showTurn(index);else $("#turn-tooltip").hidden=true;
}
$("#turn-metric").addEventListener("change",renderTurnScatter);
$("#turn-log").addEventListener("change",renderTurnScatter);
$("#turn-radius").addEventListener("input",event=>{turnRadius=Number(event.target.value);renderTurnScatter();});
$("#turn-opacity").addEventListener("input",event=>{turnOpacity=Number(event.target.value)/100;renderTurnScatter();});
$("#turn-ranges").addEventListener("click",event=>{
  const button=event.target.closest("[data-turn-range]");if(!button)return;
  turnRange=button.dataset.turnRange;renderTurnScatter();
});
$("#turn-canvas").addEventListener("pointermove",nearestTurn);
$("#turn-canvas").addEventListener("pointerdown",nearestTurn);
$("#turn-canvas").addEventListener("pointerleave",()=>{$("#turn-tooltip").hidden=true;});
$("#turn-canvas").addEventListener("keydown",event=>{
  if(["ArrowLeft","ArrowRight"].includes(event.key)){event.preventDefault();showTurn(turnIndex+(event.key==="ArrowLeft" ? -1 : 1));}
});
$("#turn-legend").addEventListener("click",event=>{
  const button=event.target.closest("[data-turn-series]");if(!button)return;
  const id=button.dataset.turnSeries;if(visible.has(id))visible.delete(id);else visible.add(id);
  renderActivity();
});
new ResizeObserver(()=>{if(data && page==="activity")renderTurnScatter();}).observe($("#turn-wrap"));

tick();setPage(page);refresh();setInterval(tick,30000);
