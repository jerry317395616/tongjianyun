/* Frappe supplies root_element inside this Workspace block. */
(function mealHome(){
"use strict";
const root = root_element.querySelector(".tjy-food-home");
// Frappe's default workspace width is 900px. Scope the wider canvas to this mounted block.
root_element.host.dataset.tjyMealHome = "1";
if (!document.getElementById("tjy-meal-home-canvas")) {
  const sheet=document.createElement("style");
  sheet.id="tjy-meal-home-canvas";
  sheet.textContent="#page-Workspaces .layout-main:has([data-tjy-meal-home]){width:100%;max-width:1620px} #page-Workspaces .custom-block-widget-box:has([data-tjy-meal-home]){background:transparent;box-shadow:none}";
  document.head.append(sheet);
}
const pref = `tjy-meal-home/${frappe.session.user}`;
const icons = {
  spark:'<path d="m10 3 2.5 7L19 12l-6.5 2.5L10 21l-2.5-6.5L1 12l6.5-2.5L10 3ZM19 2v6m-3-3h6m-3 12v4m-2-2h4"/>',
  school:'<path d="m3 9 9-6 9 6M5 10v10h14V10M10 20v-5h4v5M9 10h.01M15 10h.01"/>',
  kitchen:'<path d="M4 15a8 8 0 0 1 16 0M2.5 17h19M5 20h14M12 5V3"/>',
  calendar:'<rect x="3.5" y="5" width="17" height="15" rx="2"/><path d="M7.5 3v4M16.5 3v4M4 10h16"/>',
  spoon:'<path d="M5 3v6a3 3 0 0 0 6 0V3M8 3v18M18 3c-3 3-4 7-3 10h3m0-10v18"/>',
  checklist:'<path d="M9 4H6a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2h-3"/><rect x="9" y="2.5" width="6" height="4" rx="1.5"/><path d="m8 14 2.5 2.5 5.5-6"/>',
  arrow:'<path d="M4 12h15m-5-5 5 5-5 5"/>', chevron:'<path d="m9 5 7 7-7 7"/>', down:'<path d="m6 9 6 6 6-6"/>',
  refresh:'<path d="M20 10a8 8 0 1 0 0 5M20 4v6h-6"/>',
  check:'<path d="m5 12 4.5 4.5L19 7"/>', clock:'<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3 2"/>',
  sunrise:'<path d="M3 17h18M6 14a6 6 0 0 1 12 0M12 3v3M3 9l2 1M21 9l-2 1M5 20h14"/>',
  apple:'<path d="M12 7c-3-3-8-1-8 4 0 4 3 10 6 9l2-.6 2 .6c3 1 6-5 6-9 0-5-5-7-8-4Zm0 0c0-2 1-4 4-5"/>',
  sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2"/>',
  cup:'<path d="M4 8h13v5a6 6 0 0 1-6 6H10a6 6 0 0 1-6-6Zm13 1h2a2.5 2.5 0 1 1-2 4M3 21h16M8 3v2m4-2v2"/>',
  moon:'<path d="M20.5 14a8.6 8.6 0 0 1-10.7-11A9.1 9.1 0 1 0 20.5 14Z"/>'
};
const slotIcons = {"早餐":"sunrise","早点":"apple","午餐":"sun","午点":"cup","晚餐":"moon"};
const icon = key => `<svg class="mh-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[key] || ""}</svg>`;
const esc = value => frappe.utils.escape_html(String(value ?? ""));
const dayLabels = ["周一","周二","周三","周四","周五","周六","周日"];
const dateLabel = day => day ? `${Number(day.slice(5,7))}月${Number(day.slice(8,10))}日` : "";
const stateTone = state => ({"已确认":"good","已日结":"good","已接收":"good","已确认零供餐":"good","供餐中":"current","已编排":"planned","待交接":"amber","待确认":"amber","待编排":"amber","待核对":"risk","已拒收":"risk","部分拒收":"risk"})[state] || "quiet";
const pill = state => `<span class="mh-pill mh-${stateTone(state)}"><i></i>${esc(state)}</span>`;
let model, requestId=0, queueFilter="all", taskArea="all", taskQuery="", expanded=false, historyExpanded=false, mealsExpanded=false, actions=[];
function actionButton(action, style="mh-link", prefix="",suffix="") {
  if (!action) return '<span class="mh-dash">—</span>';
  const id=actions.push(action)-1;
  return `<button type="button" class="${style}" data-action="${id}"${action.ariaLabel?` aria-label="${esc(action.ariaLabel)}"`:""}>${prefix}${esc(action.label)}${suffix}</button>`;
}
function option(v,label,current) {
  return `<option value="${esc(v)}"${current===v ? " selected" : ""}>${esc(label)}</option>`;
}
function filters() {
  const companies=model.companies;
  const selector=(key,label,ico,html)=>`<label class="mh-control">${icon(ico)}<select data-field="${key}" aria-label="${label}">${html}</select>${icon("down")}</label>`;
  const school=selector("company","选择园所","school",companies.map(c=>option(c,c,model.company)).join(""));
  const sites=model.sites.filter(s=>s.company===model.company);
  const schoolLabel=companies.length>1 ? school : model.company ? `<span class="mh-place">${icon("school")}${esc(model.company)}</span>` : "";
  const siteLabel=sites.length>1 ? selector("canteen","选择食堂","kitchen",sites.map(s=>option(s.name,s.canteen_name,model.canteen)).join("")) :
    sites.length===1 ? `<span class="mh-place">${icon("kitchen")}${esc(sites[0].canteen_name)}</span>` : "";
  if (!model.canteen) return schoolLabel ? `<div class="mh-toolbar">${schoolLabel}</div>` : "";
  return `<div class="mh-toolbar">${schoolLabel}${siteLabel}
    ${model.sites.length>1&&!model.class_only?selector("queue_scope","待办与已办范围","checklist",option("all","全部授权食堂",model.queue_scope)+option("canteen","当前食堂",model.queue_scope)):""}
    <div class="mh-date-tools"><label class="mh-control mh-date">${icon("calendar")}<span>${esc(model.date.slice(0,4))}年${dateLabel(model.date)}　${dayLabels[model.days.findIndex(d=>d.date===model.date)]||""}</span><input type="date" data-field="date" aria-label="供餐日期" value="${esc(model.date)}"></label>
    <button type="button" class="mh-today" data-cmd="today">今天</button></div></div>`;
}
function meals() {
  const rows=model.rows.map(r=>{
    const stopped=r.status==="已停供";
    const value=(n,pending=false)=>stopped||n==null ? `<span class="mh-dash">${!stopped&&pending ? "待确认":"—"}</span>` : esc(n);
    return `<tr class="${stopped?"mh-stopped":""}"><th scope="row"><span class="mh-slot">${icon(slotIcons[r.slot])}${esc(r.slot)}</span></th>
      <td class="mh-dish">${esc(r.menu || (r.status==="未编排"?"—":"尚未选菜"))}</td>${model.external ? "" : `<td class="mh-num" data-label="计划人数">${value(r.planned)}</td>`}
      <td class="mh-num" data-label="${model.external?"到园份数":"实供人数"}">${value(r.actual,!model.external&&r.status==="待确认")}</td><td class="mh-progress">${pill(r.status)}</td><td class="mh-rowaction">${actionButton(r.action)}</td></tr>`;
  }).join("");
  return `<section class="mh-panel mh-meals"><div class="mh-panel-head"><h2>${icon("spoon")}${model.date===model.today?"今日供餐":"当日供餐"}</h2><span class="mh-meta">${dateLabel(model.date)}</span></div>
    ${rows?`<div class="mh-scroll" tabindex="0" aria-label="餐次和供餐明细"><table><thead><tr><th>餐次</th><th>今日菜品</th>${model.external?"":"<th class='mh-num'>计划人数</th>"}<th class="mh-num">${model.external?"到园份数":"实供人数"}</th><th>进度</th><th class="mh-rowaction">操作</th></tr></thead><tbody>${rows}</tbody></table></div>`:
    `<div class="mh-empty">${icon("kitchen")}<strong>${esc(model.note || "当天暂无供餐安排")}</strong>${model.menu?actionButton(model.menu):""}</div>`}</section>`;
}
function account() {
  const name=frappe.boot.user?.full_name || frappe.session.user;
  return `<div class="mh-account"><span class="mh-avatar" aria-hidden="true">${esc(Array.from(name)[0])}</span><span><strong>${esc(name)}</strong><small>${esc((model.roles || []).join(" · "))}</small></span></div>`;
}
// The sidebar already applies module, role and user customizations. Use its links
// so a home shortcut opens the same scoped list or page as the sidebar.
const roleDestinations = [
  [["园务负责人"], ["Tongjianyun Meal Weekly Task", "Meal Planning Week", "Tongjianyun Canteen Receiving"]],
  [["班级教师"], ["Tongjianyun Meal Class Feedback", "Tongjianyun Meal Diet Handover"]],
  [["供应商门户"], ["Tongjianyun Canteen Delivery", "Tongjianyun Canteen Reconciliation"]],
  [["园务负责人"], ["Tongjianyun Meal Safety Check", "Tongjianyun Meal Companion", "Tongjianyun Canteen Finding"]],
  [["保健与食品安全员"], ["Tongjianyun Meal Safety Check", "Tongjianyun Canteen Finding", "Tongjianyun Food Sample"]],
  [["保健与食品安全员"], ["Tongjianyun Meal Diet Arrangement", "Tongjianyun Meal Diet Handover"]],
  [["园务负责人", "保健与食品安全员"], ["Meal Planning Week", "Tongjianyun Meal Weekly Task"]],
  [["园务负责人"], ["dish-recipe-review"]],
  [["园务负责人"], ["meal-menu-rules", "dish-recipe-review"]],
  [["采购经办员", "Purchase User", "Purchase Manager"], ["Material Request", "Request for Quotation", "Purchase Order"]],
  [["财务经办员", "Accounts User", "Accounts Manager"], ["Tongjianyun Canteen Reconciliation", "Tongjianyun Canteen Finance Request"]],
  [["库存主管", "厨房经办员"], ["Meal Kitchen Day", "Tongjianyun Canteen Receiving"]],
  [["现场验收员"], ["Tongjianyun Canteen Receiving", "Tongjianyun Canteen Delivery"]],
];
function businessLinks() {
  const shell = "膳食与食堂";
  const items = (frappe.boot.module_sidebars?.[shell]?.items || [])
    .filter(item => item.type === "Link" && ["DocType", "Page", "Report"].includes(item.link_type));
  const roles = new Set(frappe.user_roles || []);
  const preferred = roleDestinations.filter(([group]) => group.some(role => roles.has(role)))
    .flatMap(([, targets]) => targets);
  const preferredItems = preferred.map(target => items.find(item => item.link_to === target)).filter(Boolean);
  const entries = (preferredItems.length ? [...new Set(preferredItems)] : items).slice(0, 3);
  const links = entries.map(item => {
    const href = frappe.ui.sidebar_item.get_route(item, false, shell);
    return href ? `<a href="${esc(href)}">${esc(item.label)}${icon("arrow")}</a>` : "";
  }).join("");
  return links ? `<nav class="mh-business-links" aria-label="岗位业务入口">${links}</nav>` : "";
}
function openingStatus() {
  const info=model.opening;
  if (!info) return {steps:[], pending:[], completed:[]};
  const steps=[info.canteen,info.canteen_credentials,info.worker_health,info.menu,info.supplier,info.credential,info.policy].filter(Boolean);
  const completed=steps.filter(step=>step.done);
  const pending=steps.filter(step=>!step.done).map(step=>({
    ...step,
    waiting:Boolean(step.waiting_for || !step.action),
    waiting_for:step.waiting_for || (!step.action ? step.status : ""),
    peek:step===info.canteen ? info.inactive : null,
  }));
  return {steps,pending,completed};
}
function openingProgress(opening) {
  if (!opening.pending.length) return "";
  return `<section class="mh-opening-progress" aria-label="本园开办进度">
    <strong>${icon("checklist")}本园开办</strong><div><div class="mh-opening-count"><span>开办已完成</span>
    <b>${opening.completed.length} / ${opening.steps.length} 项</b></div>
    <progress aria-label="已完成开办事项" value="${opening.completed.length}" max="${opening.steps.length}"></progress></div></section>`;
}
function queueRow(task, first) {
  const late=!task.waiting && task.deadline && task.date && task.date<model.today;
  const source=task.action && frappe.tjyMealDesk?.flowSource(task.action);
  const context=task.context?.rows || [];
  const more=source || context.length || task.peek;
  const primary=first && !task.waiting && Boolean(task.action);
  const title=task.waiting && task.action ? actionButton({...task.action,label:task.title},"mh-task-link") : esc(task.title);
  return `<li class="mh-task${primary?" mh-next":""}">
    <span class="mh-task-symbol${task.waiting?" mh-is-waiting":late?" mh-overdue":""}">${icon(task.waiting?"clock":late?"calendar":"checklist")}</span>
    <div class="mh-task-text"><h3>${title}</h3>${late || task.detail?`<p>${late?`<b>已逾期 · ${dateLabel(task.date)}</b> `:""}${esc(task.detail || "")}</p>`:""}</div>
    ${task.waiting?`<span class="mh-wait-tag">${esc(task.waiting_for || "等后续处理")}</span>`:
      task.action?actionButton(task.action,primary?"mh-row-btn mh-primary":"mh-row-btn","",primary?icon("arrow"):""):""}
    ${more?`<details class="mh-task-more"><summary>查看办理依据</summary>
      ${context.length?`<dl>${context.map(([label,value])=>`<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`).join("")}</dl>`:""}
      ${source?actionButton({...source,kind:"source-flow",label:"来源流程"},"mh-link"):""}
      ${task.peek?actionButton(task.peek,"mh-link"):""}</details>`:""}</li>`;
}
function queue(opening) {
  const todos=model.todos || [], pending=model.waiting || [];
  const queued=[...todos,...pending], matched=new Set();
  const setup=opening.pending.map(step=>{
    const action=step.action;
    const row=queued.find(({action:other})=>{
      if (!action || !other || action.doctype!==other.doctype || action.kind!==other.kind) return false;
      if (action.kind==="form") return action.name===other.name;
      return action.kind==="opening-new" && action.doctype==="Tongjianyun Meal Term Project"
        && action.defaults.company===other.defaults.company
        && action.defaults.canteen===other.defaults.canteen;
    });
    if (row) matched.add(row);
    return row || step;
  });
  const entries=[...setup,...queued.filter(row=>!matched.has(row))];
  const areaLabels={setup:"开园准备",school:"班级反馈",safety:"食品安全",buying:"采购配送",stock:"库存验收",kitchen:"供餐执行",accounts:"财务对账",schedule:"食谱编排",history:"历史排期"};
  const area=t=>setup.includes(t)?"setup":areaLabels[t.group]?t.group:"kitchen";
  const areas=[...new Set(entries.map(area))];
  if(!areas.includes(taskArea)) taskArea="all";
  const options=areas.length>1?'<select class="mh-area" aria-label="筛选待办业务">'+option("all","全部业务",taskArea)+areas.map(key=>option(key,areaLabels[key],taskArea)).join("")+'</select>':"";
  const scoped=entries.filter(t=>taskArea==="all" || area(t)===taskArea);
  const mine=scoped.filter(t=>!t.waiting);
  const waiting=scoped.filter(t=>t.waiting);
  const review=mine.filter(t=>/审核|复核|审批/.test(t.action?.label || t.title) || /^(审核|复核|审批)/.test(t.title));
  const late=mine.filter(t=>t.deadline && t.date && t.date<model.today).sort((a,b)=>a.date.localeCompare(b.date));
  const currentFirst=rows=>[...rows.filter(t=>t.group!=="history"),...rows.filter(t=>t.group==="history")];
  const alerts=scoped.filter(t=>t.alert);
  const groups={mine:currentFirst(mine),waiting,review,late,alerts,all:currentFirst([...mine,...waiting])};
  const all=groups[queueFilter].filter(t=>[t.title,t.detail,t.waiting_for,t.action?.label].join(" ").toLowerCase().includes(taskQuery.trim().toLowerCase()));
  const shown=expanded?all:all.slice(0,6);
  const filter=(key,label,count)=>`<button type="button" data-cmd="${key}" aria-pressed="${queueFilter===key}" class="mh-queue-tab">${label} <b>${count}</b></button>`;
  const empty=taskQuery?"没有匹配的待办":model.class_only&&queueFilter==="all"?"当日暂无可继续填写的草稿":queueFilter==="review"?"暂无待审核事项":queueFilter==="late"?"暂无逾期事项":queueFilter==="mine"?"暂无待你办理的事项":queueFilter==="waiting"?"暂无等待中的事项":"暂无待办理事项";
  return `<section class="mh-panel mh-todos" aria-label="待办理事项">
    <div class="mh-panel-head"><h2>${icon("checklist")}待办理</h2>${options}<input type="search" class="mh-search" aria-label="搜索待办" value="${esc(taskQuery)}" placeholder="搜索事项、单号"></div>
    <div class="mh-queue-tabs" role="group" aria-label="按办理状态筛选">${filter("all","全部",mine.length+waiting.length)}
    ${filter("mine","待我办",mine.length)}${filter("review","待我审核",review.length)}${filter("waiting","等待中",waiting.length)}${filter("late","已逾期",late.length)}${alerts.length||queueFilter==="alerts"?filter("alerts","食安与提醒",alerts.length):""}</div>
    ${shown.length?`<ul class="mh-worklist">${shown.map((task,i)=>queueRow(task,i===0)).join("")}</ul>`:
      `<div class="mh-empty"><strong>${empty}</strong></div>`}
    ${all.length>6?`<button type="button" class="mh-more" data-cmd="expand" aria-expanded="${expanded}">${expanded?"收起":`查看全部 ${all.length} 项`}${icon("down")}</button>`:""}</section>`;
}
function completed(opening) {
  const recent=model.completed || [];
  const setup=opening.pending.length ? opening.completed : [];
  const settledSetup=opening.pending.length ? [] : opening.completed;
  const shown=historyExpanded?recent:recent.slice(0,5);
  const row=task=>`<li>${icon("check")}<div><h3>${esc(task.title)}</h3>
    <p>${esc([task.at?`${dateLabel(task.at)} ${task.at.slice(11,16)}`:"",task.status,task.detail].filter(Boolean).join(" · "))}</p></div>
    ${task.action?actionButton({...task.action,label:"查看",ariaLabel:`查看${task.title}`},"mh-link"):""}</li>`;
  const count=setup.length+recent.length;
  return `<section class="mh-panel mh-completed" aria-label="已办结事项">
    <div class="mh-panel-head"><h2>${icon("check")}已办结 <span class="mh-meta">${count} 项</span></h2>
    ${!setup.length?`<span class="mh-meta">${model.class_only?esc(dateLabel(model.date)):"近 "+esc(model.history_days || 7)+" 天"}</span>`:""}</div>
    ${setup.length?`<ul class="mh-history-list">${setup.map(row).join("")}</ul>`:""}
    ${shown.length?`${setup.length?`<div class="mh-history-label">近 ${esc(model.history_days || 7)} 天</div>`:""}
      <ul class="mh-history-list">${shown.map(row).join("")}</ul>`:""}
    ${count?"":`<div class="mh-empty"><strong>${model.class_only?"当日暂无已提交记录":"近期暂无办结记录"}</strong></div>`}
    ${recent.length>5?`<button type="button" class="mh-more" data-cmd="expand-history" aria-expanded="${historyExpanded}">${historyExpanded?"收起":"查看全部已办记录"}${icon("down")}</button>`:""}
    ${settledSetup.length?`<details class="mh-setup-history"><summary>本园开办记录 · ${settledSetup.length} 项</summary><ul class="mh-history-list">${settledSetup.map(row).join("")}</ul></details>`:""}</section>`;
}
function calendar() {
  if (!model.days.length) return "";
  const tiles=model.days.map((d,i)=>`<button type="button" data-date="${esc(d.date)}" class="mh-day ${d.date===model.date?"mh-selected":""}" aria-pressed="${d.date===model.date}" aria-label="${esc(d.date+" "+dayLabels[i]+" "+d.status)}"><span class="mh-day-name">${dayLabels[i]}${d.date===model.today?'<b class="mh-now">今</b>':""}</span><span class="mh-day-date">${d.date.slice(5).replace("-",".")}</span>${pill(d.status)}</button>`).join("");
  return `<section class="mh-panel mh-week"><div class="mh-panel-head"><h2>${icon("calendar")}本周供餐 <span class="mh-meta">${dateLabel(model.days[0].date)} – ${dateLabel(model.days[6].date)}</span></h2><button type="button" class="mh-link" data-cmd="flow">查看总流程</button>${model.menu?actionButton(model.menu,"mh-link","",icon("arrow")):""}</div>
    <div class="mh-days">${tiles}</div></section>`;
}
function roleChecks() {
  const rows=model.coverage || [];
  if (!rows.length) return "";
  const missing=rows.filter(row=>!row.count);
  return `<details class="mh-coverage">
    <summary>${icon("school")} 岗位检查 <span class="${missing.length?"mh-gap":""}">${missing.length?esc(missing.map(r=>r.role).join("、"))+" 待确认":"已配置 "+rows.length+" 类岗位"}</span>${icon("down")}</summary>
    <div class="mh-role-grid">${rows.map(row=>`<div><b>${esc(row.role)}</b><strong class="${row.count?"":"mh-gap"}">${row.count?row.count+" 个账号":"未配专岗"}</strong><p>${esc(row.duty)}</p></div>`).join("")}</div>
    <p>按本园启用的系统账号和明确分配的角色统计，含兼岗。请由管理员在用户管理中核对岗位、园所及食堂权限。缺少专岗不等于无人能办理。</p>
  </details>`;
}

function controlDay(view) {
  if(model.date!==model.today || !["readiness","forecast","issues"].includes(view)) return model.date;
  const day=new Date(model.today+"T00:00:00Z");
  day.setUTCDate(day.getUTCDate()+1);
  return day.toISOString().slice(0,10);
}
function controlStrip() {
  if (!model.canteen || !model.controls?.readiness) return "";
  const labels={issues:"clock",station:"kitchen",forecast:"calendar",settlement:"checklist",director:"school"};
  const date=controlDay("readiness");
  return `<section class="mh-pulse" aria-label="供餐工作">
    <button class="mh-overview" type="button" data-control="readiness">
      <span class="mh-symbol">${icon("checklist")}</span><span><b>${model.date===model.today?"明日":""}供餐准备 · ${esc(dateLabel(date))}</b>
      <span data-snapshot aria-live="polite">正在核对…</span></span>${icon("chevron")}</button>
    <nav>${Object.entries(model.controls).filter(([key])=>key!=="readiness").map(([key,label])=>
      `<button type="button" data-control="${esc(key)}">${icon(labels[key])}${esc(label)}</button>`).join("")}</nav>
    </section>`;
}
async function hydrateStrip(board) {
  const target=()=>root.querySelector("[data-snapshot]");
  if(!target()) return;
  if (!board.daily) {
    board.daily=frappe.call({method:"tongjianyun.canteen_ops.operations_center.readiness",
      args:{canteen:board.canteen,date:controlDay("readiness")},type:"POST"}).then(r=>r.message).catch(()=>null);
  }
  const data=await board.daily;
  if(model!==board || !target()) return;
  if(!data?.counts){target().textContent="查看准备清单";return;}
  const {ready,total,blocked,review,later,skipped}=data.counts;
  const urgent=data.rows.find(r=>r.state==="需处理") || data.rows.find(r=>r.state==="待核对");
  target().innerHTML=total?`已核对 ${ready} 项${blocked?` · <em>${blocked} 需处理</em>`:""}${review?` · <em>${review} 待核对</em>`:""}${later?" · "+later+" 未到时间":""}${skipped?" · "+skipped+" 无需办理":""}`:"暂无可见检查项";
  if(urgent) {
    const label=document.createElement("span");
    label.className="mh-priority";
    label.textContent="先核对 · "+urgent.title;
    label.title=urgent.note;
    target().append(label);
    target().closest("button").title=urgent.title+" · "+urgent.note;
  }
}
async function openControl(view,date=controlDay(view)) {
  const board=model;
  if(!board.controls?.[view]) return frappe.show_alert("当前岗位暂无法打开该功能");
  const component={forecast:"supply_outlook",director:"director_board",station:"kitchen_station"}[view];
  const scripts=view==="station"?[component]:["operations_center",component].filter(Boolean);
  const asset=(file,ext)=>`/assets/tongjianyun/${ext}/${file}.${ext}?v=20261213.3.${ext}`;
  try {
    await frappe.require(scripts.flatMap(file=>[asset(file,"js"),asset(file,"css")]));
    if(board!==model || !root.isConnected) return;
    const {canteen,controls,topics}=board;
    if(view==="station") return await frappe.tjyKitchenStation.open({canteen,date,act});
    const site=board.sites.find(s=>s.name===canteen)?.canteen_name || board.company;
    await frappe.tjyOperations.open({view,date,canteen,site,controls,topics,act,askAI:openAssistant});
  } catch (err) {
    if(err instanceof Error) console.error(err);
    frappe.show_alert({message:"打开未完成，请刷新工作台后重试",indicator:"orange"});
  }
}

function openAssistant(initialTopic="today", initialDate=model.date) {
  const canteen=model.canteen, topics=model.topics;
  if (!canteen || !topics || root.querySelector(".mh-assist")) return;
  const dialog=document.createElement("dialog");
  dialog.className="mh-assist";
  dialog.setAttribute("aria-label","园务助手");
  const site=model.sites.find(s=>s.name===canteen);
  dialog.innerHTML=`<header><div><h2>${icon("spark")} 园务助手</h2><span>${esc(site?.canteen_name || model.company)}</span></div>
      <button type="button" data-close aria-label="关闭助手">×</button></header>
    <div class="mh-body">
      <form class="mh-question"><input type="search" maxlength="160" aria-label="业务问题" placeholder="${model.class_only?"例如，今天班级考勤如何？":"例如，明天备料够吗？"}" autocomplete="off">
        <button type="submit" class="mh-row-btn mh-primary">查询</button></form>
      <div class="mh-presets">${Object.entries(topics).map(([k,label])=>`<button type="button" class="mh-queue-tab" data-topic="${esc(k)}">${esc(label)}</button>`).join("")}</div>
      <div class="mh-date-line"><label>查询日期 <input type="date" value="${esc(model.date)}"></label><button type="button" class="mh-link" data-now>今天</button></div>
      <section class="mh-answer" aria-live="polite"></section>
      <section class="mh-output" aria-live="polite"></section>
    </div><footer><span></span><button type="button" class="mh-row-btn mh-primary" data-run disabled>生成解读</button></footer>`;
  root.append(dialog);
  const $=key=>dialog.querySelector(key);
  const body=$(".mh-answer"), output=$(".mh-output"), run=$("[data-run]"), question=$("input[type=search]"), date=$("input[type=date]");
  let request=0, current=null, selected="today", resultText="";
  const rpc=async (method,args)=>(await frappe.call({type:"POST",method:"tongjianyun.canteen_ops.flow_assistant."+method,args})).message;
  const live=version=>version===request && dialog.isConnected;
  const status=text=>$("footer span").textContent=text;
  async function query(topic, text="") {
    const version=++request;
    current=null;
    run.disabled=true;
    resultText="";
    output.textContent="";
    status("先在园内系统查询，仅显示本岗位可见的资料。");
    body.textContent="正在核对业务记录…";
    if (!text) question.value="";
    try {
      const report=await rpc("preview",{canteen,topic,date:date.value,question:text});
      if (!live(version)) return;
      current=report;
      selected=report.topic;
      date.value=report.date;
      dialog.querySelectorAll("[data-topic]").forEach(el=>el.setAttribute("aria-pressed",String(el.dataset.topic===selected)));
      const draft=["week","buy","menu","kitchen","safety","readiness","issues","forecast","accounts"].includes(selected);
      run.textContent=draft?"生成草稿":"生成解读";
      body.innerHTML=`<h3>${esc(report.title)} <small>${esc(report.period)}</small> ${selected==="week"?'<button type="button" data-print-brief class="mh-link">打印图文周报</button>':""}</h3>
        <dl class="mh-numbers">${Object.entries(report.facts).map(([name,n])=>`<div><dt>${esc(name)}</dt><dd>${esc(n)}</dd></div>`).join("")}</dl>
        <p>${esc(report.note)}</p>
        ${report.lines?.length?`<details class="mh-lines" open><summary>园内明细 · 仅本地展示</summary><ul>${report.lines.map(line=>`<li>${esc(line)}</li>`).join("")}</ul></details>`:""}
        ${report.sources.length?`<h4>业务依据与办理</h4><div class="mh-refs">${report.sources.map((a,i)=>`<button type="button" data-ref="${i}">${esc(a.label)}${icon("chevron")}</button>`).join("")}</div>`:""}`;
      run.disabled=!report.available;
      status(report.available?"点击生成，仅将上述汇总数字和期间交给 DeepSeek。内容供复核，不会自动办理。":"当前仅可本地查询。请联系管理员核对 Flow 配置与岗位授权。");
    } catch {
      if (!live(version)) return;
      body.textContent="查询未完成。请核对日期、园所和岗位权限，或选择上方主题重试。";
    }
  }
  async function generate() {
    if (!current?.available || run.disabled) return;
    const version=++request;
    run.disabled=true;
    output.textContent="Frappe Flow 正在生成，请稍候…";
    output.scrollIntoView({block:"nearest"});
    try {
      const {topic,date,fingerprint}=current;
      let data=await rpc("generate",{canteen,topic,date,fingerprint});
      for (let i=0; i<45 && data.status==="Running" && live(version); i++) {
        await new Promise(done=>setTimeout(done,i<5?1000:2000));
        if (!live(version)) return;
        data=await rpc("result",{run:data.run});
      }
      if (!live(version)) return;
      if (data.status!=="Completed") {
        output.textContent=data.message || "本次生成超时，请稍后再试。本地查询结果仍可使用。";
        return;
      }
      resultText=data.text;
      output.innerHTML=`<h3>智能建议 · 待人工核对 <button type="button" class="mh-link" data-copy>复制</button></h3><div class="mh-reply"></div><small>DeepSeek · Flow 运行记录 ${esc(data.run)}</small>`;
      $(".mh-reply").textContent=resultText;
      output.scrollIntoView({block:"start"});
    } catch {
      if (live(version)) output.textContent="生成未完成。可先查看业务依据，刷新数据后重试。";
    } finally { if (live(version)) run.disabled=false; }
  }
  $("form").onsubmit=e=>{e.preventDefault();query(selected,question.value.trim());};
  date.onchange=()=>query(selected);
  dialog.addEventListener("click",async e=>{
    const el=e.target.closest("button");
    e.stopPropagation();
    if (!el) return;
    if (el.hasAttribute("data-close")) return dialog.close();
    if (el.hasAttribute("data-run")) return generate();
    if (el.hasAttribute("data-now")) {date.value=model.today;return query(selected);}
    if (el.hasAttribute("data-copy")) {
      try {await navigator.clipboard.writeText(resultText);el.textContent="已复制";}
      catch {el.textContent="请手动复制";}
    }
    if (el.hasAttribute("data-print-brief") && current?.topic==="week") {
      const report=current,text=resultText;
      try {
        await frappe.require("/assets/tongjianyun/js/weekly_brief_print.js?v=20261213.3.js");
        if(current===report && dialog.open) await frappe.tjyPrintWeeklyBrief({report,text,site:site?.canteen_name || model.company});
      } catch {status("打印预览未完成，请检查浏览器的打印设置。");}
      return;
    }
    if (el.dataset.topic) {
      if(date.value===model.today && selected==="today") date.value=controlDay(el.dataset.topic);
      return query(el.dataset.topic);
    }
    if (el.dataset.ref!==undefined && current) {
      const target=current.sources[Number(el.dataset.ref)];
      dialog.close();
      return act(target);
    }
  });
  dialog.addEventListener("close",()=>{request++;dialog.remove();},{once:true});
  dialog.showModal();
  date.value=initialDate;
  query(initialTopic);
}

function render() {
  actions=[];
  const opening=openingStatus();
  const inScope=model.canteen || opening.steps.length;
  root.innerHTML=`<header class="mh-header"><div class="mh-title-line"><h1>我的工作台</h1><div class="mh-identity">${model.canteen && model.topics?`<button type="button" class="mh-row-btn mh-primary" data-cmd="assistant">${icon("spark")} 园务助手</button>`:""}${account()}<button class="mh-refresh" type="button" data-cmd="refresh" title="刷新工作台" aria-label="刷新工作台">${icon("refresh")}</button></div></div>${filters()}</header>
    ${model.class_only?`<div class="mh-quick mh-class"><span>${esc(model.class_note)}</span><nav class="mh-business-links">${model.class_actions.map(a=>actionButton(a)).join("")}</nav></div>`:model.canteen?`<div class="mh-quick">${businessLinks()}<button type="button" data-cmd="flow" class="mh-link">${icon("calendar")} 供餐全流程</button></div>`:""}
    ${controlStrip()}${openingProgress(opening)}${roleChecks()}
    ${inScope?`<div class="mh-grid" aria-live="polite">${queue(opening)}${completed(opening)}</div>`:
      `<section class="mh-panel mh-empty"><strong>暂无可查看的食堂</strong><span>请联系园所管理员确认账号的园所和食堂范围。</span>${businessLinks()}</section>`}
    ${model.canteen&&!model.class_only?`<details class="mh-meal-details"${mealsExpanded?" open":""}><summary>${icon("calendar")}供餐日历和餐次${icon("down")}</summary>
      <div class="mh-meal-sections">${calendar()}${meals()}</div></details>`:""}`;
  hydrateStrip(model);
  const week=root.querySelector(".mh-days"), selected=week?.querySelector(".mh-selected");
  if(selected && week.scrollWidth>week.clientWidth) week.scrollLeft=Math.max(0,selected.getBoundingClientRect().right-week.getBoundingClientRect().right+8);
}
async function load(args={},restore=false,focus=null) {
  const version=++requestId;
  root.setAttribute("aria-busy","true");
  try {
    const res=await frappe.call({method:"tongjianyun.canteen_ops.home.dashboard", type:"GET", args:{queue_scope:model?.queue_scope || "all",...args}});
    if (version!==requestId || !root.isConnected) return;
    model=res.message;
    if (restore) {
      let stored;
      try { stored=JSON.parse(sessionStorage.getItem(pref)); } catch {}
      if (stored && model.companies?.includes(stored.company)) {
        const canteen=model.sites.find(s=>s.name===stored.canteen && s.company===stored.company)?.name;
        if (model.company!==stored.company || (canteen && model.canteen!==canteen) || (stored.queue_scope && stored.queue_scope!==model.queue_scope))
          return await load({company:stored.company,canteen,queue_scope:stored.queue_scope || "all",service_date:model.date},false,focus);
      }
    }
    try { sessionStorage.setItem(pref,JSON.stringify({company:model.company,canteen:model.canteen,queue_scope:model.queue_scope})); } catch {}
    expanded=false;
    taskQuery="";
    taskArea="all";
    queueFilter="all";
    render();
    if (focus) root.querySelector(focus)?.focus({preventScroll:true});
  } catch {
    if (version===requestId && root.isConnected) root.innerHTML='<div class="mh-error" role="alert"><strong>供餐工作台加载失败</strong><button type="button" class="mh-link" data-cmd="retry">重新加载</button></div>';
  } finally {
    if(version===requestId) root.removeAttribute("aria-busy");
  }
}
function choose(date,focus) {
  return load({company:model.company,canteen:model.canteen,service_date:date},false,focus);
}
function openClassDialog(company) {
  const dialog = new frappe.ui.Dialog({
    title: "新建班级",
    fields: [
      {fieldname:"company", fieldtype:"Data", label:"所属园所", default:company, read_only:1},
      {fieldname:"batch_name", fieldtype:"Data", label:"班级名称", reqd:1, placeholder:"例如：小一班"},
      {fieldname:"course", fieldtype:"Link", label:"关联课程（选填）", options:"Course", only_select:1,
        description:"本园还没建课程时可留空，班级可先用于学生归班和供餐。", get_query:() => ({filters:{company}})},
      {fieldname:"start_date", fieldtype:"Date", label:"班级开始日期", reqd:1},
      {fieldname:"end_date", fieldtype:"Date", label:"班级结束日期", reqd:1,
        description:"起止日期应覆盖该班的供餐日。"},
    ],
    primary_action_label: "保存班级",
    async primary_action({batch_name, course, start_date, end_date}) {
      dialog.disable_primary_action();
      try {
        const {message} = await frappe.call({method:"tongjianyun.education_meal_classes.create_meal_class", type:"POST",
          args:{company, batch_name, course, start_date, end_date}});
        if (!message?.name) return;
        dialog.hide();
        await choose(model.date);
        frappe.show_alert({message:"班级已建立，可前往学生名册登记在读班级。", indicator:"green"});
      } finally {
        dialog.enable_primary_action();
      }
    },
  });
  return dialog.show();
}
async function act(a) {
  if(a.kind==="control") return openControl(a.view,a.date);
  if(a.kind==="week-flow") return frappe.tjyMealDesk.openServiceFlow({...a,act});
  if(a.kind==="report") return frappe.set_route("query-report",a.report,a.filters);
  if(a.kind==="opening-new") {
    if (a.doctype==="Student Batch Name") return openClassDialog(a.defaults.company);
    return frappe.new_doc(a.doctype,a.defaults);
  }
  if(a.kind==="list") {
    frappe.route_options=a.filters || {};
    return frappe.set_route("List",a.doctype);
  }
  if(a.kind==="opening-supplier") {
    await frappe.require("/assets/tongjianyun/js/opening_supplier.js");
    return frappe.tjyOpeningSupplier(a.company,()=>choose(model.date));
  }
  if(a.kind==="new" && a.doctype==="Tongjianyun Meal Publication") return frappe.new_doc(a.doctype,a.defaults);
  if(a.kind==="source-flow") return frappe.tjyMealDesk.openServiceFlow({doctype:a.doctype,name:a.name,act});
  if(a.kind==="form") {
    if(a.doctype==="Meal Planning Week" && a.view==="optimize") frappe.tjy_week_task_destination={name:a.name,section:"optimize"};
    if(a.doctype==="Meal Planning Week" && a.view==="preparation") {
      frappe.tjy_week_task_destination={name:a.name,section:"preparation",item:a.item};
    }
    if(a.doctype==="Request for Quotation") return frappe.set_route(frappe.tjyMealDesk.inquiryLink(a.name));
    if(a.doctype==="Purchase Order") return frappe.set_route(frappe.tjyMealDesk.purchaseOrderLink(a.name));
    if(a.doctype==="Tongjianyun Weekly Meal Service" && a.view==="stock") frappe.tjyWeeklyStockTarget=a.name;
    if(a.doctype==="Tongjianyun Weekly Meal Service" && a.view==="archive") frappe.tjyWeeklyArchiveTarget=a.name;
    if(a.doctype==="Meal Kitchen Day" && a.view) frappe.tjyKitchenOpen={...a};
    return frappe.set_route("Form",a.doctype,a.name);
  }
  if(a.kind==="sample") return frappe.new_doc("Tongjianyun Food Sample",{company:a.company || model.company,canteen:a.canteen || model.canteen,meal_day:a.day,meal_type:a.slot});
  if(a.kind==="reason") return frappe.msgprint({title:"停供原因",message:esc(a.reason)});
  if(a.kind==="kitchen") {
    const res=await frappe.call({method:"tongjianyun.meal_kitchen.get_kitchen_day",type:"POST",args:{week_name:a.week,meal_date:a.date},freeze:true});
    if (a.view) frappe.tjyKitchenOpen={...a,name:res.message.name};
    return frappe.set_route("Form","Meal Kitchen Day",res.message.name);
  }
  if(a.kind==="supplier-payment") {
    await frappe.require("/assets/tongjianyun/js/supplier_payment.js");
    return frappe.tjySupplierPayment(a);
  }
  if(a.kind==="start-statement") {
    const r=await frappe.call({method:"tongjianyun.canteen_ops.reconciliation_tasks.start_statement",type:"POST",
      args:{receipt:a.receipt,item:a.item},freeze:true});
    return frappe.set_route("Form","Tongjianyun Canteen Reconciliation",r.message);
  }
  if(a.kind==="receive") {
    const receive=async code=>{
      const r=await frappe.call({method:"tongjianyun.canteen_ops.purchasing.receiving_from_code",type:"POST",args:{code,expected_delivery:a.delivery},freeze:true});
      await frappe.set_route("Form","Tongjianyun Canteen Receiving",r.message);
    };
    const d=new frappe.ui.Dialog({title:"核对随货二维码",fields:[{fieldname:"code",fieldtype:"Data",label:"随货码",reqd:1}],
      primary_action_label:"打开验收单",primary_action:async v=>{await receive(v.code);d.hide();}});
    d.set_secondary_action(()=>{new frappe.ui.Scanner({dialog:true,multiple:false,on_scan:async r=>{if(r.decodedText){await receive(r.decodedText);d.hide();}}});});
    d.set_secondary_action_label("扫码");
    return d.show();
  }
  if(a.kind==="handover") return frappe.new_doc("Tongjianyun Meal Delivery Handover",{company:a.company || model.company,canteen:a.canteen || model.canteen,publication:a.publication,service_date:a.date,meal_type:a.slot});
  if(a.kind==="handovers") {
    frappe.route_options={company:a.company || model.company,canteen:a.canteen || model.canteen,publication:a.publication,service_date:a.date,meal_type:a.slot};
    return frappe.set_route("List","Tongjianyun Meal Delivery Handover");
  }
}
root.addEventListener("input",event=>{
  if(!event.target.matches(".mh-search") || event.isComposing) return;
  taskQuery=event.target.value;
  expanded=false;
  const cursor=event.target.selectionStart;
  render();
  const input=root.querySelector(".mh-search");
  input.focus({preventScroll:true});
  input.setSelectionRange(cursor,cursor);
});
root.addEventListener("change",event=>{
  if (event.target.matches(".mh-area")) {
    taskArea=event.target.value;
    queueFilter="all";
    expanded=false;
    render();
    root.querySelector(".mh-area")?.focus({preventScroll:true});
    return;
  }
  const field=event.target.dataset.field;
  if(!field || !event.target.value) return;
  const args={company:model.company,canteen:model.canteen,service_date:model.date};
  if(field==="company") {args.company=event.target.value;delete args.canteen;}
  if(field==="canteen") args.canteen=event.target.value;
  if(field==="company" || field==="canteen") args.queue_scope="canteen";
  if(field==="queue_scope") args.queue_scope=event.target.value;
  if(field==="date") args.service_date=event.target.value;
  load(args,false,`[data-field="${field}"]`);
});
root.addEventListener("toggle",event=>{
  if (event.target.matches(".mh-meal-details")) mealsExpanded=event.target.open;
},true);
root.addEventListener("click",event=>{
  if (event.target.matches("input[type=date]") && event.target.showPicker) {
    try { event.target.showPicker(); } catch {}
    return;
  }
  const el=event.target.closest("button");
  if(!el || root.getAttribute("aria-busy")==="true") return;
  if(el.dataset.control) return openControl(el.dataset.control);
  if(el.dataset.action!==undefined) return act(actions[Number(el.dataset.action)]);
  if(el.dataset.date) return choose(el.dataset.date,`[data-date="${el.dataset.date}"]`);
  switch(el.dataset.cmd){
    case "flow": return frappe.tjyMealDesk.openServiceFlow({canteen:model.canteen,week:model.date,act});
    case "today": return choose(model.today,'[data-cmd="today"]');
    case "refresh": return load({service_date:model.date},true,'[data-cmd="refresh"]');
    case "retry": return load({},true);
    case "assistant": return openAssistant();
    case "review":
    case "alerts":
    case "late":
    case "all":
    case "mine":
    case "waiting":
      queueFilter=el.dataset.cmd;expanded=false;render();root.querySelector(`[data-cmd="${el.dataset.cmd}"]`)?.focus({preventScroll:true});break;
    case "expand": expanded=!expanded;render();root.querySelector('[data-cmd="expand"]')?.focus({preventScroll:true});break;
    case "expand-history": historyExpanded=!historyExpanded;render();root.querySelector('[data-cmd="expand-history"]')?.focus({preventScroll:true});break;
  }
});
let hasAppeared=false, wasHidden=false;
const visibility=new IntersectionObserver(([entry])=>{
  if (!entry.isIntersecting) { wasHidden=hasAppeared; return; }
  if (wasHidden && model && !root.hasAttribute("aria-busy")) {
    load({service_date:model.date===model.today?undefined:model.date},true);
  }
  hasAppeared=true;
  wasHidden=false;
});
visibility.observe(root);
load({},true);
})();
