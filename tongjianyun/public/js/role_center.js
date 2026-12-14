/* Mounted in the workbench drawer. The server returns identities only to User managers. */
frappe.tjyRoleCenter = async ({box, scope, refreshed}) => {
  const esc = value => frappe.utils.escape_html(String(value ?? ""));
  const body = box.querySelector(".mh-drawer-body");
  box.classList.add("mh-roles");
  let board, filter = "all", editing = -1, busy = false, changed = false;
  box.addEventListener("close", () => { if (changed) refreshed(); }, {once:true});
  const problem = row => row.issues.length || (row.required && row.ready === 0);
  const status = row => {
    if (row.portal) return row.role === "家长" ? `${row.ready} 位已关联` : `${row.ready}/${row.count} 家已关联`;
    if (!row.count) return row.required ? "待分配" : "可选岗位";
    return `${row.ready}/${row.count} 人通过`;
  };
  const btn = (key, value, label, style="") =>
    `<button type="button" class="mh-row-btn ${style}" data-rc="${key}" data-value="${esc(value)}">${esc(label)}</button>`;
  function entry(row, i) {
    const accounts = row.accounts.map(a=>btn("account",a.user,a.label)).join("");
    const options = board.candidates.filter(a=>!row.accounts.some(b=>a.user===b.user));
    const assign = board.manage && !row.portal && editing===i;
    return `<article class="rc-row">
      <div class="rc-title"><strong>${esc(row.title)}</strong>
        ${row.role!==row.title?`<small>${esc(row.role)}</small>`:""}
        <span class="${problem(row)?"rc-warn":""}">${esc(status(row))}</span>
      </div>
      <p>${esc(row.duty)}</p>
      ${row.issues.length?`<p class="rc-warn">${esc(row.issues.join(" · "))}</p>`:""}
      <div class="rc-actions">
        ${row.checks.length?`<details><summary>权限预览</summary>${row.checks.map(c=>`<div>${esc(c.label)} · ${esc(c.action)}</div>`).join("")}</details>`:""}
        ${accounts}
        ${board.manage && !row.portal ? btn("edit",i,assign?"收起":"分配岗位") : ""}
        ${row.portal && board.manage ? btn("link",row.role==="家长"?"Guardian":"Supplier","核对关联") : ""}
      </div>
      ${assign?`<div class="rc-editor"><label>为本园账号增加「${esc(row.title)}」</label>
        <select aria-label="选择本园账号" data-candidate><option value="">请选择账号</option>
        ${options.map(a=>`<option value="${esc(a.user)}">${esc(a.label)} · ${esc(a.user)}</option>`).join("")}</select>
        ${btn("assign",i,"确认分配","mh-primary")}
        <small>仅列出单独授权本园的在岗账号。跨园账号、班级授权及移除岗位请在用户管理中办理。</small></div>`:""}
    </article>`;
  }
  function render(){
    const {rows, workflow, conflicts, handovers, manage}=board;
    const tabs=[["all","全部岗位",rows.length],["gap","待核对",rows.filter(problem).length],
      ["risk","冲突与交接",conflicts.length+handovers.reduce((n,r)=>n+r.count,0)],
      ["flow","流程核对",workflow.length]];
    const alerts = conflicts.map(c=>`<article class="rc-row"><strong>${esc(c.name)}</strong><p class="rc-warn">${esc(c.issues.join("、"))}</p></article>`).join("")+
      handovers.map(t=>`<article class="rc-row"><strong>${esc(t.kind)} · ${t.count} 项待交接</strong>
        <p>原负责人已离职、停用或不再符合岗位要求。</p>${btn("term",t.project,"转交周任务")}</article>`).join("");
    const flow = workflow.map(line=>`<article class="rc-row rc-warn">${esc(line)}</article>`).join("");
    const content = filter==="flow" ? flow : filter==="risk" ? alerts : rows.map((r,i)=>filter==="gap"&&!problem(r)?"":entry(r,i)).join("");
    body.innerHTML=`<div class="rc-toolbar"><strong>${esc(scope.company)}</strong>${btn("reload","","重新检查")}</div>
      <div class="rc-tabs">${tabs.map(([key,label,n])=>btn("filter",key,label+" "+n,filter===key?"mh-primary":"")).join("")}</div>
      <p>按账号启用状态、园所范围与关键单据权限检查。办理时还会核对单据、班级与流程状态。</p>
      ${manage?`<div class="rc-actions">${btn("link","User","用户管理")}${btn("link","User Permission","园所与班级授权")}</div>`:""}
      ${content||'<div class="mh-empty">当前没有待核对的项目</div>'}`;
  }
  async function refresh(){
    busy=true;
    body.innerHTML='<p role="status">正在核对岗位与权限…</p>';
    try {
      const {message} = await frappe.call({method:"tongjianyun.role_center.overview",type:"GET",args:scope});
      board=message;
      if(box.open)render();
    } catch {
      body.innerHTML='<p role="alert">暂时无法读取岗位。请核对园所范围和访问权限。</p>'+btn("reload","","重试");
    } finally {busy=false;}
  }
  body.addEventListener("click",async e=>{
    const button=e.target.closest("[data-rc]");
    if(!button || busy)return;
    const {rc,value}=button.dataset;
    if(rc==="reload")return refresh();
    if(rc==="filter"){filter=value;editing=-1;render();return;}
    if(rc==="edit"){editing=editing===Number(value)?-1:Number(value);render();body.querySelector("[data-candidate]")?.focus();return;}
    if(rc==="account"||rc==="term"||rc==="link"){
      box.close();
      if(rc==="link")return frappe.set_route("List",value);
      return frappe.set_route("Form",rc==="account"?"User":"Tongjianyun Meal Term Project",value);
    }
    if(rc==="assign"){
      const user=body.querySelector("[data-candidate]").value;
      if(!user){body.querySelector("[data-candidate]").focus();return;}
      const role=board.rows[Number(value)].role;
      busy=true;
      button.disabled=true;
      try{
        await frappe.call({method:"tongjianyun.role_center.assign",type:"POST",args:{...scope,user,role}});
        changed=true;editing=-1;
        frappe.show_alert({message:"岗位已分配",indicator:"green"});
        if(box.open)await refresh();else refreshed();
      } catch {
        const editor=button.closest(".rc-editor");
        if(editor && !editor.querySelector('[role="alert"]'))editor.insertAdjacentHTML("beforeend",'<small class="rc-warn" role="alert">分配未完成。请检查账号权限、兼岗冲突或班级授权。</small>');
      } finally {busy=false;button.disabled=false;}
    }
  });
  await refresh();
};
