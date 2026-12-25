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
          <p>仅统计本园在职员工档案。集成中心的人员关联独立保存，详见人员匹配。</p></section>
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
      <h3>本园资料检查 ${tag("只读", "ok")}</h3><button type="button" data-do="home">返回总览</button></div>
      <ul>
        ${check("组织架构", data.departments, "个启用部门", "请先在部门档案中维护本园组织架构。")}
        ${check("人员档案", staff?.active, "名在职员工", "请核对员工所属园所和在职状态。")}
        ${!map || !hasStaff ? line("钉钉 ID", staff?.notice || "暂无可核对的员工资料。", "未核对") :
          line("ID 完整性", map.missing ? `有 ${map.missing} 人未填写。授权前请勿用手机号或姓名代填。` : "均已填写。", map.missing ? "待补充" : "通过", map.missing ? "warn" : "ok") +
          line("ID 唯一性", map.conflicts ? `有 ${map.conflicts} 人共用了 ID，请核对档案归属。` : "已填写的 ID 在本园内没有重复。", map.conflicts ? "需核对" : map.mapped ? "通过" : "暂无 ID", map.conflicts ? "warn" : map.mapped ? "ok" : "")}
      </ul><div class="ti-note">${icon("shield")}<span>仅检查本地资料，不验证企业授权或在线连接。检查结果不会触发账号创建、授权或同步。</span></div>
    </section>`;
  }


  const panels = {home:"集成总览", dingtalk:"钉钉接入", organization:"组织同步", people:"人员同步", matching:"人员匹配", classes:"班级同步", policy:"同步策略", history:"同步日志"};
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

  function banner(d) {
    return `<section class="ti-banner"><span class="ti-icon">${icon("link")}</span>
      <div><h3>钉钉通讯录 ${tag(state(d), d.configured ? "ok" : "")}</h3>
      <p>${d.synced_at ? "上次同步成功　"+time(d.synced_at) : "先核对园所与应用范围，再同步通讯录并确认人员关联。"}</p></div>
      ${d.manager && d.configured ? sync(d) : go("dingtalk",d.manager?"配置钉钉":"查看本园检查",true)}</section>
      ${last(d)}
      ${d.manager && d.configured ? `<nav class="ti-actions">${go("dingtalk","接入配置")}${go("organization","组织架构")}${go("people","人员名单")}${go("classes","班级同步")}${go("matching","确认人员关联")}${d.synced_at?action("provision","人员快速开通",true,d.busy):""}${go("policy","同步策略")}${go("history","同步日志")}</nav>` : ""}`;
  }

  function connection(data,d) {
    if (!d.manager) return checks(data);
    const saved = d.configured;
    return `<section class="ti-settings">
      <div class="ti-heading"><h3>企业内部应用 ${tag(state(d),saved?"ok":"")}</h3>${go("home","返回总览")}</div>
      <p>请为 ${esc(data.company)} 使用独立的钉钉应用，开放所需部门及成员的读取权限。可见范围只选本园。</p>
      <div class="ti-fields">
        <label>AppKey<input type="text" name="app_key" maxlength="140" autocomplete="off" ${saved ? "disabled" : ""} placeholder="${saved ? esc(d.key_hint) : "应用标识"}"></label>
        <label>AppSecret<input type="password" name="app_secret" maxlength="256" autocomplete="new-password" placeholder="${saved ? "已加密保存，留空沿用" : "仅在本页输入应用密钥"}"></label>
        <label>根部门 ID<input type="text" name="root" inputmode="numeric" maxlength="19" value="${esc(d.root || "1")}" ${saved ? "disabled" : ""}></label>
      </div>
      <p>根部门默认为 1，组织同步只读取内部通讯录，家校通讯录请在「班级同步」单独预览。只同步指定园区时请填写该部门编号。更换应用或根部门前需解除原连接。</p>
      ${saved ? `<div class="ti-latest">已验证部门　<b>${esc(d.title)}</b><small>${time(d.checked)}</small></div>` : ""}
      ${last(d)}
      <div class="ti-actions">${action("connect",saved ? "重新验证并保存" : "验证并保存", !saved, d.busy)}
        ${saved ? sync(d) + go("matching","人员匹配") + go("classes","班级同步") + go("policy","同步策略") : ""}${go("history","同步日志")}</div>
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
      ${note("每次同时拉取部门和人员。人员匹配仍由管理员确认，不会根据钉钉离职状态停用童健云账号。")}</section>`;
  }

  function historyPanel(d) {
    return `<section><div class="ti-heading"><h3>最近 100 次操作</h3>${go("home","返回总览")}</div>
      ${d.logs?.length ? grid(["发起时间","操作","状态","摘要","操作人","结束时间"], d.logs.map(row=>[
        time(row.creation),esc(row.action),tag(row.state,row.state==="成功"?"ok":row.state==="失败"?"warn":""),esc(row.note),
        row.action==="定时同步"?"系统":esc(row.owner),time(row.finished_at),
      ])) : '<div class="ti-empty">暂无操作记录</div>'}</section>`;
  }

  function panelContent(data,panel) {
    const d=data.directory || {};
    if (panel==="home") return summary(data);
    if (panel==="dingtalk") return connection(data,d);
    if (!d.manager) return checks(data);
    if (panel==="history") return historyPanel(d);
    if (!d.configured) return `<section class="ti-empty">请先验证本园钉钉应用${go("dingtalk","配置钉钉",true)}</section>`;
    if (panel==="classes") return '<div class="ti-classes" aria-live="polite">正在读取班级设置…</div>';
    if (panel==="policy") return policyPanel(d);
    const org = panel==="organization", match = panel==="matching";
    const people = d.people || [], pending=people.filter(p=>!p.bound || p.review).length;
    return `<section><div class="ti-heading"><h3>${esc(d.title)}
      ${tag(org ? (d.departments?.length||0)+" 个部门" : people.filter(p=>!p.absent).length+" 人 · 待确认或复核 "+pending+" 人", "ok")}</h3>
      <small>上次成功　${time(d.synced_at)}</small>${sync(d)}</div>
      ${last(d)}
      ${d.synced_at ? `<div class="ti-actions"><input name="search" type="search" placeholder="${org?"搜索部门":"搜索姓名、部门、职务"}" aria-label="搜索通讯录">
        ${org?go("people","查看人员"):match?`<select name="filter" aria-label="关联状态"><option value="">全部状态</option><option value="pending">待确认及复核</option><option value="bound">已确认</option></select>`:go("matching","确认人员关联")}
        ${!org?action("provision","人员快速开通",true,d.busy):""}${go("history","同步日志")}</div><div class="ti-results"></div>` : '<div class="ti-empty">暂无通讯录，请先同步组织与人员。</div>'}
      ${note(org ? "仅显示内部部门，不含家校通讯录。部门人数按直属人员统计，跨部门人员在人员列表中去重。" :
        "同步结果仅保存于集成中心。关联前请核对身份，解除关联不会更改原有考勤资料。")}</section>`;
  }

  function render(data, panel) {
    if (!data.company) return `<section class="ti-empty">尚无可用园所，请先在学校管理中关联业务公司。${retry}</section>`;
    const options = data.schools.map(co => `<option ${co === data.company ? "selected" : ""} value="${esc(co)}">${esc(co)}</option>`).join("");
    return `<header><h2>${panels[panel]}</h2>
      ${data.schools.length > 1 ? `<select name="company" aria-label="选择园所">${options}</select>` : `<span class="ti-school">${esc(data.company)}</span>`}
      ${panel==="classes" && data.directory?.configured && data.directory?.manager?"":`<small>检查时间　${time(data.checked_at)}</small>
      <button type="button" data-do="refresh">${icon("refresh")}刷新</button>`}</header>
      <div class="ti-feedback" role="status" hidden></div>${panelContent(data,panel)}`;
  }

  function setup(wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: "第三方集成中心", single_column: true});
    const root = document.createElement("main");
    root.className = "tjy-integrations";
    page.main.empty().append(root);
    let serial = 0, company = "", panel = "home", data, timer, writing=false, pageNo=1;
    const el = name => root.querySelector(`[name="${name}"]`);
    const feedback = text => {
      const output=root.querySelector(".ti-feedback");
      if (output) { output.textContent=text; output.hidden=false; }
    };
    function drawRows() {
      if (!["organization","people","matching"].includes(panel) || !data?.directory?.synced_at) return;
      const target=root.querySelector(".ti-results");
      if (!target) return;
      const d=data.directory, org=panel==="organization", match=panel==="matching";
      const query=el("search").value.trim().toLowerCase(), filter=el("filter")?.value;
      const departments=new Map(d.departments.map(row=>[row.id,row.name]));
      const local=new Map((d.employees || []).map(e=>[e.id,e]));
      const label=e=>[e.name,e.department,e.id].filter(Boolean).join(" · ");
      const units=p=>p.departments.map(id=>departments.get(id)).join("、");
      const rows=(org ? d.departments : d.people).filter(row=>{
        if (filter==="pending" && row.bound && !row.review) return false;
        if (filter==="bound" && (!row.bound || row.review)) return false;
        return (org ? [row.name,departments.get(row.parent)] : [row.name,units(row),row.title]).join(" ").toLowerCase().includes(query);
      });
      const pages=Math.max(1, Math.ceil(rows.length/15));
      pageNo=Math.max(1,Math.min(pageNo,pages));
      const source=rows.slice((pageNo-1)*15,pageNo*15);
      const choices=(d.employees || []).filter(e=>!e.taken);
      const heads=org?["部门","上级部门","直属人数"]:["钉钉人员","所属部门","档案核对",...(match?["本园员工","操作"]:[])];
      const body=source.map(row=>{
        if (org) return [`<b>${esc(row.name)}</b><small>第 ${row.depth+1} 级</small>`,esc(departments.get(row.parent)||"授权根部门"),count(row.count)+" 人"];
        const cells=[`<b>${esc(row.name)}</b><small>${esc(row.title)}</small>`,esc(units(row)||"—"),tag(row.reason,row.review?"warn":row.bound?"ok":"")];
        if (!match) return cells;
        const employee=local.get(row.bound);
        if (row.bound) cells.push(employee?esc(label(employee)):"原员工已不在本园在职名单",action("unlink-"+row.key,"解除",false,d.busy));
        else {
          cells.push(`<select name="emp-${row.key}" aria-label="为${esc(row.name)}选择员工"><option value="">请选择本园员工</option>
            ${choices.map(e=>`<option value="${esc(e.id)}" ${row.suggestion===e.id?"selected":""}>${esc(label(e))}</option>`).join("")}</select>`,
            action("bind-"+row.key,"确认关联",true,d.busy||!choices.length));
        }
        return cells;
      });
      target.innerHTML = (rows.length ? grid(heads,body) : '<div class="ti-empty">没有符合条件的记录</div>') +
        `<div class="ti-pager">共 ${rows.length} 条　${pageNo} / ${pages} ${action("prev","上一页",false,pageNo<=1)} ${action("next","下一页",false,pageNo>=pages)}</div>`;
    }

    async function refresh(keep=false) {
      if (timer) clearTimeout(timer);
      const id=++serial, part=frappe.get_route()[1];
      panel=Object.hasOwn(panels,part) ? part : "home";
      const search=keep && root.querySelector ? el("search")?.value : "";
      const filter=keep && root.querySelector ? el("filter")?.value : "";
      if (!keep) pageNo=1;
      writing=false;
      data=null;
      root.innerHTML='<div class="ti-empty" role="status">正在读取园所资料…</div>';
      try {
        const {message} = await frappe.call({
          method:"tongjianyun.tongjianyun_integrations.api.overview", type:"GET", args:{company,panel},
        });
        if (id!==serial) return;
        data=message;
        company=data.company;
        root.innerHTML=render(data,panel);
        if (search && el("search")) el("search").value=search;
        if (filter && el("filter")) el("filter").value=filter;
        if (panel==="classes" && data.directory?.manager && data.directory.configured) {
          await frappe.require(["/assets/tongjianyun/css/school_sync.css?v=3.css",
                                "/assets/tongjianyun/js/school_sync.js?v=2.js"]);
          if (id!==serial) return;
          frappe.tjySchoolSync(root.querySelector(".ti-classes"),company,data.directory,()=>refresh(true));
        }
        drawRows();
        if (panel!=="classes" && data.directory?.busy) timer=setTimeout(()=>refresh(true),5000);
      } catch {
        if (id!==serial) return;
        company="";
        root.innerHTML=`<section class="ti-empty" role="alert">无法加载资料，请核对园所权限或重试。${retry}${go("home","返回总览")}</section>`;
      }
    }

    async function write(method,args) {
      if (writing || !data?.directory?.manager) return;
      writing=true;
      const id=serial;
      if (timer) clearTimeout(timer);
      root.inert=true;
      feedback(method==="connect" ? "正在验证本园钉钉应用…" : "正在处理…");
      try {
        const {message}=await frappe.call({
          method:"tongjianyun.tongjianyun_integrations.directory."+method, type:"POST",
          args:{company, revision:data.directory.revision,...args},
        });
        if (id!==serial) return;
        if (message?.error) { feedback(message.error); return; }
        await refresh(method==="bind");
      } catch {
        if (id===serial) feedback("操作未完成，请核对输入或刷新后重试。");
      } finally {
        if(id===serial) writing=false;
        if(!writing) root.inert=false;
      }
    }

    root.addEventListener("input",event=>{
      if(event.target.name==="search") {pageNo=1;drawRows();}
    });
    root.addEventListener("change",event=>{
      const field=event.target;
      if(field.tagName!=="SELECT") return;
      if(field.name==="schedule"){el("hour").disabled=field.value!=="daily";return;}
      if(field.name==="filter"){pageNo=1;drawRows();return;}
      if(field.name && field.name!=="company") return;
      company=field.value;
      return refresh();
    });
    root.addEventListener("click",event=>{
      const name=event.target.closest("[data-do]")?.dataset.do;
      if(!name||writing) return;
      if(name==="refresh") return refresh();
      if(name==="home"||name==="go-home") return frappe.set_route(PAGE);
      if(name.startsWith("go-")) return frappe.set_route(PAGE,name.slice(3));
      if(name==="next"||name==="prev"){pageNo+=name==="next"?1:-1;drawRows();return;}
      if(!data?.directory?.manager) return;
      const id=serial, d=data.directory;
      const ask=(msg,method,args)=>frappe.confirm(msg,()=>{if(id===serial) return write(method,args);});
      if(name==="provision") return frappe.tjyOpenProvisioning(company,{refresh:()=>refresh(true)});
      if(name==="connect"){
        const args={root:el("root").value,app_key:el("app_key").value,app_secret:el("app_secret").value};
        if(!d.configured && (!args.app_key.trim()||!args.app_secret.trim())) return feedback("请填写本园 AppKey 和 AppSecret。");
        el("app_secret").value="";
        return write("connect",args);
      }
      if(name==="disconnect") return ask("确认清除本园连接凭据、通讯录及所有集成关联？","disconnect",{confirm:el("confirm").value});
      if(name==="policy") return write("policy",{schedule:el("schedule").value,hour:el("hour").value});
      if(name==="sync") return ask(`将从「${esc(d.title)}」读取部门与人员到「${esc(company)}」，请确认授权范围仅含本园。`,"sync",{});
      if(name.startsWith("bind-")||name.startsWith("unlink-")){
        const key=name.split("-")[1], person=d.people.find(p=>p.key===key);
        if(!person) return;
        if(person.bound) return ask(`解除「${esc(person.name)}」在本园的集成关联？`,"bind",{key,employee:""});
        const employee=d.employees.find(e=>e.id===el("emp-"+key).value);
        if(!employee) return feedback("请先选择本园在职员工。");
        return ask(`请核实为同一人，再将「${esc(person.name)}」关联到「${esc(employee.name)} · ${esc(employee.id)}」。`,
          "bind",{key,employee:employee.id,employee_version:employee.version});
      }
    });
    wrapper.integrationShow=()=>refresh();
    frappe.router.on("change",()=>{
      if(frappe.get_route()[0]!==PAGE){
        serial++;company="";data=null;
        if(timer) clearTimeout(timer);
        root.replaceChildren();
      }
    });
  }
  frappe.pages[PAGE].on_page_load=setup;
  frappe.pages[PAGE].on_page_show=wrapper=>wrapper.integrationShow();
})();
