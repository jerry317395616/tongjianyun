(() => {
  "use strict";
  const PAGE = "integration-center";
  const esc = value => String(value ?? "").replace(/[&<>"']/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
  const glyphs = {
    link: "M9 15l6-6M10 6l2-2a5.66 5.66 0 0 1 8 8l-3 3M14 18l-2 2a5.66 5.66 0 0 1-8-8l3-3",
    branch: "M9 3h6v5H9zM3 16h6v5H3zM15 16h6v5h-6zM12 8v4M6 16v-4h12v4",
    people: "M15 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M12.5 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M16 4a4 4 0 0 1 0 7.5M18 15a4 4 0 0 1 4 4v2",
    check: "M22 11v1a10 10 0 1 1-6-9M8 11l4 4L22 4",
    refresh: "M20 4v5h-5M4 20v-5h5M20 9a8.5 8.5 0 0 0-16-1M4 15a8.5 8.5 0 0 0 16 1",
    arrow: "M4 12h16M14 6l6 6-6 6",
    shield: "M12 2l8 3v6c0 5-4 9-8 11-4-2-8-6-8-11V5zM8.5 11.5l2.5 2.5 5-5",
  };
  const icon = key => `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${glyphs[key]}"/></svg>`;
  const tag = (label, tone = "") => `<span class="ti-label ${tone}">${esc(label)}</span>`;
  const retry = `<button type="button" data-do="refresh">${icon("refresh")}重新检查</button>`;
  const count = n => n == null ? "—" : Number(n).toLocaleString("zh-CN");
  const stat = (label, n, unit, symbol) => `<article><span class="ti-icon">${icon(symbol)}</span>
    <div><small>${label}</small><strong>${count(n)}</strong>${n == null ? "" : unit}</div></article>`;
  const line = (label, text, status, tone) => `<li><div><b>${label}</b><small>${esc(text)}</small></div>${tag(status, tone)}</li>`;

  function mappingPanel(employees) {
    const map = employees?.mapping;
    if (!map || !employees.active) {
      const reason = employees?.notice || (employees ? "暂无在职员工，请先完善本园员工档案。" : "当前学校无法读取员工统计。");
      return `<div class="ti-empty">${icon("people")}${esc(reason)}</div>`;
    }
    const percent = Math.round(map.mapped / employees.active * 1000) / 10;
    return `<div class="ti-coverage"><div class="ti-ring" style="--done:${percent}%">
      <div><strong>${percent}%</strong><small>映射完整率</small></div></div>
      <dl>${[["唯一 ID", map.mapped], ["未填写", map.missing], ["ID 重复", map.conflicts]].map(
        ([label, n]) => `<div><dt>${label}</dt><dd>${count(n)} 人</dd></div>`).join("")}</dl></div>`;
  }

  function summary(data) {
    const staff = data.employees, mapping = staff?.mapping;
    return `${banner(data.directory || {})}
      <div class="ti-stats">${stat("启用部门", data.departments, "个", "branch")}
        ${stat("在职员工", staff?.active, "人", "people")}
        ${stat("已填唯一考勤 ID", mapping?.mapped, "人", "check")}</div>
      <div class="ti-columns">
        <section><h3>原有考勤 ID</h3>${mappingPanel(staff)}
          <p>仅统计本园在职员工档案。集成中心的人员关联独立保存，详见人员与账号。</p></section>
        <section><h3>接入范围</h3><ul>
          ${line("组织与人员", "同步到集成中心，关联员工需管理员确认。", "单向读取", "ok")}
          ${line("账号与权限", "保留现有登录方式、角色和审批权限。", "保持不变")}
          ${line("考勤与打卡", "现有考勤配置及任务继续由原功能管理。", "保持不变")}
        </ul></section>
      </div>`;
  }

  function checks(data) {
    const staff = data.employees, map = staff?.mapping;
    const hasStaff = staff?.active > 0;
    const check = (label, n, unit, empty) => n == null
      ? line(label, "无可见统计，请核对菜单权限和模块安装情况。", "未核对")
      : n ? line(label, `本园共 ${n} ${unit}。`, "已有档案", "ok") : line(label, empty, "待准备", "warn");
    return `<section class="ti-checks"><div class="ti-heading">
      <h3>本园资料检查 ${tag("只读", "ok")}</h3><button type="button" data-do="home">返回工作台</button></div>
      <ul>
        ${check("组织架构", data.departments, "个启用部门", "请先在部门档案中维护本园组织架构。")}
        ${check("人员档案", staff?.active, "名在职员工", "请核对员工所属园所和在职状态。")}
        ${!map || !hasStaff ? line("钉钉 ID", staff?.notice || "暂无可核对的员工资料。", "未核对") :
          line("ID 完整性", map.missing ? `有 ${map.missing} 人未填写。授权前请勿用手机号或姓名代填。` : "均已填写。", map.missing ? "待补充" : "通过", map.missing ? "warn" : "ok") +
          line("ID 唯一性", map.conflicts ? `有 ${map.conflicts} 人共用了 ID，请核对档案归属。` : "已填写的 ID 在本园内没有重复。", map.conflicts ? "需核对" : map.mapped ? "通过" : "暂无 ID", map.conflicts ? "warn" : map.mapped ? "ok" : "")}
      </ul><div class="ti-note">${icon("shield")}<span>仅检查本地资料，不验证企业授权或在线连接。检查结果不会触发账号创建、授权或同步。</span></div>
    </section>`;
  }


  const familyPanels = ["classes","students","families"];
  const panels = {home:"集成工作台", organization:"组织与部门", people:"人员与账号", classes:"班级与教师",
    students:"学生名册", families:"家长关联", tasks:"同步任务", issues:"异常处理", history:"同步日志",
    dingtalk:"应用接入", policy:"同步策略"};
  const stages = {classes:"班级与教师",teachers:"任教关系",students:"学生名册",families:"家长关联"};
  const tone = status => status==="成功"?"ok":["失败","部分完成","已取消","跳过"].includes(status)?"warn":"";
  const schoolSync = d => action("workflow",d.busy?"同步中…":"一键同步",true,d.busy);
  const connectButton = d => d.configured ? schoolSync(d) : go("dingtalk","配置钉钉",true);

  function banner(d,flow) {
    const label=d.stale?"任务超时":d.busy?"同步中":d.configured?"已接入":"未接入";
    const detail=d.configured ? `上次通讯录同步　${d.synced_at?time(d.synced_at):"尚未同步"}` :
      "先验证本校钉钉应用，再同步组织与人员。";
    return `<section class="ti-banner"><span class="ti-icon">${icon("link")}</span>
      <div><h3>钉钉通讯录 ${tag(label,d.stale?"warn":d.configured?"ok":"")}${d.title?`<small>${esc(d.title)}</small>`:""}</h3>
        <p>${detail}${flow?.checked?"　·　家校核对 "+time(flow.checked)+(flow.stale?"（待更新）":""):""}</p></div>
      ${d.manager?connectButton(d):go("dingtalk","查看本园检查",true)}</section>`;
  }

  function todos(board,issues=false) {
    const rows=(board.todos||[]).map((t,index)=>({...t,index})).filter(t=>!issues||t.exception);
    return `<section class="ti-list">
      <div class="ti-heading"><h3>${issues?"需核对的异常":"待我处理"}${tag(rows.length+" 类",rows.some(t=>t.exception)?"warn":"ok")}</h3>
        ${issues?go("history","查看同步日志"):go("issues","异常处理")}</div>
      <div class="ti-items">${rows.length?rows.map(t=>`<div class="ti-todo">
        <div><b>${esc(t.title)}</b>${t.count!=null?tag(count(t.count)+" "+t.unit,t.exception?"warn":""):""}
        <small>${esc(t.detail)}</small></div>${action("todo-"+t.index,esc(t.action))}</div>`).join(""):
        `<div class="ti-empty">${icon("check")}${issues?"当前没有待处理异常":"当前没有待处理事项"}</div>`}</div></section>`;
  }

  function recent(tasks=[]) {
    return `<section class="ti-list"><div class="ti-heading"><h3>最近同步</h3>${go("history","全部日志")}</div>
      <div class="ti-items">${tasks.length?tasks.slice(0,5).map(t=>`<div class="ti-todo">
        <div><b>${esc(t.action)}</b><small>${time(t.creation)}</small></div>${tag(t.state,tone(t.state))}</div>`).join(""):
        '<div class="ti-empty">暂无同步任务</div>'}</div></section>`;
  }

  function dashboard(data,d,board) {
    const c=board.counts||{}, flow=board.workflow||{};
    const hint=(value,label)=>value==null?"":count(value)+" "+label;
    const pending=stage=>!flow.stale?hint(flow[stage]?.pending,"项待核对"):"上次核对已过期";
    const steps=[
      ["organization","组织与部门",data.departments,"个",hint(c.departments_pending,"个待关联")||"启用部门"],
      ["people","人员与账号",c.people??data.employees?.active,"人",c.people==null?"本校在职员工":
        `本校在职 ${count(data.employees?.active)} · 已开通 ${count(c.active)}`],
      ["classes","班级与教师",c.classes,"班",hint(c.linked,"班已关联")||"有效班级"],
      ["students","学生名册",c.students,"人",pending("students")||"在班学生"],
      ["families","家长关联",c.families,"人",pending("families")||"已关联家长"],
    ];
    return `${banner(d,flow)}
      <section class="ti-track"><div class="ti-heading"><h3>本校数据</h3><small>${c.people==null?"按本校有效档案统计":"待开通和待核对按钉钉名单统计"}</small>${go("tasks","同步任务")}</div>
        <div class="ti-stages">${steps.map(([panel,label,n,unit,detail],i)=>`<button type="button" data-do="go-${panel}">
          <span><i>${i+1}</i>${label}</span><span>${panel==="people"&&c.people!=null?"钉钉 ":""}<strong>${count(n)}</strong>${n==null?"":unit}</span><small>${detail}</small></button>`).join("")}</div>
      </section>
      <div class="ti-columns ti-board">${todos(board)}${recent(board.tasks)}</div>`;
  }

  function taskPanel(d,board) {
    const flow=board.workflow||{};
    const details=Object.entries(stages).filter(([key])=>flow[key]).map(([key,title])=>{
      const item=flow[key];
      return [title,tag(item.state,tone(item.state)),count(item.total),count(item.pending),esc(item.note),
        go(key==="teachers"?"classes":key,"查看")];
    });
    return `${banner(d,flow)}
      <section><div class="ti-heading"><h3>最近一次家校核对 ${flow.state?tag(flow.stale?"结果已过期":flow.state,flow.stale?"warn":tone(flow.state)):""}</h3>
        ${d.configured?go("policy","同步策略"):""}${go("issues","异常处理")}</div>
        ${details.length?grid(["范围","状态","已核对","待处理","说明","操作"],details):'<p>暂无核对结果</p>'}
        ${note("一键同步会更新集成中心通讯录，并核对授权范围内的班级、教师、学生与家长。建档、关联和开通账号都需要另行确认。定时任务只同步组织与人员。")}</section>
      <section><div class="ti-heading"><h3>最近 20 次任务</h3>${go("history","完整操作日志")}</div>
        ${board.tasks?.length?grid(["任务","状态","发起时间","结束时间"],board.tasks.map(t=>[
          esc(t.action),tag(t.state,tone(t.state)),time(t.creation),time(t.finished_at)
        ])):'<div class="ti-empty">尚未发起同步</div>'}</section>`;
  }

  function organizationPanel(d) {
    return `<section><div class="ti-heading"><h3>${esc(d.title)} ${tag((d.departments?.length||0)+" 个部门","ok")}</h3>
      <small>上次成功　${time(d.synced_at)}</small>${sync(d)}</div>
      ${d.synced_at ? `<div class="ti-actions"><input name="search" type="search" placeholder="搜索钉钉或本校部门" aria-label="搜索部门">
        ${d.organization?'<select name="orgFilter" aria-label="关联状态"><option value="">全部状态</option><option value="pending">待关联</option><option value="review">需核对</option><option value="linked">已关联</option></select>':""}
        ${go("people","人员与账号")}${go("history","同步日志")}</div><div class="ti-results"></div>` :
        '<div class="ti-empty">暂无通讯录，请先同步组织与人员。</div>'}
      ${note("仅列出内部部门，人数按直属人员统计。根部门代表本校，子部门由管理员确认关联，已有部门及员工档案不会自动调整。")}</section>`;
  }

  function departmentRows(d) {
    const remote=new Map((d.departments||[]).map(r=>[String(r.id),r]));
    const diffs=new Map((d.organization?.rows||[]).map(r=>[r.id,r]));
    const local=new Map((d.organization?.local||[]).map(r=>[r.key,r.label]));
    const ids=new Set([...remote.keys(),...diffs.keys()]);
    return [...ids].map(id=>{
      const unit=remote.get(id), diff=diffs.get(id);
      const status=!diff?"":diff.state==="已关联"?"linked":diff.local?"review":"pending";
      return {id,unit,diff,status,name:unit?.name||diff.title,
        parent:remote.get(String(unit?.parent))?.name||diff?.parentTitle||"—",
        local:local.get(diff?.local)||diff?.local||""};
    });
  }

  function departmentCells(row,index,d) {
    const {unit,diff,status}=row;
    const depth=Number(unit?.depth||0);
    const cells=[`<b>${esc(row.name)}</b><small>${unit?"第 "+(depth+1)+" 级":"本次未返回"}</small>`,
      esc(row.parent),unit?count(unit.count)+" 人":"—"];
    if(!d.organization)return cells;
    if(!diff)return [...cells,"本校",tag("授权根部门"),"—"];
    if(diff.local)return [...cells,esc(row.local),tag(diff.state,status==="review"?"warn":"ok"),
      action("unlink-"+index,"解除关联",false,d.busy)];
    const used=new Set(d.organization.rows.map(r=>r.local));
    const options=d.organization.local.filter(r=>!used.has(r.key));
    return [...cells,`<select aria-label="选择本校部门" name="department-${index}"><option value="">请选择本校部门</option>
      ${options.map(r=>`<option value="${esc(r.key)}" ${diff.suggestion===r.key?"selected":""}>${esc(r.label)}</option>`).join("")}</select>`,
      tag(diff.state),`<div class="ti-inline">${action("link-"+index,"关联",false,d.busy||!options.length)}
      ${d.organization.create&&!diff.suggestion?(diff.parent==null?"请先关联上级":action("create-"+index,"新建并关联",false,d.busy)):""}</div>`];
  }

  const modes = {manual:"仅手动同步", hourly:"每小时同步", daily:"每日同步"};
  const action = (name, text, primary=false, disabled=false) =>
    `<button type="button" data-do="${name}" class="${primary ? "ti-main" : ""}" ${disabled ? "disabled" : ""}>${text}</button>`;
  const note = text => `<div class="ti-note">${icon("shield")}<span>${esc(text)}</span></div>`;
  const go = (dest,text,primary=false) => action("go-"+dest,text,primary);
  const grid = (labels, rows) => `<div class="ti-scroll"><table><thead><tr>${labels.map(l=>`<th>${l}</th>`).join("")}</tr></thead>
    <tbody>${rows.map(row=>`<tr>${row.map(cell=>`<td>${cell}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  const time = value => esc(String(value || "—").slice(0,19));
  const state = d => d.busy ? "同步中" : d.stale ? "任务超时" : d.configured ? "已配置" : "未接入";
  const sync = d => action("sync",d.busy ? "正在同步…" : "同步组织与人员",true,d.busy);
  const last = d => {
    const log = d.logs?.[0];
    return log ? `<div class="ti-latest">${tag(log.action+" · "+log.state, log.state==="失败" ? "warn" : "")}
      <span>${esc(log.note)}</span><small>${time(log.creation)}</small></div>` : "";
  };

  function connection(data,d) {
    if (!d.manager) return checks(data);
    const saved = d.configured;
    return `<section class="ti-settings">
      <div class="ti-heading"><h3>钉钉企业内部应用 ${tag(state(d),saved?"ok":"")}</h3>${go("home","返回工作台")}</div>
      <p>请为 ${esc(data.company)} 使用独立的钉钉应用，开放所需部门及成员的读取权限。可见范围只选本园。</p>
      <div class="ti-fields">
        <label>AppKey<input type="text" name="app_key" maxlength="140" autocomplete="off" ${saved ? "disabled" : ""} placeholder="${saved ? esc(d.key_hint) : "应用标识"}"></label>
        <label>AppSecret<input type="password" name="app_secret" maxlength="256" autocomplete="new-password" placeholder="${saved ? "已加密保存，留空沿用" : "仅在本页输入应用密钥"}"></label>
        <label>根部门 ID<input type="text" name="root" inputmode="numeric" maxlength="19" value="${esc(d.root || "1")}" ${saved ? "disabled" : ""}></label>
      </div>
      <p>根部门默认为 1，组织同步只读取内部通讯录，家校通讯录请在「班级与教师」单独预览。只同步指定园区时请填写该部门编号。更换应用或根部门前需解除原连接。</p>
      ${saved ? `<div class="ti-latest">已验证部门　<b>${esc(d.title)}</b><small>${time(d.checked)}</small></div>` : ""}
      ${last(d)}
      <div class="ti-actions">${action("connect",saved ? "重新验证并保存" : "验证并保存", !saved, d.busy)}
        ${saved ? sync(d) + go("people","人员与账号") + go("classes","班级与教师") + go("policy","同步策略") : ""}${go("history","同步日志")}</div>
      ${saved ? `<details><summary>解除本园连接</summary><p>将停止同步，清除本园应用凭据、通讯录及关联，保留操作日志和全部原有业务档案。</p>
        <div class="ti-actions"><input name="confirm" autocomplete="off" aria-label="园所全称" placeholder="输入园所全称确认">${action("disconnect","解除连接")}</div></details>` : ""}
      ${note("验证时只检查读取权限。首次同步需手动发起，不会开通钉钉登录、创建账号或修改考勤。")}</section>
      <details class="ti-fold"><summary>检查本园部门与原有考勤 ID</summary>${checks(data)}</details>`;
  }

  function policyPanel(d) {
    return `<section class="ti-settings"><h3>同步频率 ${tag(d.scheduler ? "站点调度已开启" : "站点调度已关闭",d.scheduler?"ok":"warn")}</h3>
      <p>手动同步随时可用。定时任务按站点时区运行，约每 10 分钟检查一次。</p>
      ${!d.scheduler ? note("定时策略可保存，站点调度开启后才会执行。当前请使用手动同步。") : ""}
      <div class="ti-fields"><label>同步方式<select name="schedule">${Object.entries(modes).map(([value,label])=>`<option value="${value}" ${value===d.schedule ? "selected":""}>${label}</option>`).join("")}</select></label>
      <label>每天执行时间<select name="hour" ${d.schedule!=="daily"?"disabled":""}>${Array.from({length:24},(_,i)=>`<option value="${i}" ${i===Number(d.hour)?"selected":""}>${String(i).padStart(2,"0")}:00</option>`).join("")}</select></label></div>
      <div class="ti-actions">${action("policy","保存策略",true,d.busy)}${go("history","查看日志")}</div>
      ${note("每次同时拉取部门和人员。人员关联仍由管理员确认，不会根据钉钉离职状态停用童健云账号。")}</section>`;
  }

  function historyPanel(d) {
    return `<section><div class="ti-heading"><h3>最近 100 次操作</h3>${go("home","返回工作台")}</div>
      ${d.logs?.length ? grid(["发起时间","操作","状态","摘要","操作人","结束时间"], d.logs.map(row=>[
        time(row.creation),esc(row.action),tag(row.state,row.state==="成功"?"ok":row.state==="失败"?"warn":""),esc(row.note),
        row.action==="定时同步"?"系统":esc(row.owner),time(row.finished_at),
      ])) : '<div class="ti-empty">暂无操作记录</div>'}</section>`;
  }

  function panelContent(data,panel) {
    const d=data.directory||{}, board=data.workbench||{};
    if(panel==="home")return d.manager?dashboard(data,d,board):summary(data);
    if(panel==="dingtalk")return connection(data,d);
    if(!d.manager)return checks(data);
    if(panel==="history")return historyPanel(d);
    if(panel==="issues")return todos(board,true);
    if(panel==="tasks")return taskPanel(d,board);
    if(!d.configured)return `<section class="ti-empty">本校尚未接入钉钉
      ${go("dingtalk","配置钉钉",true)}
      ${panel==="people"&&d.can_provision?action("provision","手动添加或导入教师"):""}</section>`;
    if(familyPanels.includes(panel))return '<div class="ti-classes" aria-live="polite">正在读取班级设置…</div>';
    if(panel==="policy")return policyPanel(d);
    if(panel==="people")return '<div class="ti-people" aria-live="polite">正在读取本园人员…</div>';
    return organizationPanel(d);
  }

  function render(data,panel) {
    if(!data.company)return `<section class="ti-empty">尚无可用园所，请先在学校管理中关联业务公司。${retry}</section>`;
    const options=data.schools.map(co=>`<option ${co===data.company?"selected":""} value="${esc(co)}">${esc(co)}</option>`).join("");
    const title=panel==="dingtalk"&&!data.directory?.manager?"本园资料检查":panels[panel];
    return `<header><h2>${title}</h2>
      ${data.schools.length>1?`<select name="company" aria-label="选择园所">${options}</select>`:`<span class="ti-school">${esc(data.company)}</span>`}
      ${familyPanels.includes(panel)&&data.directory?.configured?"":`<small>检查时间　${time(data.checked_at)}</small>
      <button type="button" data-do="refresh">${icon("refresh")}刷新</button>`}</header>
      <div class="ti-feedback" role="status" hidden></div>${panelContent(data,panel)}`;
  }

  function setup(wrapper) {
    const page=frappe.ui.make_app_page({parent:wrapper,title:"第三方集成中心",single_column:true});
    const guide = frappe.tjySuite?.setupGuide?.(page, PAGE);
    if (guide) {
      wrapper.integrationShow = guide;
      return;
    }
    const root=document.createElement("main");
    root.className="tjy-integrations";
    page.main.empty().append(root);
    let serial=0, company="", panel="home", data, timer, writing=false, pageNo=1, orgRows=[];
    let intent, classView, peopleState={}, year="";
    const el=name=>root.querySelector(`[name="${name}"]`);
    const feedback=text=>{
      const output=root.querySelector(".ti-feedback");
      if(output){output.textContent=text;output.hidden=false;}
    };
    function switchSchool(next) {
      company=next;
      peopleState={};intent=null;year="";
    }
    function navigate(dest,options={}) {
      if(dest==="matching"||dest==="provision")dest="people";
      if(!Object.hasOwn(panels,dest))return;
      intent={...options,panel:dest,company};
      if(panel===dest)return refresh();
      return dest==="home"?frappe.set_route(PAGE):frappe.set_route(PAGE,dest);
    }
    function drawRows() {
      if(panel!=="organization"||!data?.directory?.synced_at)return;
      const target=root.querySelector(".ti-results");
      if(!target)return;
      const d=data.directory, query=el("search").value.trim().toLowerCase(), filter=el("orgFilter")?.value;
      const rows=orgRows.map((row,index)=>({row,index})).filter(({row})=>
        (!filter||row.status===filter)&&[row.name,row.parent,row.local].join(" ").toLowerCase().includes(query));
      const pages=Math.max(1,Math.ceil(rows.length/15));
      pageNo=Math.max(1,Math.min(pageNo,pages));
      const heads=["钉钉部门","上级部门","直属人数",...(d.organization?["本校部门","关联状态","操作"]:[])];
      const body=rows.slice((pageNo-1)*15,pageNo*15).map(({row,index})=>departmentCells(row,index,d));
      target.innerHTML=(rows.length?grid(heads,body):'<div class="ti-empty">没有符合条件的记录</div>')+
        `<div class="ti-pager">共 ${rows.length} 条　${pageNo} / ${pages} ${action("prev","上一页",false,pageNo<=1)} ${action("next","下一页",false,pageNo>=pages)}</div>`;
    }
    async function openPeople(keys=[]) {
      if(!data?.directory?.can_provision||data.directory.busy)return;
      const id=serial;
      const after=()=>id===serial&&refresh(true);
      if(!data.directory.configured){
        await frappe.require("/assets/tongjianyun/js/regional_accounts.js?v=20261226.teachers.js");
        if(id===serial)return frappe.tjySchoolAccounts(company,"teachers",after);
        return;
      }
      return frappe.tjyOpenProvisioning(company,{keys,revision:data.directory.revision,refresh:after});
    }
    async function refresh(keep=false) {
      if(timer)clearTimeout(timer);
      const id=++serial, part=frappe.get_route()[1];
      panel=part==="matching"?"people":Object.hasOwn(panels,part)?part:"home";
      const options=intent?.panel===panel&&intent.company===company?intent:{};
      intent=null;
      const search=keep?el("search")?.value:"";
      const filter=keep?el("orgFilter")?.value:options.filter;
      if(!keep)pageNo=1;
      writing=false;root.inert=false;
      data=null;classView=null;orgRows=[];
      root.innerHTML='<div class="ti-empty" role="status">正在读取园所资料…</div>';
      try {
        const {message}=await frappe.call({
          method:"tongjianyun.tongjianyun_integrations.api.overview",type:"GET",args:{company,panel},
        });
        if(id!==serial)return;
        data=message;
        if(company!==data.company)switchSchool(data.company);
        root.innerHTML=render(data,panel);
        const d=data.directory;
        if(!company||!d?.manager)return;
        if(panel==="organization"&&d.synced_at){
          orgRows=departmentRows(d);
          if(search&&el("search"))el("search").value=search;
          if(filter&&el("orgFilter"))el("orgFilter").value=filter;
          drawRows();
        }
        if(panel==="people"&&d.configured){
          await frappe.require(["/assets/tongjianyun/css/integration_people.css?v=20261227.css",
                                "/assets/tongjianyun/js/integration_people.js?v=20261227.js"]);
          if(id!==serial)return;
          await frappe.tjyIntegrationPeople(root.querySelector(".ti-people"),{
            company,directory:d,state:peopleState,filter:options.filter||(!keep&&part==="matching"?"unbound":""),
            refresh:()=>id===serial&&refresh(true),sync:()=>id===serial&&confirmSync(false),
            bind:(...args)=>id===serial&&bind(...args),open:keys=>id===serial&&openPeople(keys),
            go:dest=>id===serial&&navigate(dest),
          });
        }
        if(familyPanels.includes(panel)&&d.configured){
          await frappe.require(["/assets/tongjianyun/css/school_sync.css?v=3.css",
                                "/assets/tongjianyun/js/school_sync.js?v=20261227.js"]);
          if(id!==serial)return;
          classView=frappe.tjySchoolSync(root.querySelector(".ti-classes"),company,d,()=>id===serial&&refresh(true),{
            mode:panel,year,keys:options.keys||[],onYear:value=>{if(id===serial)year=value;},
            navigate:(dest,keys)=>id===serial&&navigate(dest,{keys}),
          });
        }
        if(id===serial&&!familyPanels.includes(panel)&&d.busy)timer=setTimeout(()=>refresh(true),5000);
      }catch{
        if(id!==serial)return;
        root.innerHTML=`<section class="ti-empty" role="alert">无法加载资料，请核对园所权限或重试。${retry}${go("home","返回工作台")}</section>`;
      }
    }
    async function write(method,args) {
      if(writing||!data?.directory?.manager)return;
      writing=true;
      const id=serial;
      if(timer)clearTimeout(timer);
      root.inert=true;
      feedback(method==="connect"?"正在验证本园钉钉应用…":"正在处理…");
      try {
        const api="tongjianyun.tongjianyun_integrations.";
        const params={company,revision:data.directory.revision,...args};
        const org=method==="associate";
        const {message}=await frappe.call({
          method:org?"tongjianyun.tongjianyun_school.organization.associate":
            api+(method==="workflow"?"sync_workflow.start":"directory."+method),type:"POST",
          args:org?{company,data:JSON.stringify({revision:params.revision,...args})}:params,
        });
        if(id!==serial)return;
        if(message?.error){feedback(message.error);return;}
        await refresh(org||method==="bind");
      }catch{
        if(id===serial)feedback("操作未完成，请核对输入或刷新后重试。");
      }finally{
        if(id===serial)writing=false;
        if(!writing)root.inert=false;
      }
    }
    function ask(msg,method,args) {
      const id=serial;
      return frappe.confirm(msg,()=>{if(id===serial)return write(method,args);});
    }
    function confirmSync(full) {
      const d=data.directory;
      if(!d.configured||d.busy)return;
      const scope=full?"，并核对已授权的班级、教师、学生与家长。仅保存通讯录和核对统计，不自动建档、关联或开通账号。":"。";
      return ask(`将从「${esc(d.title)}」读取部门与人员到「${esc(company)}」${scope}请确认授权范围仅含本校。`,
        full?"workflow":"sync",{});
    }
    function bind(key,target,version) {
      const d=data.directory, person=d.people.find(p=>p.key===key);
      if(!person||d.busy)return;
      if(person.bound&&!target)return ask(`解除「${esc(person.name)}」在本园的集成关联？`,"bind",{key,employee:""});
      const employee=d.employees.find(e=>e.id===target&&!e.taken&&e.version===version);
      if(!employee||person.bound)return feedback("请先选择本园在职员工。");
      return ask(`请核实为同一人，再将「${esc(person.name)}」关联到「${esc(employee.name)} · ${esc(employee.id)}」。`,
        "bind",{key,employee:employee.id,employee_version:employee.version});
    }
    function associate(op,index) {
      const row=orgRows[index], d=data.directory;
      if(!row?.diff||d.busy)return;
      const target=op==="link"?el("department-"+index)?.value:"";
      const label=d.organization.local.find(r=>r.key===target)?.label;
      if(op==="link"&&!label)return feedback("请选择本校对应部门。");
      const verb=op==="link"?"关联到「"+esc(label)+"」":op==="create"?"在本校新建同名部门并关联":"解除本校关联";
      return ask(`${esc(company)} · 钉钉部门「${esc(row.name)}」<br>确认${verb}？不会变更员工或登录账号。`,
        "associate",{id:row.id,action:op,target});
    }

    root.addEventListener("input",event=>{
      if(event.target.name==="search"){pageNo=1;drawRows();}
    });
    root.addEventListener("change",event=>{
      const field=event.target;
      if(field.tagName!=="SELECT")return;
      if(field.name==="schedule"){el("hour").disabled=field.value!=="daily";return;}
      if(field.name==="orgFilter"){pageNo=1;drawRows();return;}
      if(field.name!=="company")return;
      const next=field.value;
      field.value=company;
      const change=()=>{switchSchool(next);return refresh();};
      return classView?classView.discard(change):change();
    });
    root.addEventListener("click",event=>{
      const name=event.target.closest("[data-do]")?.dataset.do;
      if(!name||writing)return;
      if(name==="refresh")return refresh();
      if(name==="home")return navigate("home");
      if(name.startsWith("go-"))return navigate(name.slice(3));
      if(name==="next"||name==="prev"){pageNo+=name==="next"?1:-1;drawRows();return;}
      if(!data?.directory?.manager)return;
      const d=data.directory;
      if(name==="provision")return openPeople();
      if(name.startsWith("todo-")){
        const t=data.workbench.todos[Number(name.slice(5))];
        if(t)return navigate(t.panel,{filter:t.filter});
      }
      if(name==="connect"){
        const args={root:el("root").value,app_key:el("app_key").value,app_secret:el("app_secret").value};
        if(!d.configured&&(!args.app_key.trim()||!args.app_secret.trim()))return feedback("请填写本园 AppKey 和 AppSecret。");
        el("app_secret").value="";
        return write("connect",args);
      }
      if(name==="disconnect")return ask("确认清除本园连接凭据、通讯录及所有集成关联？","disconnect",{confirm:el("confirm").value});
      if(name==="policy")return write("policy",{schedule:el("schedule").value,hour:el("hour").value});
      if(name==="sync"||name==="workflow")return confirmSync(name==="workflow");
      const match=/^(link|create|unlink)-(\d+)$/.exec(name);
      if(match)return associate(match[1],match[2]);
    });
    wrapper.integrationShow=()=>refresh();
    frappe.router.on("change",()=>{
      if(frappe.get_route()[0]!==PAGE){
        serial++;switchSchool("");data=null;classView=null;orgRows=[];
        if(timer)clearTimeout(timer);
        root.replaceChildren();
      }
    });
  }
  frappe.pages[PAGE].on_page_load=setup;
  frappe.pages[PAGE].on_page_show=wrapper=>wrapper.integrationShow();
})();
