/* Frappe supplies root_element inside this Workspace block. */
(function mealHome(){
"use strict";
const root = root_element.querySelector(".tjy-food-home");
const viewer=frappe.session.user;
if(viewer!=="Administrator" && (frappe.user_roles||[]).some(r=>["市级监管员","区县监管员","集团管理员","监管检查员"].includes(r))){
  root.innerHTML='<a href="/desk/regional-supervision">进入区域监管中心</a>';
  frappe.set_route("regional-supervision");
  return;
}
const desk=root_element.host.closest(".main-section");
const host=root_element.host;
host.dataset.tjyMealHome="1";
if(!document.getElementById("tjy-meal-home-canvas")) {
  const sheet=document.createElement("style");
  sheet.id="tjy-meal-home-canvas";
  sheet.textContent=`
    #page-Workspaces .layout-main:has([data-tjy-meal-home]){width:100%;max-width:1740px}
    #page-Workspaces .custom-block-widget-box:has([data-tjy-meal-home]){background:transparent;box-shadow:none;padding:0}
    #page-Workspaces .codex-editor__redactor:has([data-tjy-meal-home]){padding-bottom:0!important}
    #page-Workspaces .ce-block__content:has([data-tjy-meal-home]){padding-block:0}
  `;
  document.head.append(sheet);
}
// Fit inside the Desk scrollport, including the actual page heading and editor gutters.
function fit() {
  if(!host.isConnected || !host.getClientRects().length) return;
  const edge=desk?desk.getBoundingClientRect().bottom:window.innerHeight;
  const offset=host.getBoundingClientRect().top+(desk?.scrollTop||0);
  root.style.setProperty("--room",Math.max(0,Math.floor(edge-offset-18))+"px");
  // Browser toolbars, zoom and the setup banner can change the number of full rows.
  const list=root.querySelector(".mh-todos .mh-worklist");
  if(!list) return;
  if(root.clientWidth<650) {
    list.style.removeProperty("--fitted-row");
    return;
  }
  const min=parseFloat(getComputedStyle(list).getPropertyValue("--item"));
  const available=Math.floor(list.getBoundingClientRect().height);
  const rows=Math.floor(available/min);
  if(rows>0) list.style.setProperty("--fitted-row",Math.floor(available/rows)+"px");
}
const resize=new ResizeObserver(()=>{
  if(!host.isConnected) {resize.disconnect();return;}
  fit();
});
resize.observe(host);
resize.observe(desk || document.documentElement);
const pref = `tjy-meal-home/${frappe.session.user}`;
const icons = {
  shield:'<path d="M12 3 4 6v6c0 5 5 8 8 9 3-1 8-4 8-9V6l-8-3ZM9 12l2 2 4-5"/>',
  alert:'<path d="M10 4 2 18a2 2 0 0 0 2 3h16a2 2 0 0 0 2-3L14 4a2.3 2.3 0 0 0-4 0ZM12 9v5m0 3v.1"/>',
  search:'<circle cx="10.5" cy="10.5" r="7"/><path d="m16 16 5 5"/>',
  grid:'<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  people:'<circle cx="9" cy="7" r="4"/><path d="M2 20v-2c0-6 14-6 14 0v2M16 4a4 4 0 0 1 0 7m2 3c3 1 4 3 4 6"/>',
  info:'<circle cx="12" cy="12" r="9"/><path d="M12 8v.1m0 4v4"/>',
  book:'<path d="M12 6C10 4 5 4 2 5v14c3-1 8-1 10 1 2-2 7-2 10-1V5c-3-1-8-1-10 1Zm0 0v14"/>',
  chart:'<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M7 16v-4m5 4V7m5 9v-6"/>',
  cart:'<path d="M2 3h3l3 13h11l3-9H6M9 20h.2m8.8 0h.2"/>',
  box:'<path d="m12 2 9 5v10l-9 5-9-5V7l9-5Zm0 10 9-5m-9 5L3 7m9 5v10M7 5l9 5"/>',
  bill:'<path d="M5 3h14v18l-3-2-4 2-4-2-3 2V3Zm4 5 3 3 3-3m-6 4h6m-3-1v5"/>',
  flow:'<rect x="3" y="3" width="8" height="6" rx="1"/><rect x="13" y="15" width="8" height="6" rx="1"/><path d="M7 9v7q0 2 2 2h4m2-12h4v4"/>',
  file:'<path d="M5 2h10l4 4v16H5zm4 9h6m-6 5h4"/>',
  sample:'<rect x="4" y="8" width="16" height="13" rx="3"/><path d="M3 8h18M9 5V3h6v2m-5 9h4"/>',
  truck:'<path d="M3 17V5h12v12H9m6-9h3l4 5v4h-2m-17 0h1"/><circle cx="6.5" cy="17.5" r="2.5"/><circle cx="17.5" cy="17.5" r="2.5"/>',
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
let model, requestId=0, queueFilter="all", taskArea="all", taskQuery="", taskPage=0, actions=[], weekFolded=null;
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
// Never generate a general Desk route for a shortcut hidden by the sidebar.
const shortcuts = [
  [["园务负责人","童健云管理员","System Manager"],["director","flow","meal-quote-review","Meal Planning Week","forecast","station"]],
  [["保健与食品安全员"],["Meal Planning Week","Weekly Recipe Nutrition Analysis","Tongjianyun Food Sample","Tongjianyun Meal Safety Check","Tongjianyun Canteen Finding","Tongjianyun Meal Diet Arrangement","Tongjianyun Weekly Menu"]],
  [["食品安全员"],["Tongjianyun Meal Safety Check","Tongjianyun Canteen Finding","Tongjianyun Canteen Credential","Tongjianyun Canteen Training","Tongjianyun Food Sample"]],
  [["出纳"],["Tongjianyun Canteen Reconciliation","Purchase Invoice","Payment Entry"]],
  [["采购经办员","Purchase User","Purchase Manager"],["Material Request","Request for Quotation","Purchase Order","Tongjianyun Canteen Delivery","forecast","Tongjianyun Canteen Receiving"]],
  [["库存主管"],["Tongjianyun Canteen Receiving","forecast","Tongjianyun Canteen Stock Count","Tongjianyun Canteen Inventory Batches","station","Tongjianyun Canteen Delivery"]],
  [["厨房经办员"],["station","Meal Kitchen Day","Tongjianyun Food Sample","Tongjianyun Meal Diet Handover","Meal Planning Week","Tongjianyun Meal Ledger"]],
  [["现场验收员"],["Tongjianyun Canteen Receiving","Tongjianyun Canteen Delivery","Tongjianyun Canteen Inventory Batches","Tongjianyun Canteen Stock Count"]],
  [["财务经办员","Accounts User","Accounts Manager"],["settlement","Tongjianyun Canteen Reconciliation","Tongjianyun Canteen Finance Request","Tongjianyun Canteen Supplier Accounts","director","Tongjianyun Canteen Accounting Records"]],
  [["班级教师"],["Tongjianyun Meal Class Feedback","Tongjianyun Meal Diet Handover"]],
];
const shortcutIcons = {director:"chart",flow:"flow",forecast:"box",station:"kitchen",settlement:"bill",
  "Meal Planning Week":"book","Tongjianyun Meal Weekly Task":"calendar","Tongjianyun Canteen Delivery":"truck",
  "Tongjianyun Canteen Receiving":"box","Tongjianyun Food Sample":"sample","Meal Kitchen Day":"spoon",
  "meal-quote-review":"checklist","Purchase Order":"cart","Material Request":"checklist","Request for Quotation":"bill","Tongjianyun Canteen Stock Count":"checklist"};
function businessLinks() {
  const familyLink=`<button type="button" class="mh-short" data-cmd="family-menu">${icon("book")}食谱公示</button>`;
  if(model.class_only) return (model.class_actions.length?familyLink:"")+model.class_actions.map(a=>actionButton(a,"mh-short",icon("book"))).join("");
  const shell="膳食与食堂", roles=new Set(frappe.user_roles || []);
  const items=(frappe.boot.module_sidebars?.[shell]?.items || []).filter(item=>
    !item.hidden && item.type==="Link" && ["DocType","Page","Report"].includes(item.link_type) && item.link_to);
  const ids=shortcuts.filter(([group])=>group.some(role=>roles.has(role))).flatMap(([, targets])=>targets);
  const buttons=[], seen=new Set();
  if((roles.has("食品安全员")||roles.has("班级教师"))&&!frappe.model.can_read("Tongjianyun Meal Publication"))buttons.push(familyLink);
  if(model.topics?.campus) buttons.push(`<button type="button" class="mh-short" data-cmd="campus">${icon("checklist")}园务巡检</button>`);
  // Keep specialized workflows reachable for people who hold several roles.
  const extra = Object.keys(model.controls || {}).filter(k=>!["readiness","issues"].includes(k));
  for (const id of new Set([...ids,...extra,"flow","Tongjianyun Meal Weekly Task",...items.map(item=>item.link_to)])) {
    const symbol=icon(shortcutIcons[id] || "file");
    let link="";
    if(model.controls?.[id]) {
      link=`<button type="button" class="mh-short" data-control="${id}">${symbol}${esc(model.controls[id])}</button>`;
    } else if(id==="flow" && model.canteen) {
      link=`<button type="button" class="mh-short" data-cmd="flow">${symbol}供餐全流程</button>`;
    } else {
      const item=items.find(item=>item.link_to===id);
      if(!item) continue;
      const href=frappe.ui.sidebar_item.get_route(item,false,shell);
      if(!href || seen.has(href)) continue;
      seen.add(href);
      link=`<a class="mh-short" href="${esc(href)}">${symbol}<span>${esc(item.label)}</span></a>`;
    }
    buttons.push(link);
    if(buttons.length===6) break;
  }
  return buttons.join("");
}

function notice(opening) {
  const gaps=(model.coverage || []).filter(r=>!r.count);
  if(!opening.pending.length && !gaps.length) return "";
  return `<button type="button" class="mh-notice" data-cmd="opening">
    ${icon("info")}${opening.pending.length?`<strong>${model.opening.canteen?"开园准备":"证照准备"}已完成 ${opening.completed.length}/${opening.steps.length} 项</strong>`:""}
    ${gaps.length?`<span>${gaps.length} 个岗位待确认</span>`:""}<b>继续配置 ${icon("chevron")}</b></button>`;
}

function kpiBar(groups) {
  if(model.class_only || !model.canteen) return "";
  const issues=model.controls?.issues;
  const cards=[
    ["mine","我的待办","checklist",groups.mine.length,"green"],
    ["review","待我复核","shield",groups.review.length,"blue"],
    ["late","已逾期","clock",groups.late.length,"amber"],
    issues?["issues",`异常提醒<small> · ${esc(controlDay("issues").slice(5).replace("-","/"))}</small>`,"alert",null,"red"]:["alerts","业务提醒","alert",groups.alerts.length,"red"],
  ];
  return `<nav class="mh-kpis" aria-label="工作概览">${cards.map(([key,label,symbol,n,color])=>
    `<button type="button" class="mh-kpi mh-${color}" ${key==="issues"?
      `data-control="issues" title="${esc(controlDay("issues"))} 当前食堂未销项和待跟进事项"`:
      `data-metric="${key}" aria-pressed="${queueFilter===key}"`}>
      <i>${icon(symbol)}</i><span>${label}<strong ${key==="issues"?'data-issue-count aria-live="polite"':""}>${n??"…"}</strong></span>${icon("chevron")}</button>`
  ).join("")}</nav>`;
}

function isOverdue(t) {
  return Boolean(!t.waiting && t.deadline && t.date && t.date<model.today);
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
function queueRow(task, first) {
  const late=isOverdue(task);
  const history=task.group==="history" ? '<span class="mh-wait-tag">历史未完成</span> ' : "";
  const detail=task.deadline && task.date ? (task.detail || "").replace(`计划完成 ${task.date} · `,"") : task.detail || "";
  const source=task.action && frappe.tjyMealDesk?.flowSource(task.action);
  const context=task.context?.rows || [];
  const more=source || context.length || task.peek;
  const primary=first && !task.waiting && Boolean(task.action);
  const title=task.waiting && task.action ? actionButton({...task.action,label:task.title},"mh-task-link") : esc(task.title);
  return `<li class="mh-task${primary?" mh-next":""}">
    <span class="mh-task-symbol${task.waiting?" mh-is-waiting":late?" mh-overdue":task.alert?" mh-alert":""}">${icon(task.waiting?"clock":late?"clock":task.alert?"alert":"checklist")}</span>
    <div class="mh-task-text" title="${esc([task.title,task.detail].filter(Boolean).join(' · '))}"><h3>${history}${title}</h3>${late || task.detail || task.deadline && task.date?`<p>${late?`<b>已逾期 · ${dateLabel(task.date)}</b> `:task.deadline && task.date?`${dateLabel(task.date)} 到期 · `:""}${esc(detail)}</p>`:""}</div>
    ${task.waiting?`<span class="mh-wait-tag">${esc(task.waiting_for || "等后续处理")}</span>`:
      task.action?actionButton(task.action,primary?"mh-row-btn mh-primary":"mh-row-btn","",primary?icon("arrow"):""):""}
    ${more?`<details class="mh-task-more"><summary title="查看办理依据" aria-label="查看办理依据">${icon("down")}</summary>
      ${context.length?`<dl>${context.map(([label,value])=>`<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`).join("")}</dl>`:""}
      ${source?actionButton({...source,kind:"source-flow",label:"来源流程"},"mh-link"):""}
      ${task.peek?actionButton(task.peek,"mh-link"):""}</details>`:""}</li>`;
}
function taskGroups(opening) {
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
  const areaLabels={setup:"开园准备",school:"班级反馈",safety:"食品安全",buying:"采购配送",stock:"库存验收",mealSlot:"逐餐登记",kitchen:"供餐执行",accounts:"财务对账",schedule:"食谱编排",history:"历史排期"};
  const area=t=>setup.includes(t)?"setup":t.action?.view==="meals" && t.action?.slot?"mealSlot":areaLabels[t.group]?t.group:"kitchen";
  const sorted=[...new Set(entries)].sort((a,b)=>
    Number(a.group==="history")-Number(b.group==="history") ||
    Number(Boolean(a.waiting))-Number(Boolean(b.waiting)) ||
    Number((b.priority??20)<=3)-Number((a.priority??20)<=3) ||
    Number(isOverdue(b))-Number(isOverdue(a)) ||
    (a.priority??20)-(b.priority??20) || (a.date || "9999").localeCompare(b.date || "9999"));
  const mine=sorted.filter(t=>!t.waiting);
  const done=[...(model.completed || []),...opening.completed];
  const groups={mine,all:sorted,history:sorted.filter(t=>area(t)==="history"),waiting:sorted.filter(t=>t.waiting&&!t.blocked),blocked:sorted.filter(t=>t.blocked),done,
    review:mine.filter(t=>/审核|复核|审批/.test(t.action?.label || t.title) || /^(审核|复核|审批)/.test(t.title)),
    late:mine.filter(isOverdue), alerts:sorted.filter(t=>t.alert)};
  return {groups,area:t=>opening.completed.includes(t)?"setup":area(t),areaLabels};
}
function completedRow(task) {
  return `<li class="mh-task"><span class="mh-task-symbol">${icon("check")}</span>
    <div class="mh-task-text" title="${esc([task.title,task.detail].filter(Boolean).join(" · "))}"><h3>${esc(task.title)}</h3>
      <p>${esc([task.at?`${dateLabel(task.at)} ${task.at.slice(11,16)}`:"",task.status,task.detail].filter(Boolean).join(" · "))}</p></div>
    ${task.action?actionButton({...task.action,label:"查看",ariaLabel:`查看${task.title}`},"mh-row-btn"):""}</li>`;
}
function queue({groups,area,areaLabels}) {
  const areas=[...new Set([...groups.all,...groups.done].map(area))];
  if(!areas.includes(taskArea)) taskArea="all";
  const select=areas.length>1?`<select class="mh-area" aria-label="筛选任务业务">${option("all","全部业务",taskArea)}${areas.map(k=>option(k,areaLabels[k],taskArea)).join("")}</select>`:"";
  const matches=t=>(taskArea==="all" || area(t)===taskArea) &&
    [t.title,t.detail,t.status,t.waiting_for,t.action?.label,t.action?.name,t.at].join(" ").toLowerCase().includes(taskQuery.trim().toLowerCase());
  const labels=model.class_only?{all:"全部草稿",done:"已提交"}:
    {all:"全部",mine:"待我办理",review:"待复核",waiting:"等待他人",blocked:"前置未完成",done:"已完成"};
  if(groups.late.length || queueFilter==="late") labels.late="已逾期";
  if(groups.alerts.length || queueFilter==="alerts") labels.alerts="业务提醒";
  if(groups.history.length && taskArea==="all") labels.history="历史排期";
  if(!labels[queueFilter]) queueFilter="all";
  const tasks=groups[queueFilter].filter(matches);
  const size=20, pages=Math.ceil(tasks.length/size);
  taskPage=Math.max(0,Math.min(taskPage,pages-1));
  const displayed=tasks.slice(taskPage*size,taskPage*size+size);
  const filtered=taskQuery || taskArea!=="all";
  const empty=filtered?"没有匹配的任务":queueFilter==="done"?"暂无办结记录":model.class_only?"暂无可继续填写的草稿":
    ({all:"暂无待处理任务",mine:"暂无待你办理的事项",review:"暂无待复核事项",waiting:"暂无等待中的事项",blocked:"暂无前置未完成的事项",late:"暂无逾期事项",alerts:"暂无业务提醒"})[queueFilter];
  return `<section class="mh-panel mh-todos" aria-label="工作任务">
    <div class="mh-panel-head"><h2>${icon("checklist")}${model.class_only?"班级任务":"工作任务"}</h2>
      ${queueFilter==="done" && !model.class_only?`<small>近 ${esc(model.history_days || 7)} 天及开园记录</small>`:""}
      <div class="mh-tools">${select}<label>${icon("search")}<input type="search" class="mh-search" aria-label="搜索任务" value="${esc(taskQuery)}" placeholder="搜索任务、单号"></label></div></div>
    <div class="mh-queue-tabs" role="group" aria-label="办理状态">${Object.entries(labels).map(([key,label])=>
      `<button type="button" data-cmd="${key}" aria-pressed="${queueFilter===key}" class="mh-queue-tab">${label}<b>${groups[key].filter(matches).length}</b></button>`).join("")}
    </div>
    ${displayed.length?`<ul class="mh-worklist" tabindex="0" aria-label="${labels[queueFilter]}任务">${displayed.map((t,i)=>queueFilter==="done"?completedRow(t):queueRow(t,i===0)).join("")}</ul>`:
      `<div class="mh-empty">${icon("checklist")}<strong>${empty}</strong>${filtered?'<button type="button" class="mh-link" data-cmd="reset">清除筛选</button>':""}</div>`}
    ${pages>1?`<footer class="mh-pages">共 ${tasks.length} 项 <button type="button" data-page="-1" aria-label="上一页" ${!taskPage?"disabled":""}>‹</button>
      ${taskPage+1} / ${pages} <button type="button" data-page="1" aria-label="下一页" ${taskPage+1>=pages?"disabled":""}>›</button></footer>`:""}
  </section>`;
}
function dateShift(iso, days) {
  const d=new Date(iso+"T00:00:00Z");
  d.setUTCDate(d.getUTCDate()+days);
  return d.toISOString().slice(0,10);
}
async function loadWeekProgress(board) {
  const panel=root.querySelector(".mh-progress");
  if(!panel)return;
  try {
    if(!board.weekProgress)board.weekProgress=Promise.all([
      frappe.require("/assets/tongjianyun/js/weekly_progress.js?v=20261224.replenished.js"),
      frappe.call({method:"tongjianyun.canteen_ops.weekly_progress.snapshot",type:"GET",
        args:{canteen:board.canteen,week:board.date},silent:true})
    ]);
    const [,res]=await board.weekProgress;
    if(!panel.isConnected || board!==model || viewer!==frappe.session.user)return;
    frappe.tjyWeekProgress({panel,board,data:res.message,icon,esc,act,openAssistant});
  } catch {
    if(!panel.isConnected || board!==model || viewer!==frappe.session.user)return;
    panel.innerHTML='<div class="wp-head">本周进度暂时无法读取<button type="button" class="mh-link" data-cmd="retry-week">重试</button></div>';
  }
  fit();
}
function calendar() {
  if(!model.days?.length || model.class_only) return "";
  const folded=weekFolded ?? (globalThis.innerHeight<890);
  const summary=folded ? "展开" : "收起";
  const tiles=model.days.map((d,i)=>`<button type="button" data-date="${esc(d.date)}" aria-haspopup="dialog" class="mh-day ${d.date===model.date?"mh-selected":""}"
    aria-label="${esc(d.date+" "+dayLabels[i]+" "+d.status)}"><span>${dayLabels[i]} <b>${d.date.slice(5).replace("-","/")}</b>
    ${d.date===model.today?'<i class="mh-now">今</i>':""}</span>${pill(d.status)}</button>`).join("");
  return `<section class="mh-panel mh-week"><div class="mh-panel-head"><h2>${icon("calendar")}供餐日历</h2>
    <small>${dateLabel(model.days[0].date)} – ${dateLabel(model.days.at(-1).date)}</small>
    <div class="mh-week-actions">
      <button type="button" data-cmd="fold" aria-label="展开或收起供餐日历" aria-expanded="${!folded}"><span>${summary}</span>${icon("down")}</button></div></div>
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
  return dateShift(model.today,1);
}
function tone(state) {
  if(["已日结","已核对","已确认","已登记","已接收"].includes(state)) return "green";
  if(["需处理","已拒收","部分拒收"].includes(state)) return "red";
  return ["待核对","待提交","待确认","待交接","待日结","未见记录"].includes(state)?"amber":"muted";
}
function preparation() {
  if(!model.controls?.readiness) return "";
  const day=controlDay("readiness");
  return `<section class="mh-panel mh-prep">
    <div class="mh-panel-head"><h2>${icon("kitchen")}${model.date===model.today?"明日":"当日"}供餐准备</h2>
      <small>${dateLabel(day)} · ${dayLabels[(new Date(day+"T00:00:00Z").getUTCDay()+6)%7]}</small>
      <button type="button" class="mh-link" data-control="readiness">详情${icon("chevron")}</button></div>
    <div class="mh-checks" data-snapshot aria-live="polite" role="region" aria-label="准备检查清单" tabindex="0">正在核对准备事项…</div>
    <footer><small data-ready-total></small>
      ${model.topics?.readiness?`<button type="button" class="mh-row-btn" data-cmd="risk">${icon("spark")}AI 分析供餐风险</button>`:""}</footer></section>`;
}
async function hydrate(board) {
  if(!board.controls?.readiness) return;
  const day=controlDay("readiness");
  // One request per loaded site/date. Typing in task search only changes local state.
  if(!board.snapshot) board.snapshot=Promise.resolve(frappe.call({method:"tongjianyun.canteen_ops.issue_center.snapshot",
    type:"POST",args:{canteen:board.canteen,date:day}})).then(r=>r.message).catch(()=>null);
  const data=await board.snapshot;
  if(!root.isConnected || board!==model || frappe.session.user!==viewer) return;
  const target=root.querySelector("[data-snapshot]"), count=root.querySelector("[data-issue-count]");
  if(!target) return;
  if(count) count.textContent=data?.active_issues??"—";
  if(!data?.rows || data.date!==day) {
    target.innerHTML='<div class="mh-empty">准备检查未完成<button type="button" class="mh-link" data-cmd="reload-checks">重新加载</button></div>';
    return;
  }
  const summary=root.querySelector("[data-ready-total]");
  const required=data.rows.length-(data.counts?.skipped??0);
  if(summary) summary.textContent=required?`已核对 ${data.counts?.ready??0} / ${required} 项`:"当日无需办理供餐准备";
  const symbols={menu:"book",execution:"kitchen",buy:"cart",population:"people",nutrition:"apple",stock:"box",delivery:"truck",shifts:"calendar",health:"shield",diet:"spoon"};
  target.innerHTML=data.rows.map(row=>{
    const action=row.action || {kind:"control",view:"readiness",date:day};
    const status=row.key==="nutrition"?row.note?.match(/达标率\s*([0-9.]+%)/)?.[1]:"";
    const id=actions.push(action)-1;
    return `<button type="button" class="mh-check mh-${tone(row.state)}" data-action="${id}"
      title="${esc(row.note+" · "+(action.label||"查看准备项"))}">
       ${icon(symbols[row.key]||"checklist")}<span>${esc(row.title)}</span>
       <b>${esc([status,row.state].filter(Boolean).join(" · "))}</b>${icon("chevron")}</button>`;
  }).join("") || '<div class="mh-empty">当前岗位暂无可见检查项</div>';
}

function drawer(title) {
  const box=document.createElement("dialog");
  box.className="mh-drawer";
  box.setAttribute("aria-label",title);
  box.innerHTML=`<header><h2>${esc(title)}</h2><button type="button" aria-label="关闭" data-close>×</button></header><div class="mh-drawer-body"></div>`;
  root.append(box);
  box.addEventListener("click",e=>{
    const button=e.target.closest("button");
    if(button?.hasAttribute("data-close")) box.close();
    if(button?.hasAttribute("data-action")) {
      e.stopPropagation();
      const target=actions[Number(button.dataset.action)];
      box.close();
      if(target) act(target);
    }
  });
  box.onclose=()=>box.remove();
  return box;
}
async function loadInspection(box, board) {
  const area=box.querySelector("[data-inspect]");
  if(!area)return;
  area.innerHTML='<p role="status">正在核对本园配置…</p>';
  try {
    const {message}=await frappe.call({method:"tongjianyun.canteen_ops.home_opening.inspection",type:"GET",
      args:{company:board.company,canteen:board.canteen||null}});
    if(!box.open || model!==board)return;
    const rows=message.steps || [], pending=rows.filter(r=>!r.done), done=rows.filter(r=>r.done);
    const item=r=>`<article class="mh-audit-item"><h4>${esc(r.title)} ${pill(r.done?"已确认":"待核对")}</h4>
      <div><p>${esc(r.detail)}</p>${r.action?actionButton(r.action,"mh-row-btn"):""}</div></article>`;
    area.innerHTML=`<h3>基础资料 <small>${esc(message.date)} · 已匹配 ${done.length}/${rows.length}</small></h3>
      ${pending.map(item).join("")}
      ${done.length?`<details class="mh-audit-ok"><summary>查看已匹配的 ${done.length} 项</summary>${done.map(item).join("")}</details>`:""}
      <p>按当前可见记录核对。缺少专岗、假期或采用线下报价的情况，请结合实际分工确认。</p>`;
  }catch{
    if(box.open)area.innerHTML='<p role="alert">基础资料暂未读取，请检查权限或稍后重试。</p><button type="button" class="mh-row-btn" data-inspect-retry>重新核对</button>';
  }
}
async function showHealth() {
  const box=drawer("系统运行检查"), body=box.querySelector(".mh-drawer-body");
  body.innerHTML='<p role="status">正在读取服务状态…</p>';
  box.showModal();
  try {
    const {message}=await frappe.call({method:"tongjianyun.canteen_ops.home.system_health",type:"GET"});
    if(!box.open)return;
    const rows=message.rows;
    body.innerHTML=`<p>${esc(message.checked_at)} · 站点内部检查，外网访问需从站点外验证。</p>
      ${rows.map(r=>`<article><h4>${esc(r.title)} <span class="mh-pill mh-${["需关注","待核对"].includes(r.state)?"amber":"green"}">${esc(r.state)}</span></h4><p>${esc(r.detail)}</p></article>`).join("")}`;
  }catch{
    body.innerHTML='<p role="alert">读取失败，请检查站点连接和系统管理员权限。</p>';
  }
  body.insertAdjacentHTML("beforeend",'<button type="button" class="mh-row-btn" data-recheck>重新检查</button>');
  body.querySelector("[data-recheck]").onclick=()=>{box.close();showHealth();};
}
async function showAccounts(view="users") {
  if(!model.can_manage_accounts)return;
  const scope={company:model.company,canteen:model.canteen,service_date:model.date};
  await frappe.require(["/assets/tongjianyun/css/school_accounts.css?v=20261226.teachers.css","/assets/tongjianyun/js/school_accounts.js?v=20261226.teachers.js"]);
  return frappe.tjyAccounts({company:scope.company,view,review:showRoles,refresh:()=>load(scope,true)});
}
async function showRoles() {
  const scope={company:model.company,canteen:model.canteen};
  const box=drawer("岗位与权限管理");
  box.showModal();
  await frappe.require("/assets/tongjianyun/js/role_center.js");
  if(box.open) return frappe.tjyRoleCenter({box,scope,refreshed:()=>load({...scope,service_date:model.date},true)});
}
function showOpening() {
  const box=drawer("开园准备与岗位检查 · 本园");
  const opening=openingStatus();
  box.querySelector(".mh-drawer-body").innerHTML=`
    ${opening.steps.length?`<h3>开园准备 <small>已完成 ${opening.completed.length} / ${opening.steps.length} 项</small></h3>
    <ul class="mh-worklist">${opening.pending.map((r,i)=>queueRow(r,!i)).join("")}${opening.completed.map(completedRow).join("")}</ul>`:""}
    ${model.can_inspect?'<section class="mh-audit" data-inspect aria-live="polite"></section>':""}
    ${model.can_review_roles?'<button class="mh-row-btn mh-primary" data-role-review type="button">岗位与权限管理</button>':""}
    ${roleChecks().replace('<details class="mh-coverage">','<details class="mh-coverage" open>')}`;
  box.showModal();
  const board=model;
  box.querySelector("[data-role-review]")?.addEventListener("click",()=>{box.close();showRoles();});
  box.addEventListener("click",e=>{if(e.target.closest("[data-inspect-retry]"))loadInspection(box,board);});
  loadInspection(box,board);
}
function showDay(date) {
  const board=model;
  const box=drawer("供餐详情");
  const body=box.querySelector(".mh-drawer-body");
  box.showModal();
  const site=board.sites.find(s=>s.name===board.canteen);
  let request=0;
  const read=async day=>{
    const current=++request;
    body.scrollTop=0;
    body.innerHTML=`<div class="mh-day-nav"><strong>${esc(day)}　${dayLabels[(new Date(day+"T00:00:00Z").getUTCDay()+6)%7]}</strong>
      <button class="mh-row-btn" data-offset="-1">上一天</button><button class="mh-row-btn" data-offset="1">下一天</button></div>
      <p>${esc(site?.canteen_name || board.company)}</p><section aria-live="polite">正在核对当日餐次…</section>`;
    const output=body.querySelector("section");
    body.onclick=e=>{
      const item=e.target.closest("[data-offset]");
      if(item) read(dateShift(day,Number(item.dataset.offset)));
    };
    try {
      // Accounts outside the operations center retain their original, narrower calendar view.
      const data=board.controls?.readiness ?
        (await frappe.call({method:"tongjianyun.canteen_ops.home_day.details",type:"POST",args:{canteen:board.canteen,date:day}})).message :
        (await frappe.call({method:"tongjianyun.canteen_ops.home.dashboard",type:"GET",args:{canteen:board.canteen,service_date:day}})).message;
      if(!box.open || model!==board || request!==current || viewer!==frappe.session.user) return;
      output.innerHTML=`<h3>供餐餐次 ${data.menu?actionButton(data.menu):""}</h3>
        ${data.rows.map(r=>`<article><h4>${icon(slotIcons[r.slot])}${esc(r.slot)}${pill(r.status)}</h4>
         <p>${esc(r.menu || (r.status==="未编排"?"暂无菜品":"未见菜品明细"))}</p>
         <div class="mh-counts">${data.external?"":`<span>计划人数 <b>${esc(r.planned??"—")}</b></span>`}
          <span>${data.external?"到园份数":"实供人数"} <b>${esc(r.actual??"—")}</b></span>
          ${r.action?actionButton(r.action):""}${r.stop_confirmation?actionButton(r.stop_confirmation):""}</div></article>`).join("") ||
           `<div class="mh-empty">${esc(data.note || "当天暂无供餐安排")}</div>`}
        ${data.checks?.length?"<h3>执行与异常</h3>":""}
        ${(data.checks || []).map(r=>`<article class="mh-${tone(r.state)}"><h4>${esc(r.title)}<b>${esc(r.state)}</b></h4>
          <p>${esc(r.note)}</p>${r.action?actionButton(r.action):""}</article>`).join("")}`;
    } catch {
      if(request===current && box.open) output.innerHTML='<div class="mh-empty">当日记录读取失败，请检查权限或稍后重试。<button class="mh-link" data-offset="0">重试</button></div>';
    }
  };
  read(date);
}

async function openControl(view,date=controlDay(view),tab) {
  const board=model;
  if(!board.controls?.[view]) return frappe.show_alert("当前岗位暂无法打开该功能");
  const component={forecast:"supply_outlook",director:"director_board",station:"kitchen_station"}[view];
  const scripts=view==="station"?[component]:["operations_center",component].filter(Boolean);
  const asset=(file,ext)=>`/assets/tongjianyun/${ext}/${file}.${ext}?v=20261226.1.${ext}`;
  try {
    await frappe.require(scripts.flatMap(file=>[asset(file,"js"),asset(file,"css")]));
    if(board!==model || !root.isConnected) return;
    const {canteen,controls,topics}=board;
    if(view==="station") return await frappe.tjyKitchenStation.open({canteen,date,act});
    const site=board.sites.find(s=>s.name===canteen)?.canteen_name || board.company;
    await frappe.tjyOperations.open({view,date,canteen,site,controls,topics,tab,act,askAI:openAssistant});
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
      const draft=["week","buy","menu","kitchen","safety","readiness","issues","forecast","accounts","campus"].includes(selected);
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
      const data=await frappe.tjySuite.explain(canteen,current,()=>live(version));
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
  const staffTask=!inScope && model.todos?.find(t=>t.action?.kind==="provision");
  const tasks=taskGroups(opening);
  const links=model.canteen?businessLinks():"";
  const noticeBar=notice(opening);
  const config=!noticeBar && (opening.steps.length || model.coverage?.length || model.can_inspect);
  root.innerHTML=`<div class="mh-board">
    <header class="mh-header"><h1>我的工作台</h1>${filters()}
      <div class="mh-identity">
        ${frappe.tjySuite?`<button type="button" class="mh-small" data-cmd="catalog" aria-label="全部功能">${icon("grid")}</button>`:""}
        ${frappe.boot?.tjy_flow_setup?`<button type="button" class="mh-row-btn" data-cmd="configure-flow">${icon("spark")}配置 Flow</button>`:""}
        ${frappe.boot?.flow_enabled&&frappe.user?.has_role?.("Flow User")?`<button type="button" class="mh-row-btn mh-primary" data-cmd="native-flow" title="使用 Flow 查询待办、进度与异常，请勿输入个人信息">${icon("spark")}Flow 助手</button>`:""}
        ${model.topics && model.canteen?`<button type="button" class="mh-row-btn" data-cmd="assistant">业务速查</button>`:""}
        ${config?`<button type="button" class="mh-small" data-cmd="opening" aria-label="开园准备与岗位检查" title="开园准备与岗位检查">${icon("school")}</button>`:""}
        ${model.can_manage_accounts?`<button type="button" class="mh-row-btn" data-cmd="accounts" aria-label="用户管理">${icon("people")}用户管理</button>`:""}
        ${model.can_review_roles?`<button type="button" class="mh-small" data-cmd="roles" aria-label="岗位与权限管理" title="岗位与权限管理">${icon("people")}</button>`:""}
        ${model.can_monitor?`<button type="button" class="mh-small" data-cmd="health" aria-label="系统运行检查" title="系统运行检查">${icon("chart")}</button>`:""}
        <button type="button" class="mh-small" data-cmd="refresh" title="刷新工作台" aria-label="刷新工作台">${icon("refresh")}</button>
      </div>
    </header>
    ${noticeBar}
    ${model.canteen&&model.days?.length?'<section class="mh-panel mh-progress" aria-label="供餐周进度"><div class="wp-head">正在核对本周业务进度…</div></section>':""}
    ${staffTask ? `<div class="mh-panel">${esc(staffTask.title)} ${actionButton(staffTask.action,"mh-row-btn")}</div>` : ""}
    ${model.office_links?.length?"":kpiBar(tasks.groups)}
    ${model.class_only?`<strong class="mh-class">${esc(model.class_note)}</strong>`:""}
    ${model.office_links?.length?`<section class="mh-panel rc-office"><h2>本园工作</h2>
      <div class="rc-actions">${model.office_links.map(link=>actionButton(link,"mh-row-btn")).join("")}</div></section>`:
      inScope?`<div class="mh-grid${model.controls?.readiness?"":" mh-full"}">${queue(tasks)}${preparation()}</div>`:
      '<section class="mh-panel mh-empty"><strong>暂无可查看的食堂</strong><span>请联系园所管理员确认账号的园所和食堂范围。</span></section>'}
    ${links?`<nav class="mh-panel mh-quick" aria-label="常用功能"><h2>常用功能</h2>${links}</nav>`:""}
    ${calendar()}
  </div>`;
  frappe.tjySuite?.bind({board:model,host:root,user:viewer,open(kind,key){
    if(kind==="control" && model.controls?.[key]) return openControl(key);
    if(kind==="topic" && model.topics?.[key]) return openAssistant(key, controlDay(key));
    if(kind==="accounts")return showAccounts(key);
    if(kind==="desk" && key==="roles")return showRoles();
    if(kind==="desk" && key==="opening")return showOpening();
    if(kind==="desk" && key==="flow")return frappe.tjyMealDesk.openServiceFlow({canteen:model.canteen,week:model.date,act});
  }});
  fit();
  hydrate(model);
  loadWeekProgress(model);
  const day=root.querySelector(".mh-day.mh-selected");
  if(day) day.parentElement.scrollLeft=Math.max(0,day.offsetLeft-(day.parentElement.clientWidth-day.offsetWidth)/2);
  const active=root.querySelector('.mh-queue-tab[aria-pressed="true"]');
  if(active) active.parentElement.scrollLeft=Math.max(0,active.offsetLeft+active.offsetWidth-active.parentElement.clientWidth+5);
}
async function load(args={},restore=false,focus=null,background=false) {
  const version=++requestId;
  root.setAttribute("aria-busy","true");
  try {
    const res=await frappe.call({method:"tongjianyun.canteen_ops.home.dashboard", type:"GET", args:{queue_scope:model?.queue_scope || "all",...args}});
    if (version!==requestId || !root.isConnected || viewer!==frappe.session.user) return;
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
    if(!background){
      taskPage=0;
      taskQuery="";
      taskArea="all";
      queueFilter="all";
    }else if(queueFilter==="blocked"&&!model.waiting?.some(t=>t.blocked)) queueFilter="mine";
    frappe.tjyKitchenWatch?.(root,frappe.tjyKitchenWaitingDay(model.waiting),()=>{
      if(version!==requestId || root.hasAttribute("aria-busy"))return false;
      return load({company:model.company,canteen:model.canteen,service_date:model.date},false,null,true);
    });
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
  if(a.kind==="intelligence") {
    return frappe.prompt([{fieldname:"note",fieldtype:"Small Text",label:"跟进说明（仅登记提醒，不改变原单）",reqd:1}],async ({note})=>{
      await frappe.call({method:"tongjianyun.tongjianyun_intelligence.api.follow",type:"POST",
        args:{site:a.canteen,name:a.name,note},freeze:true});
      await choose(model.date);
    },"登记跟进","保存");
  }
  if(a.kind==="provision" && model.can_manage_accounts) return frappe.tjyOpenProvisioning(a.company,{refresh:()=>load({company:model.company,canteen:model.canteen,service_date:model.date},false,null,true)});
  if(a.kind==="control") return openControl(a.view,a.date,a.tab);
  if(a.kind==="week-flow") return frappe.tjyMealDesk.openServiceFlow({...a,act});
  if(a.kind==="report") return frappe.set_route("query-report",a.report,a.filters);
  if(a.kind==="opening-new") {
    if (a.doctype==="Student Batch Name") return openClassDialog(a.defaults.company);
    if (a.doctype==="Tongjianyun Food Sample" && a.defaults.meal_date) return frappe.tjyNewSample(a.defaults.meal_date,[a.defaults]);
    return frappe.new_doc(a.doctype,a.defaults);
  }
  if(a.kind==="list") {
    if(a.doctype==="Material Request" && a.open_request) frappe.tjyPendingRequest=a.open_request;
    frappe.route_options=a.filters || {};
    return frappe.set_route("List",a.doctype);
  }
  if(a.kind==="opening-supplier") {
    await frappe.require("/assets/tongjianyun/js/opening_supplier.js");
    return frappe.tjyOpeningSupplier(a.company,()=>choose(model.date));
  }
  if(a.doctype==="Tongjianyun Meal Publication" && ["form","new"].includes(a.kind)){
    if(a.kind==="new"&&!a.defaults?.meal_week)return frappe.new_doc(a.doctype,a.defaults);
    const publication=await frappe.tjyMealDesk.publicationBoard();
    return publication.open({name:a.name||"",meal_week:a.defaults?.meal_week||"",after:()=>choose(model.date)});
  }
  if(a.kind==="source-flow") return frappe.tjyMealDesk.openServiceFlow({doctype:a.doctype,name:a.name,act});
  if(a.kind==="form") {
    if(a.doctype==="Payment Entry" && a.view==="payment-review"){
      await frappe.require("/assets/tongjianyun/js/payment_review.js");
      return frappe.tjyPaymentReview(a.name);
    }
    if(a.doctype==="Meal Planning Week" && a.view==="optimize") frappe.tjy_week_task_destination={name:a.name,section:"optimize"};
    if(a.doctype==="Meal Planning Week" && a.view==="preparation") {
      frappe.tjy_week_task_destination={name:a.name,section:"preparation",item:a.item};
    }
    if(a.doctype==="Supplier Quotation")return frappe.set_route("meal-quote-review",{quotation:a.name});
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
  taskPage=0;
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
    taskPage=0;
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
root.addEventListener("click",event=>{
  const el=event.target.closest("button");
  if(!el || root.hasAttribute("aria-busy") || !model && el.dataset.cmd!=="retry") return;
  if(el.dataset.control) return openControl(el.dataset.control);
  if(el.dataset.action!==undefined) return act(actions[Number(el.dataset.action)]);
  if(el.dataset.date) return showDay(el.dataset.date);
  if(el.dataset.move) return choose(dateShift(model.date,Number(el.dataset.move)),`[data-move="${el.dataset.move}"]`);
  if(el.dataset.page) {
    taskPage+=Number(el.dataset.page);
    render();
    root.querySelector(".mh-worklist")?.focus({preventScroll:true});
    return;
  }
  const cmd=el.dataset.metric || el.dataset.cmd;
  switch(cmd) {
    case "retry-week": delete model.weekProgress;return loadWeekProgress(model);
    case "fold":
      weekFolded=el.getAttribute("aria-expanded")==="true";
      el.setAttribute("aria-expanded",String(!weekFolded));
      el.querySelector("span").textContent=weekFolded?"展开":"收起";
      fit();
      return;
    case "flow": return frappe.tjyMealDesk.openServiceFlow({canteen:model.canteen,week:model.date,act});
    case "catalog": return frappe.tjySuite?.open();
    case "today": return choose(model.today,'[data-cmd="today"]');
    case "week": {
      const weekday=date=>(new Date(date+"T00:00:00Z").getUTCDay()+6)%7;
      return choose(dateShift(model.today,weekday(model.date)-weekday(model.today)),'[data-cmd="week"]');
    }
    case "refresh": return load({service_date:model.date},true,'[data-cmd="refresh"]');
    case "retry": return load({},true);
    case "reload-checks": delete model.snapshot;return hydrate(model);
    case "family-menu": {
      const board=model;
      return frappe.call({method:"tongjianyun.canteen_ops.publication_board.shared",args:{canteen:board.canteen,week:board.date},type:"GET"}).then(({message})=>{
        if(model!==board)return;
        if(!message?.key)return frappe.msgprint("所选供餐周暂无已发布的食谱。");
        const url=location.origin+"/meal_family?key="+encodeURIComponent(message.key);
        const d=new frappe.ui.Dialog({title:"食谱公示",fields:[{fieldtype:"HTML",fieldname:"info"}],
          primary_action_label:"查看与打印",primary_action:()=>window.open(url,"_blank","noopener,noreferrer"),
          secondary_action_label:"复制家长链接",secondary_action:()=>frappe.utils.copy_to_clipboard(url)});
        d.fields_dict.info.$wrapper.text(message.site+" · "+message.start+" 起");
        d.show();
      });
    }
    case "accounts": return showAccounts();
    case "roles": return showRoles();
    case "health": return showHealth();
    case "campus": return openAssistant("campus",model.date);
    case "configure-flow": return frappe.tjySuite.configureFlow();
    case "native-flow": return window.open("/flow", "_blank", "noopener");
    case "assistant": return openAssistant();
    case "risk": return openAssistant("readiness",controlDay("readiness"));
    case "opening": return showOpening();
    case "review":
    case "history":
    case "alerts":
    case "late":
    case "all":
    case "mine":
    case "waiting":
    case "blocked":
    case "done":
    case "reset":
      if(el.dataset.metric || cmd==="reset" || cmd==="history") {taskArea="all";taskQuery="";}
      if(cmd!=="reset") queueFilter=cmd;
      taskPage=0;
      render();
      root.querySelector(`.mh-queue-tab[data-cmd="${queueFilter}"]`)?.focus({preventScroll:true});
      if(el.dataset.metric && root.clientWidth<650) root.querySelector(".mh-todos")?.scrollIntoView({block:"nearest"});
      break;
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
