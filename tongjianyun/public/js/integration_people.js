(() => {
  "use strict";

  const states = {all:"全部人员", pending:"待开通", deferred:"待补档", review:"待核对", active:"已开通", skip:"无需账号"};
  const matching = {all:"全部人员", unbound:"待关联", review:"待核对", bound:"已关联"};
  const actions = {create:"开通账号", link:"关联账号", bind:"确认关联"};
  const limit = 50, size = 20;
  const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({
    "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;",
  })[c]);
  const names = (ids, labels) => (ids || []).map(id => labels?.[id] || id).join("、");
  const label = employee => [employee.name, employee.department, employee.id].filter(Boolean).join(" · ");
  const button = (op, text, key="", style="", disabled=false) =>
    `<button type="button" data-person="${op}" data-key="${esc(key)}" class="${style}" ${disabled?"disabled":""}>${esc(text)}</button>`;
  const option = (value, text, current) =>
    `<option value="${esc(value)}" ${value===current?"selected":""}>${esc(text)}</option>`;
  const badge = status => `<span class="ti-label ${["active","bound"].includes(status)?"ok":["review","deferred"].includes(status)?"warn":""}">${esc(states[status] || matching[status])}</span>`;
  const rowField = (name, value) => `<div><dt>${name}</dt><dd>${esc(value || "—")}</dd></div>`;
  const requests = new WeakMap();

  // Use the opaque snapshot key only. A name, username or employee number cannot join two snapshots.
  function roster(company, d, workspace) {
    if (!Array.isArray(d.people) || !Array.isArray(d.employees) || !Array.isArray(d.departments) ||
        (d.can_provision && !Array.isArray(workspace?.people))) return null;
    const users = new Map((workspace?.people || []).map(user => [user.key,user]));
    const employees = new Map(d.employees.map(e => [e.id,e]));
    const units = new Map(d.departments.map(u => [String(u.id),u]));
    const people = new Map(), counts = new Map();
    if (d.can_provision && (!workspace?.synced || workspace.company!==company ||
        !d.revision || workspace.revision!==d.revision || users.size!==d.people.length ||
        users.size!==workspace.people.length)) return null;
    for (const p of d.people) counts.set(p.name, (counts.get(p.name) || 0)+1);
    for (const p of d.people) {
      const u = d.can_provision ? users.get(p.key) : null;
      const emp = employees.get(p.bound || p.suggestion);
      if (!p.key || people.has(p.key) || (d.can_provision && (!u || !Object.hasOwn(states,u.state) || p.name!==u.name ||
          !!p.bound!==u.bound || (emp?.id || "")!==u.employee || (emp && emp.version!==u.version)))) return null;
      const duplicate = counts.get(p.name)>1 || !!u?.duplicate;
      const review = p.review || p.absent || (!p.bound && (duplicate ||
        !["已有钉钉 ID","手机号一致","未找到匹配"].includes(p.reason)));
      // Provisioning decides account status, including a deferred account or an intentional skip.
      const status = u?.state || (review ? "review" : p.bound ? "bound" : "unbound");
      const editable = !!u && Object.hasOwn(actions,u.action) && !p.absent && !p.review;
      const bulk = editable && !duplicate && status!=="review";
      const roleIds = u?.roles?.length ? u.roles : u?.role ? [u.role] : [];
      const roles = names(roleIds,workspace?.roles);
      const departments = p.departments.map(k => units.get(String(k))?.name).filter(Boolean).join("、");
      const classes = names(u?.assigned_classes, workspace?.classes);
      const hints = names(u?.class_hints, workspace?.classes);
      const search = [p.name,p.title,departments,emp?.name,emp?.id,emp?.department,u?.username,roles,classes,hints]
        .join(" ").toLowerCase();
      people.set(p.key, {p,u,emp,roles,roleIds,departments,classes,hints,status,search,duplicate,editable,bulk});
    }
    return {people,employees,units};
  }

  function matches(row, state, units) {
    if (!row.search.includes(state.query.trim().toLowerCase())) return false;
    if (state.role && !row.roleIds.includes(state.role)) return false;
    if (state.link==="bound" && !row.p.bound || state.link==="unbound" && row.p.bound) return false;
    if (!state.unit) return true;
    return row.p.departments.some(id => {
      const seen = new Set();
      let current = String(id);
      while (units.has(current) && !seen.has(current)) {
        if (current===state.unit) return true;
        seen.add(current);
        current = String(units.get(current).parent);
      }
      return false;
    });
  }

  function reset(state, filter, tabs) {
    Object.assign(state,{query:"",unit:"",role:"",link:"",page:1,top:0,left:0,
      status:Object.hasOwn(tabs,filter) ? filter : "all"});
    if (tabs===states && ["bound","unbound"].includes(filter)) state.link=filter;
    if (tabs===matching && filter==="pending") state.status="unbound";
  }

  function tableRow(row, accounts, busy, picked) {
    const {p,u,emp,status,duplicate,departments,classes,hints,roles,bulk} = row;
    const info = p.bound ? emp?.name || "原档案已失效" : p.suggestion ? "待确认" : "未关联";
    const note = duplicate && !p.bound ? "通讯录同名，须核对身份" : u?.reason || p.reason;
    const action = u?.deferred ? "补档" : actions[u?.action];
    return `<tr class="${picked?"tip-picked":""}">
      ${accounts?`<td class="tip-check">${bulk?`<input type="checkbox" aria-label="选择${esc(p.name)}" data-pick="${esc(p.key)}" ${picked?"checked":""} ${busy?"disabled":""}>`:""}</td>`:""}
      <td>${button("detail",p.name,p.key,"tip-link")}<small>${esc(p.title || "未填职务")}</small></td>
      <td>${esc(departments || "—")}</td>
      <td>${esc(info)}<small>${esc(p.bound ? emp?.department : p.reason)}</small></td>
      ${accounts?`<td>${esc(u.username || "—")}${u.action==="create" && u.username?"<small>建议用户名</small>":""}</td>
      <td>${esc(roles || "—")}${roles && !u.roles?.length?"<small>建议岗位</small>":""}
        <small>${esc(classes || (hints?"建议 · "+hints:""))}</small></td>`:""}
      <td>${badge(status)}<small>${esc(note)}</small></td>
      <td class="tip-action">${bulk ? button("open",action,p.key,"tip-link",busy) : ""}
        ${button("detail",status==="review"?"核对":!p.bound && !accounts?"关联档案":"详情",p.key,"tip-link")}</td>
    </tr>`;
  }

  function details(row, data, model, workspace, busy) {
    const {company,directory:d} = data;
    const {p,u,emp,roles,departments,hints,classes,duplicate,status,editable} = row;
    const choices = [...model.employees.values()].filter(e => !e.taken);
    const suggested = !duplicate && ["已有钉钉 ID","手机号一致"].includes(p.reason) ? p.suggestion : "";
    return `<div class="tip-panel">
      <div class="tip-title"><h3>人员详情</h3>${button("close","关闭")}</div>
      <div class="tip-content">
        <h3>${esc(p.name)} ${badge(status)}</h3><small>${esc(company)} · ${esc(u?.reason || p.reason)}</small>
        ${duplicate?`<p class="tip-warning">通讯录中有同名人员，请核对部门、职务与档案编号后单独办理。</p>`:""}
        <h4>钉钉资料</h4><dl>${rowField("来源",d.title)}${rowField("所属部门",departments)}
        ${rowField("职务",p.title)}${rowField("上次同步",d.synced_at)}</dl>
        <h4>本园员工档案</h4><dl>${rowField("关联情况",p.reason)}
          ${p.bound?rowField("员工",emp?label(emp):"原员工已不在本园在职名单"):""}</dl>
        ${p.bound ? button("unlink","解除档案关联",p.key,"",busy) :
          choices.length ? `<select name="tip-employee" aria-label="选择本园在职员工" ${busy?"disabled":""}>
            ${option("","请选择本园在职员工",suggested)}
            ${choices.map(e=>option(e.id,label(e),suggested)).join("")}</select>
            ${button("bind","确认关联档案",p.key,"",busy || !choices.some(e=>e.id===suggested))}` :
          "<p>暂无可关联的本园在职员工。</p>"}
        <small>关联和解除仅作用于集成中心，保留原有账号、权限与考勤资料。</small>
        ${u?`<h4>登录账号与岗位</h4><dl>
          ${rowField(u.action==="create"?"建议用户名":"用户名",u.username)}
          ${rowField(u.roles?.length?"当前岗位":"建议岗位",roles)}
          ${!u.roles?.length?rowField("建议依据",u.hint):""}
          ${rowField("任教班级",classes)}${hints?rowField("钉钉班级建议",hints):""}
          ${u.advisers?.length?rowField("班主任建议",names(u.advisers,workspace.classes)):""}
        </dl><small>岗位及任教建议不代表已授权，需核对后再办理。</small>`:""}
      </div>
      <div class="tip-foot">${button("history","查看同步日志")}
        ${editable?button("open",u.deferred?"补全档案":actions[u.action],p.key,"ti-main",busy):""}</div>
    </div>`;
  }

  function mount(host,data,model,workspace) {
    const {directory:d,filter,state={}} = data;
    const accounts=!!workspace, busy=d.busy || workspace?.busy;
    const tabs=accounts ? states : matching;
    if (filter || !Object.hasOwn(tabs,state.status)) reset(state,filter,tabs);
    if (!model.units.has(state.unit)) state.unit="";
    if (!accounts || !Object.hasOwn(workspace.roles,state.role)) state.role="";
    const rows=[...model.people.values()], chosen=new Set();
    const $=selector=>host.querySelector(selector);
    const menu=(name,title,options)=>`<select name="tip-${name}" aria-label="${title}">
      ${option("",title,state[name])}${options.map(([id,text])=>option(id,text,state[name])).join("")}</select>`;
    host.innerHTML=`<section class="tip-roster">
      <div class="tip-head"><b>${esc(d.title)}</b><small>${busy?"同步中 · ":""}上次同步　${esc(d.synced_at)}</small>
        ${button("sync","同步组织与人员","","",busy)}${accounts?button("quick","人员快速开通","","ti-main",busy):""}</div>
      <div class="tip-tabs" aria-label="按人员状态筛选"></div>
      <div class="tip-tools">
        <input type="search" name="tip-query" aria-label="搜索人员" placeholder="${accounts?"搜索姓名、用户名、部门或班级":"搜索姓名、职务或部门"}" value="${esc(state.query)}" autocomplete="off">
        ${menu("unit","全部钉钉部门",[...model.units].map(([id,u])=>[id,"　".repeat(Math.min(8,u.depth || 0))+u.name]))}
        ${accounts?menu("role","全部岗位",Object.entries(workspace.roles))+menu("link","档案关联状态",[["unbound","未关联"],["bound","已关联"]]):""}
        ${button("reset","重置","","tip-link")}
      </div>
      <div class="tip-selected" hidden></div>
      <div class="tip-list"></div>
      <div class="ti-pager"></div>
      <dialog class="tip-drawer" aria-label="人员详情"></dialog>
    </section>`;
    const list=$(".tip-list"), drawer=$("dialog"), selection=$(".tip-selected");
    let visible=[], detailKey="";
    function updateSelection() {
      if (!accounts) return;
      const all=$("[data-pick-all]"), keys=visible.filter(r=>r.bulk).map(r=>r.p.key);
      all.checked=!!keys.length && keys.every(key=>chosen.has(key));
      all.indeterminate=!all.checked && keys.some(key=>chosen.has(key));
      all.disabled=busy || !keys.length;
      for (const tick of list.querySelectorAll("[data-pick]")) {
        tick.checked=chosen.has(tick.dataset.pick);
        tick.closest("tr").classList.toggle("tip-picked",tick.checked);
      }
      selection.hidden=!chosen.size;
      selection.innerHTML=`已选 ${chosen.size} 人　${button("clear","取消选择","","tip-link")}
        ${button("batch","批量核对与开通","","",busy)}<small>每批最多 50 人，待核对人员请单独办理。</small>`;
    }
    function render() {
      const scope=rows.filter(r=>matches(r,state,model.units));
      const selected=scope.filter(r=>state.status==="all" || state.status===r.status);
      const pages=Math.max(1,Math.ceil(selected.length/size));
      state.page=Math.max(1,Math.min(pages,state.page));
      visible=selected.slice((state.page-1)*size,state.page*size);
      $(".tip-tabs").innerHTML=Object.entries(tabs).map(([id,text])=>
        `<button type="button" data-person="tab" data-key="${id}" aria-pressed="${id===state.status}">${text}
          <span>${id==="all"?scope.length:scope.filter(r=>r.status===id).length}</span></button>`).join("");
      list.innerHTML=`<table><thead><tr>${accounts?'<th class="tip-check"><input type="checkbox" data-pick-all aria-label="选择本页可批量办理的人员"></th>':""}
        <th>姓名 / 职务</th><th>钉钉部门</th><th>本园档案</th>${accounts?"<th>登录账号</th><th>岗位 / 班级</th>":""}<th>状态与提示</th><th>操作</th>
        </tr></thead><tbody>${visible.map(r=>tableRow(r,accounts,busy,chosen.has(r.p.key))).join("")}</tbody></table>
        ${visible.length?"":'<div class="ti-empty">没有符合条件的人员</div>'}`;
      $(".ti-pager").innerHTML=`<span>共 ${selected.length} 人</span>${button("prev","上一页","","",state.page<=1)}
          ${state.page} / ${pages}${button("next","下一页","","",state.page>=pages)}`;
      updateSelection();
      list.scrollTop=state.top;
      list.scrollLeft=state.left;
    }
    function applyFilters() {
      state.page=1;
      state.left=state.top=0;
      chosen.clear();
      render();
    }
    list.onscroll=()=>{state.top=list.scrollTop;state.left=list.scrollLeft;};
    $('[name="tip-query"]').oninput=e=>{state.query=e.target.value;applyFilters();};
    for (const key of ["unit","role","link"]) {
      const control=$(`[name="tip-${key}"]`);
      if (control) control.onchange=()=>{state[key]=control.value;applyFilters();};
    }
    list.onchange=event=>{
      const tick=event.target;
      if (!accounts || busy || !tick.matches("[data-pick],[data-pick-all]")) return;
      const keys=visible.filter(r=>r.bulk && (!tick.dataset.pick || tick.dataset.pick===r.p.key)).map(r=>r.p.key);
      if (tick.checked && new Set([...chosen,...keys]).size>limit) {
        frappe.show_alert({message:"一次最多选择 50 人，请分批办理。",indicator:"orange"});
      } else {
        for (const key of keys) tick.checked?chosen.add(key):chosen.delete(key);
      }
      updateSelection();
    };
    drawer.onchange=e=>{
      if (e.target.name==="tip-employee") $('[data-person="bind"]').disabled=busy || !e.target.value;
    };
    drawer.onclose=()=>{if (!drawer.open) {detailKey="";drawer.innerHTML="";}};
    host.onclick=event=>{
      if (event.target===drawer) return drawer.close();
      const btn=event.target.closest("[data-person]");
      if (!btn || btn.disabled || !host.isConnected) return;
      const {person:op,key}=btn.dataset, row=model.people.get(key);
      if (op==="tab") {state.status=key;return applyFilters();}
      if (op==="reset") {
        reset(state,"all",tabs);
        for (const control of host.querySelectorAll(".tip-tools input,.tip-tools select")) control.value="";
        return applyFilters();
      }
      if (op==="prev" || op==="next") {
        state.page+=op==="prev"?-1:1;state.top=0;return render();
      }
      if (op==="clear") {chosen.clear();return updateSelection();}
      if (op==="detail" && row) {
        detailKey=key;drawer.innerHTML=details(row,data,model,workspace,busy);
        drawer.showModal();return;
      }
      if (op==="close") return drawer.close();
      if (op==="history") {drawer.close();return data.go("history");}
      if (busy) return;
      if (op==="sync") return data.sync();
      if (op==="quick" && accounts) return data.open([]);
      if (op==="batch" && accounts && chosen.size && chosen.size<=limit) return data.open([...chosen]);
      if (op==="open" && row?.editable && (row.bulk || (drawer.open && detailKey===key))) {
        if (drawer.open) drawer.close();
        return data.open([key]);
      }
      if (!drawer.open || key!==detailKey || !row) return;
      if (op==="unlink" && row.p.bound) {drawer.close();return data.bind(key,"","");}
      if (op==="bind" && !row.p.bound && !row.p.absent) {
        const employee=model.employees.get($('[name="tip-employee"]').value);
        if (!employee?.version || employee.taken) return;
        drawer.close();
        return data.bind(key,employee.id,employee.version);
      }
    };
    render();
  }

  frappe.tjyIntegrationPeople=async (host,data)=>{
    const {company,directory:d}=data;
    const token={};
    requests.set(host,token);
    host.onclick=null;
    const current=()=>host.isConnected && requests.get(host)===token;
    const empty=(text,caption,handler)=>{
      host.innerHTML=`<section class="ti-empty">${text}${caption?button("retry",caption):""}</section>`;
      if (caption) host.querySelector("button").onclick=handler;
    };
    if (!company || !d?.manager) return empty("当前账号无本园通讯录管理权限。");
    if (!d.configured) return empty("本园尚未接入钉钉。","配置钉钉",()=>data.go("dingtalk"));
    if (!d.synced_at) return d.busy ? empty("正在同步组织与人员…") :
      empty("尚未获取本园通讯录。","同步组织与人员",data.sync);
    let workspace=null;
    if (d.can_provision) {
      host.innerHTML='<div class="ti-empty" role="status">正在核对本园人员与账号…</div>';
      try {
        workspace=(await frappe.call({method:"tongjianyun.tongjianyun_integrations.provisioning.workspace",
          type:"POST",silent:true,args:{company}})).message;
      } catch {
        if (current()) empty("账号资料读取失败，请检查权限或重试。","重新读取",()=>data.refresh());
        return;
      }
    }
    if (!current()) return;
    const model=roster(company,d,workspace);
    if (!model) return empty("人员或档案已更新，请刷新后继续。","刷新资料",()=>data.refresh());
    mount(host,data,model,workspace);
  };
  if (typeof module!=="undefined" && module.exports) module.exports={roster,matches,reset,states,matching,tableRow,details};
})();
