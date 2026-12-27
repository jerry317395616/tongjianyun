(() => {
const paths = {
  home: '<path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"/><path d="M9 21v-7h6v7"/>',
  quote: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6M8 13h8m-8 4h5"/>',
  cart: '<path d="M3 4h2l2.2 10.5A2 2 0 0 0 9.2 16H18a2 2 0 0 0 1.9-1.4L22 8H6"/><circle cx="10" cy="20" r="1"/><circle cx="18" cy="20" r="1"/>',
  truck: '<path d="M1 5h14v12H1zM15 9h4l3 4v4h-7"/><circle cx="6" cy="18" r="2"/><circle cx="18" cy="18" r="2"/>',
  wallet: '<rect x="3" y="6" width="18" height="14" rx="2"/><path d="M3 8V6l13-3v3m5 6h-5v4h5"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-2a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v2"/>',
  chevron: '<path d="m9 6 6 6-6 6"/>',
  left: '<path d="m15 6-6 6 6 6"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  arrow: '<path d="M4 12h15m-6-6 6 6-6 6"/>',
  check: '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="m7.5 12 3 3 6-6"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18"/>',
  sort: '<path d="M4 6h16M4 12h11M4 18h6"/>',
  inbox: '<path d="M3 13 6 5h12l3 8v6H3zM3 13h5l2 3h4l2-3h5"/>',
  search: '<circle cx="10.5" cy="10.5" r="6"/><path d="m16 16 4.5 4.5"/>',
  paste: '<rect x="8" y="2" width="8" height="5" rx="1"/><path d="M16 4h3v17H5V4h3m1 8h6m-6 4h6"/>',
  download: '<path d="M12 3v12m-4-4 4 4 4-4M4 16v5h16v-5"/>',
  alert: '<path d="m12 3 10 17H2zM12 9v4m0 3h.01"/>',
  school: '<path d="M3 21h18M5 21V9l7-5 7 5v12M9 21v-5h6v5M9 11h6"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>'
};
const icon = key => '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + paths[key] + '</svg>';

const root = document.getElementById("supplier-portal");
const model = JSON.parse(root.dataset.model);
const quote = model.detail;
const board = model.dashboard;
const supplier = model.suppliers.find(record => record.name === model.supplier);
const quoteTab = Boolean(quote);
const safe = value => String(value ?? "").replace(/[&<>"']/g, ch => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[ch]);
const portalUrl = (params = {}) => "/meal-supplier?" + new URLSearchParams({supplier: model.supplier, ...params});

function nav(key, title, href, active) {
  return `<a class="nav-link${active ? " active" : ""}" href="${safe(href)}"${active ? ' aria-current="page"' : ""}>${icon(key)}${title}</a>`;
}

function navigation() {
  if(model.rights)return window.tjySupplier.nav({model,nav,portalUrl});
  return [
    nav("home", "工作台", model.urls.work, board?.tab === "work"),
    nav("quote", "询价与报价", model.urls.sent, quoteTab || board?.tab === "sent"),
    model.urls.admission?nav("list","我的准入",model.urls.admission,model.admission):"",
    model.urls.supply?nav("list","我的供货价",model.urls.supply,model.supply):"",
    nav("cart", "采购订单", "/purchase-orders", false),
    nav("truck", "待配送", model.urls.delivery, board?.tab === "delivery"),
    nav("wallet", "财务单据", "/purchase-invoices", false),
  ].join("");
}

function frame(content) {
  return `<div class="shell">
    <aside class="sidebar">
      <a class="brand" href="${safe(model.rights?portalUrl():model.urls.work)}">
        <img src="/assets/tongjianyun/images/tongjianyun-logo-20261029.svg" alt="">
        <div><strong>童健云</strong><small>供应商协同中心</small></div>
      </a>
      <nav class="nav-block" aria-label="主导航">${navigation()}</nav>
      <div class="nav-account">${nav("user", "我的账号", "/me", false)}</div>
    </aside>
    <main class="main">
      <header class="topbar">
        <div class="crumbs">${quoteTab ? `<a href="${safe(model.urls.work)}">工作台</a>${icon("chevron")}<strong>${safe(quote.name)}</strong>` : model.admission?"<strong>我的准入</strong>":model.supply?"<strong>我的供货价</strong>":"<strong>供应商工作台</strong>"}</div>
        <button type="button" class="tjy-flow-open" data-tjy-flow="${safe(model.supplier)}">智能解读</button>
        <details class="account-menu">
          <summary class="account"><span class="avatar">供</span><span>${safe(supplier.supplier_name || supplier.name)}</span>${icon("down")}</summary>
          <div class="account-links">
            ${model.suppliers.length > 1 ? model.suppliers.map(row =>
              `<a href="${safe(portalUrl({supplier: row.name}))}">${safe(row.supplier_name || row.name)}</a>`).join("") : ""}
            <a href="/me">我的账号</a>
            <button class="account-logout" type="button">退出登录</button>
            <p class="account-error" role="alert" hidden></p>
          </div>
        </details>
      </header>
      <nav class="mobile-nav" aria-label="门户导航">${navigation()}</nav>
      ${content}
    </main>
  </div>`;
}

function stat(key, label, count, unit, href, active) {
  return `<a class="stat${active ? " current" : ""}" href="${safe(href)}">
    <span class="tile-icon">${icon(key)}</span>
    <div><h2>${label}</h2><p><strong>${count}</strong>${unit}</p></div>
    ${icon("chevron").replace("<svg ", '<svg class="stat-arrow" ')}
  </a>`;
}

function task(row, sent = false) {
  const date = row.due_date ? "最早需求 " + safe(row.due_date) : "到货时间待确认";
  return `<article class="task">
    <div class="task-info"><span class="task-icon">${icon("quote")}</span>
      <div>
        <div class="task-title"><h3>${safe(row.company)} · 食材询价</h3><span class="badge${sent ? " sent" : ""}">${safe(row.state)}</span></div>
        <p class="task-kv"><span>${safe(row.name)}</span><span>${row.row_count} 行食材</span><span>${date}</span>${!sent && row.custom_tjy_quote_deadline ? `<strong class="quote-limit">报价截止 ${safe(String(row.custom_tjy_quote_deadline).slice(0,16))}</strong>`:""}</p>
        ${sent ? `<p class="task-preview">报价单 ${safe(row.quote)}</p>` :
          `<p class="task-preview">${row.preview.map(safe).join("、")}${row.row_count > row.preview.length ? "等" : ""}</p>`}
      </div>
    </div>
    <a class="button${sent ? "" : " primary"}" href="${safe(row.url)}">${sent ? "查看报价" : row.state === "报价草稿" ? "继续报价" : "去报价"} ${icon("arrow")}</a>
  </article>`;
}

function empty(text) {
  return `<div class="empty dashboard-empty">${icon("inbox")} ${text}</div>`;
}

function errorMessage(payload) {
  try {
    const first = JSON.parse(payload._server_messages)[0];
    const template = document.createElement("template");
    template.innerHTML = JSON.parse(first).message;
    return template.content.textContent.trim();
  } catch {
    return "操作未完成，请刷新页面后重试。";
  }
}

async function portalRequest(action, body) {
  const response = await fetch("/api/method/tongjianyun.meal_supplier_portal." + action, {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Frappe-CSRF-Token": frappe.csrf_token},
    body: JSON.stringify(body),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok || !payload.message) throw Error(errorMessage(payload));
  return payload.message;
}

const deliveryActions = {
  "待接单":["已接单","确认接单"], "已接单":["备货","开始备货"], "备货":["分拣","开始分拣"],
  "分拣":["配送","确认发货"], "配送":["到货","登记到货"],
};

function deliveryCard(order) {
  const batches = order.batches || [];
  const active = batches.filter(b=>!["拒接","已验收"].includes(b.progress));
  return `<article class="task shipment">
    <div class="task-info"><span class="task-icon">${icon("truck")}</span>
      <div><div class="task-title"><h3>${safe(order.company)}</h3></div>
      <p class="task-kv"><span>${safe(order.name)}</span><span>需求日 ${safe(order.schedule_date || "待确认")}</span></p></div>
    </div>
    <a class="button" href="/purchase-orders/${encodeURIComponent(order.name)}">查看订单 ${icon("arrow")}</a>
    ${active.length?"":'<p class="ship-wait">等待采购员安排配送，建立批次后即可接单。</p>'}
    ${batches.map(b=>`<div class="ship-row"><div><strong>${safe(b.name)}</strong>
       <p>预计 ${safe(b.date)} · ${safe(b.role)} · ${safe(b.label)}</p></div>
       <button class="button ${deliveryActions[b.progress]?"primary":""}" type="button" data-batch="${safe(b.name)}">
        ${b.progress==="待接单"?"核对并接单":deliveryActions[b.progress]?"办理配送":"查看批次"}</button></div>`).join("")}
  </article>`;
}

function bindDelivery() {
  const dlg=document.createElement("dialog");
  dlg.className="portal-dialog ship-dialog";
  dlg.setAttribute("aria-label","配送批次详情");
  root.append(dlg);
  let current, busy=false, changed=false;
  const find=s=>dlg.querySelector(s);
  const complete=i=>i.lot && i.made && i.expires;
  const close=()=>{
    if(busy)return;
    dlg.close();
    if(changed)window.location.reload();
  };
  dlg.oncancel=e=>{e.preventDefault();close();};
  function draw(d) {
    current=d;
    const allowed=right=>!model.rights||model.rights.includes(right);
    const editable=d.writable && allowed("pack") && ["已接单","备货","分拣"].includes(d.progress);
    const pending=d.items.filter(i=>!complete(i)).length;
    const byCode=new Map();
    d.items.forEach((r,idx)=>{
      if(complete(r))return;
      if(!byCode.has(r.code))byCode.set(r.code,[]);
      byCode.get(r.code).push(idx);
    });
    const action=d.writable && allowed(d.progress==="待接单"?"accept":["已接单","备货"].includes(d.progress)?"pack":"ship") && deliveryActions[d.progress];
    const reject=d.writable && allowed("accept") && ["待接单","已接单"].includes(d.progress);
    const canAct=action && (d.progress!=="分拣" || (d.can_ship&&!pending));
    const step=d.step || {};
    dlg.innerHTML=`<header><div><h2>${safe(d.name)} · ${safe(d.progress)}</h2>
      <p>${safe(d.company)} · 预计到货 ${safe(d.expected)} · ${safe(d.order)}</p></div>
      <button class="button" type="button" data-do="close">关闭</button></header>
      <div class="ship-hint">${safe(d.reason||step.instruction||"请核对配送记录。")}</div>
      ${d.overdue && d.progress==="待接单"?'<label>原计划已过期，请填写与学校确认的到货日 <input type="date" data-agreed required></label>':""}
      <div class="ship-section"><strong>配送明细 · ${new Set(d.items.map(i=>i.code)).size} 种 · ${d.items.length} 行</strong>
      ${editable&&pending?`<label><input type="checkbox" data-all> 全选待补录 <b>${pending}</b> 行</label>`:""}</div>
      ${editable&&pending?`<div class="ship-hint">同批勾选
        <select data-group aria-label="按同种食材勾选待补录行"><option value="">选择食材（仅勾选该食材）</option>
        ${Array.from(byCode.values(),ids=>`<option value="${ids[0]}">${safe(d.items[ids[0]].title)} · ${ids.length} 行</option>`).join("")}</select>
        <span data-picked>未选食材</span></div>`:""}
      <div class="ship-scroll">${d.items.map((i,idx)=>`<label class="ship-item">
        ${editable&&!complete(i)?`<input type="checkbox" data-line="${idx}">`:""}
        <span>${safe(i.title)}<small>${complete(i)?safe(i.lot+" · "+i.made+" 至 "+i.expires):"批次资料待补录"}</small></span>
        <b>${safe(i.qty)} ${safe(i.unit)}</b></label>`).join("")}</div>
      ${editable&&pending?`<section class="ship-lots">
        <p>仅勾选生产日期和有效期相同、批号信息一致的食材。发货前须补齐所有行。</p>
        <label>批号来源<select name="source"><option>上游原批号</option><option>供应商自编</option><option>未提供上游批号</option></select></label>
        <label data-code>上游原批号<input name="code" maxlength="140" placeholder="包装或随货单上的批号"></label>
        <label>生产日期<input type="date" name="made"></label>
        <label>有效期至<input type="date" name="expires"></label>
        <button type="button" class="button" data-do="lots">保存所选批次资料</button>
      </section>`:""}
      <p class="error-text" role="alert"></p>
      <div class="dialog-actions">
        ${reject?'<button type="button" class="button" data-do="reject">拒接</button>':""}
        ${action?`<button type="button" data-do="advance" class="button primary" ${canAct?"":"disabled"}>${action[1]}</button>`:""}
      </div>`;
  }
  async function load(name) {
    const params=new URLSearchParams({supplier:model.supplier,name});
    const res=await fetch("/api/method/tongjianyun.meal_supplier_portal.delivery_detail?"+params,{cache:"no-store"});
    const data=await res.json();
    if(!res.ok||!data.message)throw Error(errorMessage(data));
    draw(data.message);
  }
  const selected=()=>Array.from(dlg.querySelectorAll("[data-line]:checked"));
  dlg.onchange=e=>{
    if(e.target.name==="source")find("[data-code]").hidden=e.target.value!=="上游原批号";
    if(e.target.hasAttribute("data-all"))dlg.querySelectorAll("[data-line]").forEach(el=>el.checked=e.target.checked);
    if(e.target.hasAttribute("data-group")){
      const idx=e.target.value;
      dlg.querySelectorAll("[data-line]").forEach(el=>{
        el.checked=idx!=="" && current.items[el.dataset.line].code===current.items[idx].code;
      });
    }else if(find("[data-group]")&&e.target.matches("[data-line],[data-all]"))find("[data-group]").value="";
    const all=find("[data-all]");
    if(all){
      const picked=selected().map(el=>current.items[Number(el.dataset.line)]);
      const count=picked.length;
      const units=new Set(picked.map(r=>r.unit));
      const total=units.size===1?" · 共 "+Number(picked.reduce((sum,r)=>sum+Number(r.qty),0).toFixed(6))+" "+picked[0].unit:"";
      find("[data-picked]").textContent="已选 "+new Set(picked.map(r=>r.code)).size+" 种 · "+count+" 行"+total;
      all.checked=count===dlg.querySelectorAll("[data-line]").length;
      all.indeterminate=count>0&&!all.checked;
      find('[data-do="lots"]').textContent="保存所选批次资料（"+count+" 行）";
    }
  };
  function lotPayload(){
    const val=k=>find('[name="'+k+'"]').value.trim();
    const lot={lot_source:val("source"),lot_number:val("code"),manufactured_on:val("made"),expires_on:val("expires")};
    if(!selected().length)throw Error("请先勾选要补录的食材。");
    if(lot.lot_source==="上游原批号"&&!lot.lot_number)throw Error("请填写上游原批号。");
    if(!lot.manufactured_on||!lot.expires_on||lot.expires_on<lot.manufactured_on)throw Error("请核对生产日期和有效期。");
    const grouped=new Map();
    for(const el of selected()){
      const i=current.items[Number(el.dataset.line)];
      if(!grouped.has(i.code))grouped.set(i.code,[]);
      grouped.get(i.code).push(i.id);
    }
    return Array.from(grouped,([item_code,row_names])=>({item_code,row_names,lots:[lot]}));
  }
  dlg.onclick=async e=>{
    const cmd=e.target.closest("[data-do]")?.dataset.do;
    if(!cmd||busy)return;
    if(cmd==="close")return close();
    const data={name:current.name,supplier:model.supplier,modified:current.modified};
    const error=find(".error-text");
    error.textContent="";
    try{
      if(cmd==="lots"){
        data.groups=lotPayload();
        data.target="批号";
        if(!window.confirm("确认给所选 "+selected().length+" 行保存相同的日期及批号信息？"))return;
      }else if(cmd==="reject"){
        const reason=window.prompt("请填写拒接原因，采购员将据此重新安排。");
        if(reason===null)return;
        if(!reason.trim())throw Error("请填写拒接原因。");
        data.note=reason.trim();
        data.target="拒接";
      }else{
        const [target,label]=deliveryActions[current.progress];
        if(target==="已接单" && current.overdue){
          data.agreed_day=dlg.querySelector("[data-agreed]").value;
          if(!data.agreed_day)throw Error("请填写协商到货日。");
        }
        if(selected().length)throw Error("请先保存批次资料，或取消勾选后继续。");
        if(!window.confirm(current.name+" · "+label+"？"+(target==="配送"?"发货后批号和日期将锁定。":"")))return;
        data.target=target;
      }
      busy=true;
      dlg.setAttribute("aria-busy","true");
      await portalRequest("update_delivery",data);
      changed=true;
      await load(data.name);
    }catch(err){error.textContent=err.message||"办理失败，请刷新后核对批次。";}
    finally{busy=false;dlg.removeAttribute("aria-busy");}
  };
  root.addEventListener("click",async e=>{
    const name=e.target.closest("[data-batch]")?.dataset.batch;
    if(!name||busy)return;
    dlg.innerHTML='<p class="error-text">加载配送批次…</p><button type="button" data-do="close" class="button">关闭</button>';
    dlg.showModal();
    busy=true;
    try{await load(name);}
    catch(err){find(".error-text").textContent=err.message||"读取失败，请刷新。";}
    finally{busy=false;}
  });
}

function boardView() {
  const counts = board.pending.length;
  const showSent = board.tab === "sent";
  const showDelivery = board.tab === "delivery";
  const actionable = board.deliveries.flatMap(o=>o.batches||[]).filter(b=>deliveryActions[b.progress]);
  const orders = showDelivery ? board.deliveries.map(deliveryCard).join("") : "";
  const tasks = showSent ? board.sent.map(row => task(row, true)).join("") || empty("暂无已报送的报价")
    : showDelivery ? orders || empty("暂无待配送订单")
    : board.pending.map(row => task(row)).join("") || empty("暂无待报价询价");
  return `<div class="content">
    <section class="hero">
      <h1>${showDelivery?`配送订单 ${board.deliveries.length} 张 · 待我办理 ${actionable.length} 批`:showSent?"已报送报价":counts ? `有 ${counts} 张询价待报价` : "暂无待报价询价"}</h1>
      <p>${showDelivery?"采购员安排批次后，在这里接单、备货、发货并登记到货。":showSent?"按最近报送时间查看园方确认情况。":counts ? "核对到货日期和食材数量，填写单价后报送给园方。" : "新收到的园方询价会出现在待办列表中。"}</p>
    </section>
    <section class="stats" aria-label="办理情况">
      ${stat("quote", "待报价", counts, "张", model.urls.work, !showSent && !showDelivery)}
      ${stat("truck", "待我配送", actionable.length, "批", model.urls.delivery, showDelivery)}
      ${stat("check", "已报送", board.sent.length, "张", model.urls.sent, showSent)}
    </section>
    ${!showDelivery&&!showSent&&board.deliveries.length?`<section class="panel ship-reminder"><strong>${actionable.length?"有 "+actionable.length+" 批配送待你办理":"暂无需你办理的配送批次"}</strong><a class="button" href="${safe(model.urls.delivery)}">查看配送订单 ${icon("arrow")}</a></section>`:""}
    <section class="panel">
      <header class="panel-head"><h2>${showSent ? "报价记录" : showDelivery ? "待配送订单" : "待处理事项"}</h2>
        ${showSent ? "" : '<span class="quiet">' + icon("sort") + (showDelivery ? '按需求日期' : '按报价截止时间优先') + '</span>'}
      </header>
      <div class="queue tasks">${tasks}</div>
    </section>
    ${!showSent && !showDelivery ? `<section class="panel archive">
      <header class="panel-head"><h2>最近报价</h2>
        <a class="quiet" href="${safe(model.urls.sent)}">查看报价记录 ${icon("arrow")}</a></header>
      ${board.sent.length ? '<div class="queue tasks">' + board.sent.slice(0, 3).map(row => task(row, true)).join("") + "</div>"
        : empty("暂无已报送的报价")}
    </section>` : ""}
  </div>`;
}

function validityView() {
  const editable = (!quote.quote && !quote.ended) || quote.can_supply_validity;
  const hint = quote.can_supply_validity
    ? "补填有效期后，园方可继续核对这份已报送报价。"
    : "价格有效至所选日期（含当日），提交报价时必填。";
  return `<section class="panel validity-panel" aria-label="报价有效期">
    <div class="validity-title">
      ${icon("calendar")}
      <div><label for="quote-validity">报价有效期至</label>
        ${editable ? `<p>${hint}</p>` : ""}</div>
    </div>
    ${editable ? `<div class="validity-controls">
      <input type="date" id="quote-validity" min="${safe(quote.min_valid_till)}"
        value="${safe(quote.valid_till)}" aria-label="报价有效期至" required>
      ${quote.can_supply_validity ? '<button type="button" class="button primary" id="submit-validity">提交有效期</button>' : ""}
    </div>` : `<span class="validity-date">${safe(quote.valid_till || "待园方补录")}</span>`}
  </section>
  <p id="validity-status" class="validity-status" role="status" hidden></p>`;
}

function quoteView() {
  const dates = [...new Set(quote.rows.map(row => row.schedule).filter(Boolean))].sort();
  const sent = Boolean(quote.quote || quote.ended);
  return `<div class="content quote-content">
    <div class="quote-title"><h1>${sent ? "食材报价" : "填写食材报价"}</h1><span class="badge draft" id="quote-state">${safe(quote.state)}</span></div>
    <div class="quote-meta">
      <span>${icon("school")} 园所 <strong>${safe(quote.company)}</strong></span>
      <span>${icon("calendar")} 询价日期 <strong>${safe(quote.date)}</strong></span>
      <span>${icon("list")} 食材明细 <strong>${quote.rows.length} 行</strong></span>
    </div>
    ${quote.quote ? `<p class="quote-receipt"><strong>${quote.quote.docstatus ? "园方已确认报价" : "报价已报送，等待园方确认"}</strong>
      <a class="quiet" href="/supplier-quotations/${encodeURIComponent(quote.quote.name)}">${safe(quote.quote.name)} ${icon("arrow")}</a></p>` : ""}
    ${quote.correction ? `<section class="panel validity-panel"><div><strong>园方退回意见</strong>
      <p>${safe(quote.correction.reason)}</p>
      ${quote.correction.items.length?`<p>请核对　${quote.rows.filter(r=>quote.correction.items.includes(r.id)).map(r=>safe(r.number+" "+r.label)).join("、")}</p>`:""}
      <small>${quote.ended?"询价已截止，请联系园方。":"修改后请重新报送，原报价将保留在审核记录中。"}</small></div></section>` : ""}
    ${quote.deadline ? `<p class="subtle">报价截止时间 ${safe(String(quote.deadline).slice(0,16))}</p>` : ""}
    ${validityView()}
    <div class="quote-grid">
      <section class="panel table-card">
        <header class="panel-head">
          <div><h2>食材清单</h2><p class="subtle">单价按清单中的采购单位填写。</p></div>
          ${sent ? "" : `<div class="quote-bulk"><button class="button" id="undo-reuse" type="button" hidden>撤销补价</button><button class="button" id="reuse-price" type="button">同品填价</button><button class="button" id="paste-prices" type="button">${icon("paste")} 粘贴 Excel 单价</button></div>`}
        </header>
        <div class="table-filters">
          <label class="field-control search">${icon("search")}<input id="search-items" type="search" aria-label="搜索食材" placeholder="搜索食材名称或编码"></label>
          <label class="field-control">${icon("calendar")}<select id="due-date" aria-label="按需求日期筛选">
            <option value="">全部需求日期</option>${dates.map(date => `<option>${safe(date)}</option>`).join("")}</select></label>
          ${sent ? "" : '<label class="only"><input type="checkbox" id="only-missing"> 只看未报价</label>'}
        </div>
        <div class="table-wrap"><table aria-label="询价食材">
          <colgroup><col style="width:27%"><col style="width:18%"><col style="width:10%"><col style="width:10%"><col style="width:20%"><col style="width:15%"></colgroup>
          <thead><tr><th>食材</th><th>需求日期</th><th>数量</th><th>单位</th><th>单价（${safe(quote.currency)}）</th><th>小计</th></tr></thead>
          <tbody id="quote-rows"></tbody>
        </table></div>
        <footer class="table-page">
          <span id="page-status"></span>
          <nav class="pagination" aria-label="分页">
            <button class="page-button" id="prev-page" type="button" aria-label="上一页">${icon("left")}</button>
            <span id="page-number"></span>
            <button class="page-button" id="next-page" type="button" aria-label="下一页">${icon("chevron")}</button>
          </nav>
        </footer>
      </section>
      <aside class="rail" aria-label="本次报价">
        <section class="panel rail-card">
          <h2>报价进度</h2>
          <p class="number"><strong data-filled></strong> / ${quote.rows.length} 行已填</p>
          <div class="meter" id="quote-meter" role="progressbar" aria-valuemin="0" aria-valuemax="${quote.rows.length}" aria-label="已报价行数"><span></span></div>
          <p class="remaining" id="quote-remaining"></p>
          <div class="subtotal"><span>已填明细小计</span><strong id="quote-total"></strong></div>
        </section>
        ${sent ? "" : `<section class="panel rail-card">
          <h2>用 Excel 批量填价</h2>
          <p class="hint">下载报价表填写单价，再复制「明细编号、单价」两列。粘贴后先核对预览。</p>
          <button type="button" class="quiet" id="export-prices">${icon("download")} 下载报价表</button>
        </section>`}
        ${quote.overdue ? `<section class="panel rail-card alert">
          <div class="inline">${icon("alert")}<h2>请确认到货时间</h2></div>
          <p class="hint">有 ${quote.overdue} 行需求日期早于询价日期。可与园方确认实际到货安排。</p>
        </section>` : ""}
        ${sent ? "" : `<details class="panel rail-card quote-remarks"${quote.notes ? " open" : ""}>
          <summary>报价备注</summary><textarea id="quote-notes" maxlength="1500" aria-label="报价备注" placeholder="如有说明，可填写后一起报送。">${safe(quote.notes)}</textarea>
        </details>`}
      </aside>
    </div>
  </div>
  ${sent ? "" : `<div class="bottom-bar">
    <div class="bottom-inner">
      <div class="status">已填 <strong><span data-filled></span> / ${quote.rows.length}</strong> 行 <span id="save-status" class="save-status" role="status"></span></div>
      <div class="action"><button class="button" type="button" id="save-quote">保存草稿</button>
        <button class="button primary" type="button" id="review-quote">${quote.correction?"重新报送":"提交报价"} ${icon("arrow")}</button></div>
    </div>
  </div>
  <dialog class="portal-dialog" id="quote-dialog" aria-labelledby="dialog-title"></dialog>`}`;
}

function runQuote() {
  const $field = id => document.getElementById(id);
  const prices = new Map(quote.rows.map(row => [row.id, String(row.rate ?? "")]));
  const entriesByNumber = new Map(quote.rows.map(row => [row.number, row]));
  const limit = 15;
  const readonly = Boolean(quote.quote || quote.ended);
  const amountFormatter = new Intl.NumberFormat("zh-CN", {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const quantityFormatter = new Intl.NumberFormat("zh-CN", {maximumFractionDigits: 6});
  const search = $field("search-items");
  const dates = $field("due-date");
  const missing = $field("only-missing");
  const rates = $field("quote-rows");
  let page = 0, changed = false, busy = false, revision = quote.revision;

  function valid(value) {
    const [whole, decimals = ""] = String(value).split(".");
    return /^[0-9]{1,12}(\.[0-9]+)?$/.test(value) && whole.length <= 12 && decimals.length <= quote.precision;
  }

  function clean(value) {
    return value.trim().replace(/^([0-9]{1,3})(,[0-9]{3})+(\.[0-9]+)?$/, grouped => grouped.replace(/,/g, ""));
  }

  function amount(row) {
    const price = prices.get(row.id);
    return valid(price) ? amountFormatter.format(Math.round((Number(price) * row.qty + Number.EPSILON) * 100) / 100) : "—";
  }

  function totals() {
    let filled = 0, subtotal = 0;
    for (const row of quote.rows) {
      const price = prices.get(row.id);
      if (!valid(price)) continue;
      filled += 1;
      subtotal += Math.round((Number(price) * row.qty + Number.EPSILON) * 100) / 100;
    }
    return {filled, subtotal, remaining: quote.rows.length - filled};
  }

  function updateTotals() {
    const state = totals();
    for (const count of root.querySelectorAll("[data-filled]")) count.textContent = state.filled;
    $field("quote-meter").setAttribute("aria-valuenow", state.filled);
    $field("quote-meter").firstElementChild.style.width = (state.filled / Math.max(1, quote.rows.length) * 100) + "%";
    $field("quote-remaining").textContent = state.remaining ? `还有 ${state.remaining} 行未填写有效单价` : "所有食材均已填写单价";
    $field("quote-total").textContent = quote.currency + " " + amountFormatter.format(state.subtotal);
  }

  function displayRows() {
    const term = search.value.trim().toLowerCase();
    const matches = quote.rows.filter(row =>
      (!dates.value || dates.value === row.schedule) && (!missing?.checked || !valid(prices.get(row.id))) &&
      (!term || [row.label, row.number, row.code].some(text => String(text).toLowerCase().includes(term))));
    const pages = Math.max(1, Math.ceil(matches.length / limit));
    page = Math.min(page, pages - 1);
    const current = matches.slice(page * limit, (page + 1) * limit);
    rates.innerHTML = current.map(row => {
      const value = prices.get(row.id);
      return `<tr data-key="${safe(row.id)}">
        <td><strong>${safe(row.label)}</strong>${quote.correction?.items.includes(row.id)?'<span class="badge draft">请修改</span>':""}<small>${safe(row.number)} · ${safe(row.code)}</small></td>
        <td data-label="需求日期">${safe(row.schedule || "—")}</td>
        <td data-label="数量">${quantityFormatter.format(row.qty)}</td><td data-label="单位">${safe(row.unit || "—")}</td>
        <td data-label="单价（${safe(quote.currency)}）"><input class="price${!value ? " blank" : !valid(value) ? " invalid" : ""}" type="text" inputmode="decimal"
          aria-label="${safe(row.label)} ${safe(row.number)} 单价" placeholder="填写单价" value="${safe(value)}"
          maxlength="${quote.precision + 14}"${readonly ? " readonly" : ""}></td>
        <td class="line-amount" data-label="小计">${amount(row)}</td>
      </tr>`;
    }).join("") || '<tr><td class="table-empty" colspan="6">没有符合条件的食材</td></tr>';
    $field("page-status").textContent = matches.length ? `显示 ${page * limit + 1}–${page * limit + current.length} 行，符合条件 ${matches.length} 行` : "显示 0 行";
    $field("page-number").textContent = (page + 1) + " / " + pages;
    $field("prev-page").disabled = page === 0;
    $field("next-page").disabled = page + 1 >= pages;
  }

  for (const input of [search, dates, missing].filter(Boolean)) {
    input.addEventListener(input === search ? "input" : "change", () => { page = 0; displayRows(); });
  }
  $field("prev-page").onclick = () => { page -= 1; displayRows(); };
  $field("next-page").onclick = () => { page += 1; displayRows(); };
  displayRows();
  updateTotals();
  const validity = $field("quote-validity");
  const validityStatus = $field("validity-status");

  function showValidityStatus(message) {
    validityStatus.textContent = message;
    validityStatus.hidden = !message;
  }

  if (validity) validity.addEventListener("input", () => showValidityStatus(""));

  function validityReady(required) {
    if (!required && !validity.value) return true;
    if (validity.reportValidity()) return true;
    showValidityStatus(validity.value ? "请选择今天或之后的有效期。" : "请填写报价有效期。");
    validity.focus();
    return false;
  }

  if (readonly) {
    const submitValidity = $field("submit-validity");
    if (submitValidity) submitValidity.onclick = async () => {
      if (!validityReady(true)) return;
      submitValidity.disabled = true;
      try {
        await quoteRequest("supply_validity", {name: quote.name, supplier: model.supplier, valid_till: validity.value});
        window.location.reload();
      } catch (error) {
        showValidityStatus(error.message);
      } finally {
        submitValidity.disabled = false;
      }
    };
    return;
  }

  const rowsById = new Map(quote.rows.map(row => [row.id, row]));
  const notes = $field("quote-notes");
  const save = $field("save-quote");
  const review = $field("review-quote");
  const dialog = $field("quote-dialog");

  function status(message, error = false) {
    const node = $field("save-status");
    node.textContent = message;
    node.classList.toggle("error", error);
  }

  function markChanged() {
    changed = true;
    status("有未保存的修改");
  }

  notes.addEventListener("input", markChanged);
  validity.addEventListener("input", markChanged);
  rates.addEventListener("input", event => {
    const input = event.target.closest(".price");
    if (!input) return;
    const line = input.closest("tr");
    const row = rowsById.get(line.dataset.key);
    const value = clean(input.value);
    prices.set(row.id, value);
    lastFill=lastFill.filter(entry=>entry.row.id!==row.id);
    undo.hidden=!lastFill.length;
    input.classList.toggle("blank", !value);
    input.classList.toggle("invalid", Boolean(value) && !valid(value));
    input.setAttribute("aria-invalid", String(Boolean(value) && !valid(value)));
    line.querySelector(".line-amount").textContent = amount(row);
    markChanged();
    updateTotals();
  });
  window.addEventListener("beforeunload", event => {
    if (changed) {
      event.preventDefault();
      event.returnValue = "";
    }
  });

  function openDialog(title, contents) {
    dialog.innerHTML = `<h2 id="dialog-title">${title}</h2>${contents}`;
    if (!dialog.open) dialog.showModal();
    dialog.querySelector("[data-close]").onclick = () => dialog.close();
  }

  const reuse=$field("reuse-price");
  const undo=$field("undo-reuse");
  let lastFill=[];
  function fillCandidates() {
    const groups=new Map();
    for (const row of quote.rows) {
      if (!row.code || !row.raw_unit || !row.factor) continue;
      const key=JSON.stringify([row.code,row.raw_unit,row.factor]);
      if (!groups.has(key)) groups.set(key,{rates:new Map(),empty:[],invalid:false});
      const group=groups.get(key), value=prices.get(row.id);
      if (!value) group.empty.push(row);
      else if (valid(value)) group.rates.set(value.includes(".")?value.replace(/0+$/,"").replace(/\.$/,""):value,value);
      else group.invalid=true;
    }
    const changes=[];
    for (const {rates,empty,invalid} of groups.values()) {
      if (invalid || rates.size!==1) continue;
      for (const row of empty) changes.push({row,price:rates.values().next().value});
    }
    return changes;
  }
  reuse.onclick=()=>{
    if (busy) return;
    const changes=fillCandidates();
    if (!changes.length) {
      openDialog("同品填价",'<p>请先为一种食材填写一个有效单价。仅补全同一食材、同一单位和相同换算率的空行。存在不同单价或格式错误时会跳过该食材。</p><div class="dialog-actions"><button class="button primary" data-close type="button">知道了</button></div>');
      return;
    }
    const rows=changes.map(({row,price})=>`<div><span>${safe(row.number)} · ${safe(row.label)} · ${safe(row.schedule)}</span><strong>${safe(price)}/${safe(row.unit)}</strong></div>`).join("");
    openDialog("核对同品填价",`<p>将补全所有日期的 ${changes.length} 个空行，含筛选范围外。已填写的价格保留。请确认各日单价一致。</p>
      <div class="paste-preview">${rows}</div><div class="dialog-actions">
      <button class="button" type="button" data-close>取消</button><button class="button primary" type="button" id="apply-reuse">确认填入</button></div>`);
    $field("apply-reuse").onclick=()=>{
      lastFill=changes;
      for (const {row,price} of changes) prices.set(row.id,price);
      undo.hidden=false;
      dialog.close();
      markChanged(); updateTotals(); displayRows();
      status(`已补全 ${changes.length} 行，请核对后保存草稿。`);
    };
  };
  undo.onclick=()=>{
    if (busy) return;
    for (const {row,price} of lastFill) if (prices.get(row.id)===price) prices.set(row.id,"");
    lastFill=[];
    undo.hidden=true;
    markChanged(); updateTotals(); displayRows();
  };

  function parsePaste(text) {
    const changes = [];
    const seen = new Set();
    for (const [index, line] of text.replace(/^\uFEFF/, "").split(/\r?\n/).entries()) {
      if (!line.trim()) continue;
      const cells = line.split(line.includes("\t") ? "\t" : ",").map(value => value.trim());
      if (cells[0] === "明细编号" && cells[1] === "单价") continue;
      if (cells.length !== 2) throw Error(`第 ${index + 1} 行需要两列，依次为明细编号、单价。`);
      const row = entriesByNumber.get(cells[0].toUpperCase());
      if (!row) throw Error(`第 ${index + 1} 行的明细编号不属于本次询价。`);
      if (seen.has(row.id)) throw Error(`明细 ${row.number} 重复出现。`);
      seen.add(row.id);
      if (!cells[1]) continue;
      const price = clean(cells[1]);
      if (!valid(price)) throw Error(`明细 ${row.number} 单价格式不正确，最多保留 ${quote.precision} 位小数。`);
      changes.push({row, price});
    }
    if (!changes.length) throw Error("没有可填入的单价。");
    return changes;
  }

  $field("paste-prices").onclick = () => {
    openDialog("粘贴 Excel 单价", `
      <p>从报价表复制「明细编号、单价」两列。空白单价会跳过。</p>
      <textarea id="paste-source" aria-label="Excel 内容" maxlength="400000" placeholder="R001    5.60"></textarea>
      <p id="paste-error" class="error-text" role="alert" hidden></p>
      <div class="dialog-actions"><button class="button" data-close type="button">取消</button>
        <button class="button primary" id="preview-paste" type="button">预览</button></div>`);
    $field("paste-source").focus();
    $field("preview-paste").onclick = () => {
      let changes;
      try { changes = parsePaste($field("paste-source").value); }
      catch (error) {
        const warn = $field("paste-error");
        warn.textContent = error.message;
        warn.hidden = false;
        return;
      }
      const preview = changes.slice(0, 15).map(({row, price}) =>
        `<div><span>${safe(row.number)} · ${safe(row.label)}</span><strong>${safe(prices.get(row.id) || "—")} → ${safe(price)}</strong></div>`).join("");
      openDialog("核对批量填价", `
        <p>将填入 ${changes.length} 行。已填写的同一明细会更新为本次粘贴的单价。</p>
        <div class="paste-preview">${preview}</div>
        <div class="dialog-actions"><button class="button" data-close type="button">取消</button>
          <button class="button primary" id="apply-paste" type="button">确认填入</button></div>`);
      $field("apply-paste").onclick = () => {
        lastFill=[];
        undo.hidden=true;
        for (const {row, price} of changes) prices.set(row.id, price);
        dialog.close();
        markChanged();
        updateTotals();
        displayRows();
      };
    };
  };

  $field("export-prices").onclick = () => {
    const csvCell = value => {
      const text = String(value ?? "");
      return '"' + (/^[=+\-@\t\r\n]/.test(text) ? "'" : "") + text.replace(/"/g, '""') + '"';
    };
    const fields = [["明细编号", "单价", "食材", "需求日期", "数量", "单位"],
      ...quote.rows.map(row => [row.number, prices.get(row.id), row.label, row.schedule, row.qty, row.unit])];
    const content = "\uFEFF" + fields.map(row => row.map(csvCell).join(",")).join("\r\n");
    const href = URL.createObjectURL(new Blob([content], {type: "text/csv;charset=utf-8"}));
    const link = document.createElement("a");
    link.href = href;
    link.download = quote.name + "-报价表.csv";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(href), 1000);
  };

  async function persist(send) {
    if (busy || !validityReady(send)) return;
    const invalidCount = [...prices.values()].filter(value => value !== "" && !valid(value)).length;
    if (invalidCount) {
      status(`有 ${invalidCount} 行单价格式不正确，请核对标红的输入框。`, true);
      return;
    }
    if (send && totals().remaining) return;
    busy = true;
    for (const button of [save, review, reuse, undo, $field("paste-prices")]) button.disabled = true;
    const sentPrices=JSON.stringify([...prices]), sentNotes=notes.value, sentValidity=validity.value;
    status(send ? "正在提交报价…" : "正在保存…");
    try {
      const result = await portalRequest("save_quote", {
        name: quote.name, supplier: model.supplier, prices: Object.fromEntries(prices),
        revision, notes: notes.value, send: send ? 1 : 0, valid_till: validity.value, correction:quote.correction?.token,
      });
      changed = sentPrices!==JSON.stringify([...prices]) || sentNotes!==notes.value || sentValidity!==validity.value;
      if (result.quote) {
        window.location.reload();
        return;
      }
      revision = result.revision;
      $field("quote-state").textContent = "报价草稿";
      status(changed?"上次草稿已保存，仍有新修改需要保存":"草稿已保存");
    } catch (error) {
      status(error.message || "操作未完成，请重试。", true);
    } finally {
      busy = false;
      for (const button of [save, review, reuse, undo, $field("paste-prices")]) button.disabled = false;
    }
  }

  save.onclick = () => { void persist(false); };
  review.onclick = () => {
    if (!validityReady(true)) return;
    const state = totals();
    if (state.remaining) {
      openDialog("还有食材待报价", `<p>有 ${state.remaining} 行单价待填写或核对。</p>
        <div class="dialog-actions"><button class="button" data-close type="button">返回</button>
          <button class="button primary" id="show-missing" type="button">查看待报价明细</button></div>`);
      $field("show-missing").onclick = () => {
        search.value = "";
        dates.value = "";
        missing.checked = true;
        page = 0;
        displayRows();
        dialog.close();
      };
      return;
    }
    openDialog("核对并提交报价", `<p>共 ${state.filled} 行。小计 ${safe(quote.currency)} ${amountFormatter.format(state.subtotal)}。</p>
      <p>报价有效期至 ${safe(validity.value)}。提交后由园方确认。</p>
      <div class="dialog-actions"><button class="button" data-close type="button">返回核对</button>
        <button class="button primary" id="send-quote" type="button">确认提交</button></div>`);
    $field("send-quote").onclick = () => { dialog.close(); void persist(true); };
  };
  return {
    hasUnsavedChanges: () => changed,
    discardChanges: () => { changed = false; },
  };
}

function bindLogout(quoteEditor) {
  const button = root.querySelector(".account-logout");
  const error = root.querySelector(".account-error");
  button.onclick = async () => {
    if (quoteEditor?.hasUnsavedChanges() && !window.confirm("当前报价还有未保存的修改。确定退出登录吗？")) return;

    button.disabled = true;
    button.textContent = "正在退出…";
    error.hidden = true;
    try {
      const response = await fetch("/api/method/logout", {
        method: "POST",
        credentials: "same-origin",
        headers: {"X-Frappe-CSRF-Token": frappe.csrf_token},
      });
      if (!response.ok) throw new Error("Logout request failed");
    } catch {
      error.textContent = "退出登录失败，请重试。";
      error.hidden = false;
      button.textContent = "退出登录";
      button.disabled = false;
      return;
    }

    quoteEditor?.discardChanges();
    window.location.replace("/login");
  };
}

root.innerHTML = frame(model.hub?'<section id="supplier-center"></section>':model.supply||model.admission?'<section class="tjy-rates"></section>':quoteTab ? quoteView() : boardView());
if(model.admission)window.tjyAdmissions.mount(root.querySelector(".tjy-rates"),"portal",model.supplier);
if(model.supply)window.tjyRates.mount(root.querySelector(".tjy-rates"),"portal",model.supplier);
bindLogout(quoteTab ? runQuote() : null);
if(board?.tab==="delivery"||model.hub)bindDelivery();
if(model.hub)window.tjySupplier.mount({root:root.querySelector("#supplier-center"),model,safe,icon,portalUrl});

window.addEventListener("pageshow", event => {
  if (event.persisted) window.location.reload();
});
})();
