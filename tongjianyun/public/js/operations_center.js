/* Shared shell for the desk's scoped checks, analysis and draft previews. */
(() => {
  "use strict";
  const modules = {
    readiness:["operations_center","readiness"], issues:["issue_center","issues"],
    forecast:["supply_outlook","preview"], director:["director_board","board"],
    settlement:["settlement_preview","preview"],
  };
  const esc = v => String(v ?? "").replace(/[&<>"']/g, ch =>
    ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[ch]);
  const btn = (attrs,label,style="") => `<button type="button" class="oc-btn ${style}" ${attrs}>${esc(label)}</button>`;
  const totals = facts => `<div class="oc-kpis">${Object.entries(facts).map(([key,n]) =>
    `<div><span>${esc(key)}</span><b>${esc(n)}</b></div>`).join("")}</div>`;
  const empty = text => `<p class="oc-empty">${esc(text)}</p>`;
  const tone = state => ({"已核对":"good","已销项":"good","需处理":"bad","待整改":"bad",
                         "待跟进":"warn","待复核":"warn","待核对":"warn"})[state] || "quiet";

  function ask(title, message) {
    return new Promise(resolve => {
      const box = document.createElement("dialog");
      box.className="oc-shell oc-confirm";
      box.setAttribute("aria-label",title);
      box.innerHTML=`<form method="dialog"><h3>${esc(title)}</h3><p>${esc(message)}</p>
        <div class="oc-row"><button class="oc-btn" value="cancel" autofocus>取消</button>
          <button class="oc-btn is-main" value="ok">确认</button></div></form>`;
      box.onclose=()=>{box.remove();resolve(box.returnValue==="ok");};
      document.body.append(box);
      box.showModal();
    });
  }

  function checkList({body,data,openAction,issues,call}) {
    const {rows,candidates=[],recurring=[]}=data;
    const active=rows.filter(r=>r.state!=="已销项").length;
    const assigned=rows.filter(r=>r.finding && r.state!=="已销项").length;
    const tabs=issues?{
      "待跟进":r=>!r.finding,"待整改":r=>r.state==="待整改","待复核":r=>r.state==="待复核",
      "已逾期":r=>r.overdue,"已销项":r=>r.state==="已销项",
    }:{"需处理":r=>r.state==="需处理","待核对":r=>r.state==="待核对","已核对":r=>r.state==="已核对"};
    const filters=issues?{"全部":()=>true,"未完成":r=>r.state!=="已销项",...tabs}:{"全部":()=>true,...tabs};
    const root=document.createElement("section");
    root.className="oc-list";
    root.innerHTML=`<div class="oc-muted">${issues?
      `截至 ${esc(data.date)} 近 30 天线索及当日供餐准备 · 待跟进及未销项共 ${active} 项（含整改 ${assigned} 项） · 已销项另列近 90 天`:
      "按所选日期和岗位核对。缺少资料或未到办理时间的项目需后续确认。"}</div>
      <div class="oc-row"><nav class="oc-tabs">${Object.entries(filters).map(([label,fn])=>
        btn(`data-filter="${label}"`,`${label} ${rows.filter(fn).length}`)).join("")}</nav>
        <input class="oc-search" type="search" aria-label="搜索事项" placeholder="搜索事项、岗位或责任人"></div>
      ${recurring.length?`<div class="oc-row oc-muted">重复出现${recurring.map((r,i)=>
        btn(`data-repeat="${i}"`,`${r.title} · ${r.count}`)).join("")}</div>`:""}
      <div class="oc-list" data-rows></div>`;
    body.replaceChildren(root);
    const search=root.querySelector("input"),list=root.querySelector("[data-rows]");
    let filter=issues?"未完成":"全部", busy=false;
    function paint() {
      const q=search.value.trim().toLowerCase();
      root.querySelectorAll("[data-filter]").forEach(el=>{
        el.classList.toggle("is-picked",el.dataset.filter===filter);
        el.setAttribute("aria-pressed",String(el.dataset.filter===filter));
      });
      list.innerHTML=rows.map((r,i)=>{
        if(!filters[filter](r) || ![r.title,r.role,r.note,r.assignee,r.category].join(" ").toLowerCase().includes(q)) return "";
        const info=[r.category,r.date,r.role,r.assignee,r.due && "期限 "+r.due].filter(Boolean);
        return `<article class="oc-card oc-check">
          <span class="oc-tag is-${r.overdue?"bad":tone(r.state)}">${esc(r.state)}${r.overdue?" · 逾期":""}</span>
          <div class="oc-copy"><strong>${esc(r.title)}</strong><small>${esc(info.join(" · "))}</small>
            <div>${esc(r.note)}</div></div>
          <div class="oc-row">${r.action?btn(`data-source="${i}"`,r.action.label || "查看依据"):""}
            ${r.assignable?btn(`data-assign="${i}"`,"分派整改","is-picked"):""}</div>
        </article>`;
      }).join("") || empty("当前条件下没有可见事项");
    }
    search.oninput=paint;
    root.onclick=e=>{
      const button=e.target.closest("button");
      if(!button || busy) return;
      const {filter:f,repeat,source,assign}=button.dataset;
      if(f){filter=f;paint();}
      if(repeat!==undefined){filter="全部";search.value=recurring[repeat].title;paint();}
      if(source!==undefined) return openAction(rows[source].action);
      if(assign===undefined) return;
      const record=rows[assign],card=button.closest("article");
      if(card.querySelector("form")){card.querySelector("form").remove();return;}
      list.querySelector("form")?.remove();
      const form=document.createElement("form");
      form.className="oc-row";
      form.innerHTML=`<label>整改人<select required><option value="">请选择在岗人员</option>${candidates.map(r=>
        `<option value="${esc(r.value)}">${esc(r.label)}</option>`).join("")}</select></label>
        <label>整改期限<input type="date" required min="${esc(data.today)}" value="${esc(data.date<data.today?data.today:data.date)}"></label>
        <button type="submit" class="oc-btn is-main">创建整改单</button><span role="status"></span>`;
      card.append(form);
      const select=form.querySelector("select");
      select.focus();
      form.onsubmit=async e=>{
        e.preventDefault();
        const due_date=form.querySelector("input").value, assigned_to=select.value;
        if(busy || !await ask("确认分派整改",`将「${record.title}」交给 ${select.selectedOptions[0].text}，期限 ${due_date}。整改后须由其他有权人员复核。`) || !form.isConnected) return;
        busy=true;
        form.querySelector("button").disabled=true;
        try {
          const result=await call("assign",{key:record.key,assigned_to,due_date});
          if(form.isConnected && result?.name) return openAction({kind:"form",doctype:"Tongjianyun Canteen Finding",name:result.name});
        } catch {
          if(form.isConnected) form.querySelector("span").textContent="分派未完成，请刷新并核对期限与人员权限。";
        } finally {busy=false;form.querySelector("button").disabled=false;}
      };
    };
    paint();
  }

  function settlement({body,data,openAction,call}) {
    const root=document.createElement("section");
    root.className="oc-list";
    root.innerHTML=totals(data.facts)+data.notes.map(n=>`<div class="oc-muted">${esc(n)}</div>`).join("")+
      (data.groups.map((g,i)=>`<div class="oc-card oc-list">
        <div class="oc-row"><strong>${esc(g.supplier)}</strong><span class="oc-muted">${esc(g.start)} 至 ${esc(g.end)} · ${esc(g.currency)}</span>
        ${g.can_create?btn(`data-create="${i}"`,"生成对账草稿","is-main"):`<span class="oc-tag is-warn">${esc(g.reason)}</span>`}</div>
        <details ${i===0?"open":""}><summary>核对 ${g.lines.length} 行入库明细</summary>
          <div class="oc-scroll"><table><thead><tr><th>食材</th><th>入库量</th><th>入库单</th><th>争议</th></tr></thead>
          <tbody>${g.lines.map(l=>`<tr><td>${esc(l.item_name)}</td><td>${esc(l.quantity)} ${esc(l.uom)}</td><td>${esc(l.purchase_receipt)}</td><td>${l.disputed?"待核对":"—"}</td></tr>`).join("")}</tbody></table></div>
        </details><span role="status"></span></div>`).join("") || empty("本月暂无可以对账的入库记录"));
    body.replaceChildren(root);
    root.onclick=async e=>{
      const button=e.target.closest("[data-create]");
      if(!button || button.disabled) return;
      const g=data.groups[button.dataset.create];
      if(!await ask("生成对账草稿",`${g.supplier} · ${g.start} 至 ${g.end}，共 ${g.lines.length} 行。请核对完整账期及争议行，确认后仅保存草稿。`) || !root.isConnected) return;
      button.disabled=true;
      try {
        const result=await call("create_draft",{fingerprint:g.fingerprint});
        if(root.isConnected && result?.name) return openAction({kind:"form",doctype:result.doctype,name:result.name});
      } catch {
        button.closest(".oc-card").querySelector("[role=status]").textContent="生成未完成，请刷新后核对原单和权限。";
      } finally {button.disabled=false;}
    };
  }

  async function open({view,date,canteen,site,controls,act,askAI,topics,tab}) {
    if(!modules[view] || !controls[view] || document.querySelector(".oc-board[open]")) return;
    const [module,method]=modules[view];
    const box=document.createElement("dialog");
    box.className="oc-shell oc-board";
    box.setAttribute("aria-label",controls[view]);
    const topic=view==="settlement"?"accounts":view;
    box.innerHTML=`<header><div><small>${esc(site)}</small><h3>${esc(controls[view])}</h3></div>
        <input type="date" aria-label="业务日期" value="${esc(date)}">
        ${btn('data-close aria-label="关闭"',"×")}</header>
      <div class="oc-body"></div><footer class="oc-row">
        <span role="status"></span>${btn("data-reload","刷新")}
        ${topics?.[topic]?btn("data-assist","问园务助手","is-picked"):""}
        ${view==="readiness" && controls.issues?btn("data-issues","跟进异常","is-main"):""}</footer>`;
    const get=s=>box.querySelector(s);
    const body=get(".oc-body"), input=get("input"), message=get("[role=status]");
    const close=()=>box.close();
    const openAction=a=>{close();return act(a);};
    let version=0, options={};
    async function refresh(extra={}) {
      const request=++version;
      const live=()=>box.open && version===request;
      Object.assign(options,extra);
      const day=input.value;
      body.replaceChildren();
      if(!day) {message.textContent="请选择业务日期";return;}
      const call=async (key,args={})=>(await frappe.call({type:"POST",
        method:"tongjianyun.canteen_ops."+module+"."+key,args:{...args,canteen,date:day}})).message;
      body.innerHTML=empty("正在核对业务记录…");
      box.setAttribute("aria-busy","true");
      message.textContent="";
      try {
        const data=await call(method,options);
        if(!live()) return;
        const settings={body,data,canteen,call,refresh,act,esc,ask,close,openAction,askAI:t=>askAI(t,day)};
        if(view==="forecast") frappe.tjySupplyOutlook.render({...settings,tab});
        else if(view==="director") frappe.tjyDirectorBoard.render(settings);
        else if(view==="settlement") settlement(settings);
        else checkList({...settings,issues:view==="issues"});
        body.scrollTop=0;
      } catch (err) {
        if(!live()) return;
        if(err instanceof Error) console.error(err);
        body.innerHTML=empty("读取未完成，请核对日期、岗位权限或筛选条件后刷新。");
        options={};
      } finally {if(live()) box.removeAttribute("aria-busy");}
    }
    get("[data-close]").onclick=close;
    get("[data-reload]").onclick=()=>refresh();
    if(get("[data-assist]")) get("[data-assist]").onclick=()=>{close();askAI(topic,input.value);};
    if(get("[data-issues]")) get("[data-issues]").onclick=()=>openAction({kind:"control",view:"issues",date:input.value});
    input.onchange=()=>refresh();
    box.onclose=()=>{version++;box.remove();};
    document.body.append(box);
    box.showModal();
    await refresh();
  }
  frappe.tjyOperations={open};
})();
