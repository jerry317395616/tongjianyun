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
let model, requestId=0, expanded=false, waitingTab=false, actions=[];
function actionButton(action, style="mh-link", prefix="",suffix="") {
  if (!action) return '<span class="mh-dash">—</span>';
  const id=actions.push(action)-1;
  return `<button type="button" class="${style}" data-action="${id}">${prefix}${esc(action.label)}${suffix}</button>`;
}
function option(v,label,current) {
  return `<option value="${esc(v)}"${current===v ? " selected" : ""}>${esc(label)}</option>`;
}
function filters() {
  const companies=model.companies;
  const selector=(key,label,ico,html)=>`<label class="mh-control">${icon(ico)}<select data-field="${key}" aria-label="${label}">${html}</select>${icon("down")}</label>`;
  const school=selector("company","选择园所","school",companies.map(c=>option(c,c,model.company)).join(""));
  if (!model.canteen) return companies.length>1 ? `<div class="mh-toolbar">${school}</div>` : "";
  return `<div class="mh-toolbar">${school}
    ${selector("canteen","选择食堂","kitchen",model.sites.filter(s=>s.company===model.company).map(s=>option(s.name,s.canteen_name,model.canteen)).join(""))}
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
  [["童健云业务管理员"], ["Tongjianyun Meal Weekly Task", "Meal Planning Week", "Tongjianyun Canteen Receiving"]],
  [["膳食班级教师"], ["Tongjianyun Meal Class Feedback", "Tongjianyun Meal Diet Handover"]],
  [["膳食供应商"], ["Tongjianyun Canteen Delivery", "Tongjianyun Canteen Reconciliation"]],
  [["膳食园方负责人"], ["Tongjianyun Meal Safety Check", "Tongjianyun Meal Companion", "Tongjianyun Canteen Finding"]],
  [["膳食安全员"], ["Tongjianyun Meal Safety Check", "Tongjianyun Canteen Finding", "Tongjianyun Food Sample"]],
  [["膳食保健员"], ["Tongjianyun Meal Diet Arrangement", "Tongjianyun Meal Diet Handover"]],
  [["食谱审核员", "食谱编排员"], ["Meal Planning Week", "Tongjianyun Meal Weekly Task"]],
  [["标准配方审核员"], ["dish-recipe-review"]],
  [["膳食管理员"], ["meal-menu-rules", "dish-recipe-review"]],
  [["Purchase User", "Purchase Manager"], ["Material Request", "Purchase Order"]],
  [["Accounts User", "Accounts Manager"], ["Tongjianyun Canteen Reconciliation", "Tongjianyun Canteen Finance Request"]],
  [["膳食教育监管", "膳食食品安全监管", "膳食财政监管"], ["Tongjianyun Canteen Finding", "Tongjianyun Canteen Data Quality"]],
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
function openingRows(steps) {
  return steps.map(step=>`<li><div class="mh-opening-line"><strong>${esc(step.title)}</strong>
    <small class="mh-opening-status ${step.done?"mh-good":""}">${esc(step.status)}</small></div>
    <p>${esc(step.detail)}</p>${step.action?actionButton(step.action,"mh-link","",icon("arrow")):""}</li>`).join("");
}
function openingPanel(first) {
  const info=model.opening;
  if (!info) return "";
  const steps=[info.menu,info.supplier,info.credential,info.policy];
  const total=steps.length+1;
  const finished=steps.filter(step=>step.done);
  if (model.canteen) {
    const site=model.sites.find(row=>row.name===model.canteen);
    finished.unshift({title:"食堂档案",status:"已建档",detail:site?.canteen_name || model.company,done:true,
      action:{kind:"form",doctype:"Tongjianyun Canteen",name:model.canteen,label:"查看食堂档案"}});
  }
  const done=finished.length;
  const active=Boolean(first || model.waiting?.length);
  const compact=active || done===total;
  const lane=(title,symbol,entries)=>`<section class="mh-opening-lane"><h3>${icon(symbol)}${title}</h3>
    <ul>${openingRows(entries)}</ul></section>`;
  // Leave completed items accessible without obscuring the next action.
  const buying=[info.supplier,info.credential,info.policy];
  const current=buying.filter(step=>!step.done);
  return `<details class="mh-opening mh-panel" ${compact?"":"open"}><summary><span>${icon("checklist")}本园开办</span>
    <small>${done} / ${total} 项已完成 ${icon("down")}</small></summary><div class="mh-opening-columns">
    ${info.menu.done?"":lane("供餐安排","calendar",[info.menu])}
    ${current.length?lane("采购准备","kitchen",current):""}</div>
    ${finished.length?`<details class="mh-finished"><summary>已完成事项（${done}）</summary><ul>${openingRows(finished)}</ul></details>`:""}</details>`;
}
function openingHero() {
  const info=model.opening;
  const pending=[info.menu,info.supplier,info.credential,info.policy].find(s=>!s.done&&s.action);
  if (model.canteen && !pending) return "";
  const first=!model.canteen;
  const title=first ? (info.inactive?"本园暂无启用的食堂":"建立第一个食堂") : pending.action.label;
  const detail=first?"选择供餐方式，登记食堂场所、仓库或供餐单位。":pending.detail;
  const action=first?info.create:pending.action;
  return `<section class="mh-priority mh-art-kitchen mh-opening-hero"><div class="mh-priority-copy">
    <div class="mh-eyebrow">${icon("school")}${esc(model.company)}</div>
    <h2>${esc(title)}</h2><p>${esc(detail)}</p><div class="mh-opening-actions">
    ${action?actionButton(action,"mh-primary","",icon("arrow")):""}${first&&info.inactive?actionButton(info.inactive,"mh-link"):""}</div></div></section>`;
}
function priority(task) {
  const waiting=!task && model.opening && model.waiting?.[0];
  if (model.opening && !task && !waiting) {
    const opening=openingHero();
    if (opening) return opening;
  }
  if (waiting) {
    const stock=waiting.action?.doctype==="Tongjianyun Canteen Receiving";
    const title=stock?"等待库存主管复核":waiting.title;
    return `<section class="mh-priority mh-art-${esc(waiting.group)}"><div class="mh-priority-copy">
      <div class="mh-eyebrow">${icon("clock")}等待他人处理</div><h2>${esc(title)}</h2><p>${esc(waiting.detail)}</p>
      ${actionButton({...waiting.action,label:"查看进度"},"mh-primary","",icon("arrow"))}</div></section>`;
  }
  const theme=task?.group || (model.roles?.includes("采购审核员") ? "buying" : model.roles?.includes("库存主管") ? "stock" : "kitchen");
  const text=task ? task.title : model.canteen ? "当前待办已清空" : "暂无可查看的食堂";
  const detail=task?.detail || (!model.canteen ? "工作台需要可查看的食堂才能汇总待办。若需查看食堂待办，请联系园所管理员确认账号范围。" :
    model.waiting?.length ? `另有 ${model.waiting.length} 项正在等待他人处理。` : "");
  return `<section class="mh-priority mh-art-${theme}"><div class="mh-priority-copy">
    <div class="mh-eyebrow">${icon(task?"clock":"check")}${task?"优先处理":model.canteen?"我的待办":"食堂范围"}</div><h2>${esc(text)}</h2>
    ${detail?`<p>${esc(detail)}</p>`:""}${task?actionButton(task.action,"mh-primary","",icon("arrow")):businessLinks()}</div></section>`;
}
function todos() {
  const all=waitingTab?(model.waiting || []):model.todos;
  const shown=expanded?all:all.slice(0,5);
  const html=shown.map(t=>{
    const source=frappe.tjyMealDesk?.flowSource(t.action);
    const late=!waitingTab && t.deadline && t.date && t.date<model.today;
    return `<li><span class="mh-task-symbol ${late?"mh-overdue":""}">${icon(waitingTab?"clock":late?"calendar":"checklist")}</span>
      <div class="mh-task-text"><strong>${esc(t.title)}</strong><small>${late?`<b>已逾期 · ${dateLabel(t.date)}</b>　`:""}${esc(t.detail || "")}</small></div>
      ${source?actionButton({...source,kind:"source-flow",label:"来源流程"},"mh-link"):""}${actionButton(t.action,"mh-row-btn","",icon("chevron"))}</li>`;
  }).join("");
  const tab=(key,label,count,on)=>`<button type="button" data-cmd="${key}" aria-pressed="${on}" class="mh-queue-tab">${label} <span>${count}</span></button>`;
  return `<section class="mh-panel mh-todos" aria-label="个人事项"><div class="mh-queue-tabs">${tab("mine","我的待办",model.todos.length,!waitingTab)}${tab("waiting","等待他人",(model.waiting || []).length,waitingTab)}${model.sites.length>1?`<label class="mh-queue-scope"><select data-field="queue_scope" aria-label="待办范围">${option("all","全部授权食堂",model.queue_scope)}${option("canteen","当前食堂",model.queue_scope)}</select></label>`:""}</div>
    ${html?`<ul class="mh-worklist">${html}</ul>`:`<div class="mh-empty"><span class="mh-clear">${icon("check")}</span><strong>${waitingTab?"暂无等待他人处理的事项":"当前待办已清空"}</strong></div>`}
    ${all.length>5?`<button type="button" class="mh-more" data-cmd="expand" aria-expanded="${expanded}">${expanded?"收起":`查看全部 ${all.length} 项`}${icon("down")}</button>`:""}</section>`;
}
function context(task) {
  const preview=task?.context;
  const rows=preview?.rows || (model.today_meals || []).map(m=>[m.slot,m.status]);
  return `<section class="mh-panel mh-context"><div class="mh-panel-head"><h2>${icon(preview?"checklist":"spoon")}${esc(preview?.title || "今日餐次")}</h2></div>
    ${rows.length?`<dl>${rows.map(([label,value])=>`<div><dt>${!preview?icon(slotIcons[label]):""}${esc(label)}</dt><dd>${preview?esc(value):pill(value)}</dd></div>`).join("")}</dl>`:'<div class="mh-empty">今日暂无可查看的供餐安排</div>'}</section>`;
}
function calendar() {
  if (!model.days.length) return "";
  const tiles=model.days.map((d,i)=>`<button type="button" data-date="${esc(d.date)}" class="mh-day ${d.date===model.date?"mh-selected":""}" aria-pressed="${d.date===model.date}" aria-label="${esc(d.date+" "+dayLabels[i]+" "+d.status)}"><span class="mh-day-name">${dayLabels[i]}${d.date===model.today?'<b class="mh-now">今</b>':""}</span><span class="mh-day-date">${d.date.slice(5).replace("-",".")}</span>${pill(d.status)}</button>`).join("");
  return `<section class="mh-panel mh-week"><div class="mh-panel-head"><h2>${icon("calendar")}本周供餐 <span class="mh-meta">${dateLabel(model.days[0].date)} – ${dateLabel(model.days[6].date)}</span></h2><button type="button" class="mh-link" data-cmd="flow">查看总流程</button>${model.menu?actionButton(model.menu,"mh-link","",icon("arrow")):""}</div>
    <div class="mh-days">${tiles}</div></section>`;
}
function render() {
  actions=[];
  const first=model.todos[0];
  root.innerHTML=`<header class="mh-header"><div class="mh-title-line"><h1>我的工作台</h1><div class="mh-identity">${account()}<button class="mh-refresh" type="button" data-cmd="refresh" title="刷新工作台" aria-label="刷新工作台">${icon("refresh")}</button></div></div>${model.companies?.length?filters():""}</header>
    <div class="mh-grid" aria-live="polite">${priority(first)}${openingPanel(first)}${model.canteen ? todos()+context(first)+calendar()+meals() : ""}</div>`;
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
    waitingTab=!model.todos.length && Boolean(model.waiting?.length);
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
      {fieldname:"course", fieldtype:"Link", label:"关联课程", options:"Course", reqd:1, only_select:1,
        description:"选择本园课程，例如“小班课程”。", get_query:() => ({filters:{company}})},
      {fieldname:"start_date", fieldtype:"Date", label:"班级开始日期", reqd:1},
      {fieldname:"end_date", fieldtype:"Date", label:"班级结束日期", reqd:1,
        description:"起止日期应覆盖该班的供餐日。"},
    ],
    primary_action_label: "保存班级",
    async primary_action({batch_name, course, start_date, end_date}) {
      dialog.disable_primary_action();
      try {
        const {message} = await frappe.call({method:"frappe.client.insert", type:"POST", args:{doc:{
          doctype:"Student Batch Name", company, batch_name, course, start_date, end_date,
        }}});
        if (!message?.name) return;
        dialog.hide();
        await choose(model.date);
        frappe.show_alert({message:"班级已建立，可前往学生名册登记在读班级。", indicator:"green"});
      } finally {
        dialog.enable_primary_action();
      }
    },
  });
  if (frappe.model.can_create("Course")) {
    dialog.set_secondary_action(() => {
      dialog.hide();
      return frappe.new_doc("Course", {company});
    });
    dialog.set_secondary_action_label("新建课程");
  }
  return dialog.show();
}
async function act(a) {
  if(a.kind==="opening-new") {
    if (a.doctype==="Student Batch Name") return openClassDialog(a.defaults.company);
    return frappe.new_doc(a.doctype,a.defaults);
  }
  if(a.kind==="list") {
    frappe.route_options={};
    return frappe.set_route("List",a.doctype);
  }
  if(a.kind==="opening-supplier") {
    await frappe.require("/assets/tongjianyun/js/opening_supplier.js");
    return frappe.tjyOpeningSupplier(a.company,()=>choose(model.date));
  }
  if(a.kind==="new" && a.doctype==="Tongjianyun Meal Publication") return frappe.new_doc(a.doctype,a.defaults);
  if(a.kind==="source-flow") return frappe.tjyMealDesk.openServiceFlow({doctype:a.doctype,name:a.name,act});
  if(a.kind==="form") {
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
root.addEventListener("change",event=>{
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
  if (event.target.matches("input[type=date]") && event.target.showPicker) {
    try { event.target.showPicker(); } catch {}
    return;
  }
  const el=event.target.closest("button");
  if(!el || root.getAttribute("aria-busy")==="true") return;
  if(el.dataset.action!==undefined) return act(actions[Number(el.dataset.action)]);
  if(el.dataset.date) return choose(el.dataset.date,`[data-date="${el.dataset.date}"]`);
  switch(el.dataset.cmd){
    case "flow": return frappe.tjyMealDesk.openServiceFlow({canteen:model.canteen,week:model.date,act});
    case "today": return choose(model.today,'[data-cmd="today"]');
    case "refresh": return load({service_date:model.date},true,'[data-cmd="refresh"]');
    case "retry": return load({},true);
    case "mine":
    case "waiting":
      waitingTab=el.dataset.cmd==="waiting";expanded=false;render();root.querySelector(`[data-cmd="${el.dataset.cmd}"]`)?.focus({preventScroll:true});break;
    case "expand": expanded=!expanded;render();root.querySelector('[data-cmd="expand"]')?.focus({preventScroll:true});break;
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
