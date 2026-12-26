/* Scoped to a single company selected on the workbench. */
frappe.tjyAccounts = async ({company, view, review, refresh}) => {
    if (view === "review") return review();
    const esc = value => frappe.utils.escape_html(String(value ?? ""));
    const box = document.createElement("dialog");
    const tabs = {users:"用户管理",positions:"岗位与权限",review:"权限检查",handover:"离职交接",history:"操作日志"};
    const btn = (id,label,kind="",value="",off=false) =>
        `<button type="button" class="${kind}" data-move="${id}" data-value="${esc(value)}" ${off?"disabled":""}>${esc(label)}</button>`;
    const opts = (rows, value="") => Object.entries(rows).map(([k,v]) =>
        `<option value="${esc(k)}" ${value===k?"selected":""}>${esc(v)}</option>`).join("");
    const $ = s => box.querySelector(s);
    const all = s => Array.from(box.querySelectorAll(s));
    const rpc = async (method, args={}, type="POST") => (await frappe.call({
        method:"tongjianyun."+ (method==="save_template"?"account_policy":["preview","employee_contact"].includes(method)?"account_login":"school_accounts")+"."+method,
        args:{company,...args},type, silent:true
    })).message;
    const existing=document.querySelector(".tjy-acct[open]");
    if(existing){
        if(view==="teachers"&&existing.dataset.company===company&&existing.querySelector("aside")?.hidden)
            existing.querySelector('[data-move="teachers"]')?.click();
        return;
    }
    box.className="tjy-acct";
    box.dataset.company=company;
    box.setAttribute("aria-label","本园系统管理");
    box.innerHTML=`<header><strong>系统管理</strong><span>${esc(company)}</span>${btn("close","关闭")}</header>
        <nav></nav><div class="ac-message" role="status" aria-live="polite"></div><main></main><aside hidden></aside>`;
    document.body.append(box);
    box.showModal();
    let data, roles, current, changed=false, busy=false, offset=0, search="", role="", status="", edit=null;
    const chosen=new Set();
    const message=(text="",bad=false)=>{
        $(".ac-message").textContent=text;
        $(".ac-message").classList.toggle("bad",bad);
    };
    const account=id=>data.users.find(u=>u.name===id)?.username||(id?.endsWith("@accounts.tongjianyun.test")?"园内账号":id);
    const masked=phone=>phone?(phone.length>=8?phone.slice(0,3)+"****"+phone.slice(-4):"****"+phone.slice(-2)):"—";
    const roleName=id=>roles[id]||id;
    const selectedValues=key=>all(`input[data-group="${key}"]:checked`).map(el=>el.value);
    function errorMessage(error){
        const source=error?.responseJSON || error;
        let entries=source?._server_messages || source?.messages;
        try{
            if(typeof entries==="string")entries=JSON.parse(entries);
            if(Array.isArray(entries)){
                for(const entry of entries){
                    const info=typeof entry==="string"?JSON.parse(entry):entry;
                    if(info?.message&&!info.alert&&!/Traceback|@accounts\.tongjianyun\.test/.test(info.message))
                        return info.message;
                }
            }
        }catch{}
        if(error instanceof Error && error.message && !error.message.includes("Traceback"))return error.message;
        return error?.status===403?"当前账号无权执行此操作，请核对本园管理权限。":"操作未完成，请刷新后重试。";
    }
    const guard=async fn=>{
        if(busy)return;
        busy=true;box.setAttribute("aria-busy","true");message();
        try{await fn();}
        catch(e){
            message(errorMessage(e),true);
        }finally{busy=false;box.removeAttribute("aria-busy");}
    };
    const scopeLabel=u=>[...u.classes,...u.sites.map(v=>data.options.sites[v]||v),...u.warehouses].join("、")||
        (u.portal?"门户关联":"本园");
    const pendingTeacher=u=>data.pending_teachers?.includes(u.name);
    const warning=u=>Boolean(u.enabled&&(u.conflicts.length||u.departed||pendingTeacher(u)||!u.roles.length||
        (u.roles.includes("班级教师")&&!u.classes.length)||(u.roles.includes("库存主管")&&!u.warehouses.length)));
    const available=u=>u.enabled&&!u.portal&&!u.locked&&!u.departed;
    const visible=u=>(!role||u.roles.includes(role))&&(!search||[u.full_name,u.username,u.phone,u.email].join(" ").toLowerCase().includes(search))&&
        (!status||(status==="gap"&&warning(u))||(status==="active"&&u.enabled)||(status==="off"&&!u.enabled));
    function table(){
        const list=data.users.filter(visible);
        const chooseable=list.filter(available);
        const rows=list.map(u=>`<tr>
          <td><input type="checkbox" aria-label="选择${esc(u.full_name)}" data-user="${esc(u.name)}" ${chosen.has(u.name)?"checked":""} ${available(u)?"":"disabled"}></td>
          <td><strong>${esc(u.full_name)}</strong></td><td>${esc(u.username||u.email||"未设置")}</td><td>${esc(masked(u.phone))}</td>
          <td>${u.roles.map(r=>`<em>${esc(roleName(r))}</em>`).join("")||"待分配"}</td>
          <td>${esc(scopeLabel(u))}</td><td><span class="${!u.enabled?"":warning(u)?"ac-attn":"ac-ok"}">${!u.enabled?"已停用":u.departed?"待交接":pendingTeacher(u)?"已启用 · 待补档":warning(u)?"待完善":"已启用"}</span></td>
          <td>${pendingTeacher(u)?btn("teacher-profile","补档","",u.name):""}${btn("edit",u.locked?"查看":"管理","ac-link",u.name)}</td></tr>`).join("");
        $("#ac-list").innerHTML=`<table><thead><tr><th><input type="checkbox" aria-label="全选可操作账号" data-all ${chooseable.length&&chooseable.every(u=>chosen.has(u.name))?"checked":""}></th>
          <th>姓名</th><th>用户名</th><th>手机号码</th><th>岗位</th><th>数据范围</th><th>状态</th><th>操作</th></tr></thead>
          <tbody>${rows}</tbody></table>${rows?"":'<p>没有符合条件的单园账号</p>'}`;
        $("#ac-total").textContent=`共 ${list.length} 人，已选 ${chosen.size} 人`;
        $('[data-move="bulk"]').disabled=!chosen.size;
    }
    function users(){
        const list=data.users;
        const counts=[["","全部用户",list.length],["active","已启用",list.filter(u=>u.enabled).length],
            ["gap","待完善",list.filter(warning).length],["off","已停用",list.filter(u=>!u.enabled).length]];
        const filterMap=Object.fromEntries([...new Set(list.flatMap(u=>u.roles))].map(k=>[k,roleName(k)]));
        $("main").innerHTML=`<div class="ac-top"><h2>用户管理</h2>${data.can_provision?btn("provision","从钉钉开通"):""}${btn("teachers","开通教师")}${btn("import","批量导入")}${btn("new","＋ 新建用户","ac-primary")}</div>
          <div class="ac-counts">${counts.map(([k,t,n])=>btn("filter",t+"   "+n,status===k?"ac-selected":"",k)).join("")}</div>
          <div class="ac-tools"><input type="search" id="ac-search" aria-label="搜索账号" placeholder="搜索姓名、用户名、手机或邮箱" value="${esc(search)}">
          <select aria-label="岗位筛选" id="ac-roles"><option value="">全部岗位</option>${opts(filterMap,role)}</select>
          <span id="ac-total"></span>${btn("bulk","批量增加岗位")}</div>
          <div id="ac-list" class="ac-scroll"></div><small>仅统计本园单园账号，含供应商和家长网站账号。自己、园长、管理员及带其他系统权限的账号仅供查看。</small>`;
        table();
    }
    function positions(){
        $("main").innerHTML=`<div class="ac-top"><h2>本园岗位模板</h2>${btn("preset","＋ 新建模板","ac-primary")}</div>
          <p>在标准岗位内选择职责并收紧操作。应用模板时复制当时的权限，后续修改不改变已分配人员。</p>
          <div class="ac-cards">${data.templates.map(t=>{
            const affected=data.users.filter(u=>u.template===t.id);
            return `<section><strong>${esc(t.title)}</strong><p>${esc(t.roles.map(roleName).join("、"))} · 限制 ${t.disabled.length} 项</p>
              <small>已应用 ${affected.length} 人 ${esc(affected.map(u=>u.full_name).join("、"))}</small>
              ${btn("preset","编辑","",t.id)} ${btn("copy","复制","",t.id)}</section>`;
          }).join("")}</div><h3>可分配的标准岗位</h3><div class="ac-cards">${data.roles.map(r=>`<section><strong>${esc(r.label)}</strong><small>${esc(r.id)}</small><p>${esc(r.duty)}</p>${portal(r.id)?"":btn("base","查看并复制","ac-link",r.id)}</section>`).join("")}</div>`;
    }
    function handover(){
        $("main").innerHTML=`<h2>离职交接</h2><p>按学期项目转交尚未完成的周任务，已完成、审核中及已签字的记录保留。原始采购和财务单据由原流程核对。</p>
          <div class="ac-scroll"><table><thead><tr><th>原负责人</th><th>学期项目</th><th>任务</th><th>未提交</th><th>接替人</th><th>操作</th></tr></thead><tbody>
          ${data.checks.map((t,i)=>`<tr><td>${esc(data.users.find(u=>u.name===t.user)?.full_name||t.user)}</td><td>${esc(t.project)}</td><td>${esc(t.kind)}</td><td>${t.count}</td>
            <td><select id="ac-to-${i}" aria-label="选择接替人"><option value="">请选择接替人</option>${opts(Object.fromEntries(t.candidates.map(id=>[id,data.users.find(u=>u.name===id)?.full_name+" · "+account(id)])))}</select></td>
            <td>${t.separate?btn("transfer","转交","ac-link",i):"请核对学期项目"}</td></tr>`).join("")}</tbody></table>
            ${data.checks.length?"":"<p>暂无需要核对的周任务</p>"}</div>
            <h3>采购、配送与验收草稿</h3><small>转交后为接替人建立待办，保留制单人和原始审核记录。提交前会核对其单据权限。</small>
            <div class="ac-scroll"><table><thead><tr><th>原办理人</th><th>类型</th><th>单据</th><th>接替人</th><th>操作</th></tr></thead><tbody>
            ${data.drafts.map((d,i)=>`<tr><td>${esc(account(d.user))}</td><td>${esc(d.title)}</td><td>${esc(d.name)}</td>
              <td><select aria-label="草稿接替人" id="ac-draft-${i}"><option value="">请选择接替人</option>
              ${opts(Object.fromEntries(data.users.filter(u=>u.name!==d.user&&u.enabled&&!u.departed&&!u.portal&&
                u.roles.some(r=>data.matrix[d.doctype]?.grants[r]?.includes("write"))).map(u=>[u.name,u.full_name+" · "+account(u.name)])))}</select></td>
              <td>${btn("draft","转交","ac-link",i)}</td></tr>`).join("")}</tbody></table>
              ${data.drafts.length?"":"<p>暂无需要转交的草稿</p>"}</div>`;
    }
    async function history(){
        const rows=await rpc("history",{start:offset},"GET");
        $("main").innerHTML=`<div class="ac-top"><h2>操作日志</h2>${btn("prev","上一页","","",!offset)}${btn("next","下一页","","",rows.length<30)}</div>
        <div class="ac-scroll"><table><thead><tr><th>时间</th><th>操作人</th><th>对象</th><th>操作</th><th>变更内容</th></tr></thead><tbody>
        ${rows.map(d=>`<tr><td>${esc(d.creation.slice(0,16))}</td><td>${esc(account(d.actor))}</td><td>${esc(account(d.target_account))}</td><td>${esc(d.operation)}</td><td>${esc(d.summary)}</td></tr>`).join("")}</tbody></table>${rows.length?"":"<p>暂无管理操作</p>"}</div>`;
    }
    const portal=id=>["家长","供应商门户"].includes(id);
    function checks(key,values,selected=[]){
        return `<div class="ac-checks">${Object.entries(values).map(([id,label])=>`<label><input type="checkbox" data-group="${key}" value="${esc(id)}" ${selected.includes(id)?"checked":""}>${esc(label)}</label>`).join("")||"<small>暂无可选记录</small>"}</div>`;
    }
    function rights(selected,disabled=[],readOnly=false){
        const keys=["read","create","write","submit","export"];
        const rows=Object.entries(data.matrix).map(([dt,m])=>{
            const allowed=new Set(selected.flatMap(r=>m.grants[r]||[]));
            if(!allowed.size)return "";
            return `<tr><td>${esc(m.title)}</td>${keys.map(key=>{
                const id=dt+"."+key;
                if(!allowed.has(key))return "<td>—</td>";
                if(key==="read"||key==="export")return "<td>✓</td>";
                return `<td><input aria-label="${esc(m.title+" "+key)}" type="checkbox" data-restrict="${esc(id)}" ${disabled.includes(id)?"":"checked"} ${readOnly?"disabled":""}></td>`;
            }).join("")}</tr>`;
        }).join("");
        return rows?`<h4>关键操作权限</h4><small>勾选代表保留岗位权限。查看、导出与未授权项由系统控制。审核和单据状态仍受业务规则限制。</small>
            <table class="ac-matrix"><thead><tr><th>业务</th><th>查看</th><th>新建</th><th>编辑</th><th>提交</th><th>导出</th></tr></thead><tbody>${rows}</tbody></table>`:"";
    }
    const getLimits=()=>all("[data-restrict]:not(:checked)").map(x=>x.dataset.restrict);
    function open(title,html,buttons){
        const pane=$("aside");
        pane.hidden=false;
        pane.innerHTML=`<header><strong>${esc(title)}</strong>${btn("back","返回")}</header><div class="ac-edit">${html}</div><footer>${buttons}</footer>`;
        $("main").inert=true;$("nav").inert=true;
        $('.ac-edit input:not([hidden],[disabled],[type="radio"])')?.focus();
    }
    function back(){
        clearTimeout(edit?.timer);
        $("aside").classList.remove("ac-wide");
        $("aside").hidden=true;$("aside").innerHTML="";$("main").inert=false;$("nav").inert=false;edit=null;message();
    }
    const identity=()=>$('input[name="ac-kind"]:checked')?.value || "";
    function chooseIdentity(role){
        const external=portal(role);
        $("#ac-staff").hidden=external;
        const employee=$("#ac-employee");
        if(employee){
            employee.closest("label").hidden=external;
            if(external&&employee.value){
                employee.value="";
                employeeContact(employee);
            }
        }
        const area=$("#ac-association");
        area.hidden=!external;
        area.replaceChildren();
        message();
        const save=$('aside [data-move="save"]');
        save.disabled=false;
        if(!external)return;
        const label=role==="家长"?"监护人":"供应商";
        const records=data.parties[role]||{};
        const available=Object.keys(records).length>0;
        const note=available?(role==="家长"?"请使用监护人档案中的邮箱。":"仅可办理关联供应商的询价、配送和对账业务。"):
            (role==="家长"?"暂无可关联的监护人，请先核对本园学生和监护人档案。":
             "暂无可关联的供应商，请先在供应商档案中启用供应商，并将适用园所限定为本园。");
        area.innerHTML=`<label>关联${label} <b>*</b>
            <select id="ac-party" required aria-describedby="ac-party-note" ${available?"":"disabled"}>
                <option value="">请选择本园${label}档案</option>${opts(records)}
            </select></label><small id="ac-party-note" class="${available?"":"ac-attn"}">${note}</small>`;
        save.disabled=!available;
    }
    function renderScopes(selected,values){
        $("#ac-scopes").innerHTML=
          [["classes","班级",selected.includes("班级教师")],["sites","负责食堂",selected.some(id=>["采购经办员","现场验收员","库存主管","厨房经办员","保健与食品安全员","食品安全员"].includes(id))],["warehouses","仓库",selected.includes("库存主管")]]
          .map(([k,t,must])=>`<details ${must||values[k]?.length?"open":""}><summary>${t} ${must?"*":"（可选）"}</summary>${checks(k,data.options[k],values[k])}</details>`).join("");
    }
    function refreshRoles(initial=null){
        const selected=selectedValues("roles");
        if($("#ac-scopes")){
            const values=Object.fromEntries(["sites","classes","warehouses"].map(k=>[k,initial?initial[k]:selectedValues(k)]));
            renderScopes(selected,values);
        }
        $("#ac-rights").innerHTML=rights(selected,initial?.disabled||getLimits());
    }
    function suggest(manual){
        const field=$("#ac-username"), note=$("#ac-note"), name=$("#ac-name").value.trim();
        const value=field.value.trim().toLowerCase(), state=edit;
        state.manual=manual;
        clearTimeout(state.timer);
        const version=++state.revision;
        const hint=(msg,ok=false)=>{
            note.textContent=msg;
            note.className=ok?"ac-ok":"ac-attn";
            field.setAttribute("aria-invalid",String(!ok));
        };
        if(!manual)field.value="";
        if(!manual&&!name)return hint("输入姓名后自动推荐用户名。",true);
        if(manual&&value===state.source.username&&value)return hint("当前用户名",true);
        if(manual&&!/^[a-z][a-z0-9_]{1,31}$/.test(value))return hint("2 至 32 位，英文字母开头，可含数字和下划线。");
        note.textContent=manual?"正在检查用户名…":"正在生成用户名…";
        note.className="";
        state.timer=setTimeout(async()=>{
            try{
                const result=await rpc("preview",manual?{username:value}:{name});
                if(edit!==state||state.revision!==version)return;
                if(!manual)field.value=result.username;
                hint(result.available?"用户名可用，可手动修改。":"用户名不可用，请换一个。",result.available);
            }catch{
                if(edit===state&&state.revision===version)hint("暂时无法核对，请手动填写用户名，保存时将再次检查。");
            }
        },260);
    }
    async function employeeContact(el){
        const employee=el.value;
        const fields=["name","phone","email"].map(k=>$("#ac-"+k));
        const before=fields.map(f=>f.value);
        if(!employee){
            fields.forEach(f=>{if(edit.contact?.[f.id.slice(3)]===f.value)f.value="";});
            edit.contact=null;
            if(!edit.manual)suggest(false);
            return;
        }
        el.disabled=true;
        let values;
        try{
            values=await rpc("employee_contact",{employee});
        }finally{el.disabled=false;}
        if(!el.isConnected||employee!==el.value||identity())return;
        edit.contact=values;
        fields.forEach((f,i)=>{if(f.value===before[i])f.value=values[f.id.slice(3)];});
        if(!edit.manual)suggest(false);
    }
    function showDelivery(result,title){
        changed=true;
        edit={kind:"delivery"};
        const setup=result.delivery==="setup";
        const expiry=setup&&(result.seconds%60?result.seconds+" 秒":(result.seconds/60)+" 分钟");
        open(title,`<h4>用户名 · ${esc(result.username)}</h4>
          <p>核对身份后单独交给本人，关闭后将无法再次查看。</p>
          <label>${setup?"一次性设置链接":"自动生成的安全密码"}<input id="ac-secret" autocomplete="off" readonly></label>
          <small id="ac-copy-status" role="status">${setup?`链接 ${esc(expiry)}内有效，使用一次即失效。`:"请提醒用户登录后立即修改密码。"}</small>`,
          btn("back","完成")+btn("copy-secret",setup?"复制链接":"复制密码","ac-primary"));
        $("#ac-secret").value=setup?location.origin+result.path:result.password;
    }
    function dismiss(){
        if(edit?.kind==="teacher-preview")return teacherEditor(edit.rows);
        const update=edit?.kind==="delivery"||(edit?.kind?.startsWith("teacher")&&changed);
        back();
        if(update)return reload();
    }
    function editor(kind,source={}){
        const preset=kind==="template", bulk=kind==="bulk", user=source.name;
        edit={kind,source,revision:0,manual:Boolean(user&&source.username)};
        const disabled=source.locked||source.portal||source.departed||user&&!source.enabled;
        const rowRoles=Object.fromEntries(data.roles.filter(r=>!portal(r.id)).map(r=>[r.id,r.label]));
        const text=(id,title,value="",type="text")=>`<label>${title}<input type="${type}" id="ac-${id}" autocomplete="off" value="${esc(value)}"></label>`;
        const buttons=user&&!source.locked?btn("activate",source.enabled?"停用账号":"启用账号","",user)+
            (source.enabled&&!source.departed?btn("reset",source.email?"重置密码":"签发设置链接","",user):""):"";
        if(disabled){
            open(source.full_name,`<p>用户名　${esc(account(user))}</p><p>${esc(source.email)}　${esc(masked(source.phone))}</p><p>${esc(source.roles.map(roleName).join("、"))} · ${esc(scopeLabel(source))}</p>
              <p>${source.locked?"受保护账号，请由系统管理员办理。":source.portal?"门户档案由系统管理员核对。":"停用或离职账号，请先交接未完工作。"}</p>
              ${rights(source.roles,source.disabled,true)}`,buttons||btn("back","关闭"));return;
        }
        const templateOptions=Object.fromEntries(data.templates.map(t=>[t.id,t.title]));
        open(preset?"岗位模板":bulk?"批量增加岗位":user?"管理用户":"新建用户",`
          ${preset?text("title","本园模板名称 *",source.title):bulk?`<p>将为选定的 ${chosen.size} 人增加岗位，保留现有权限与范围。范围缺失或兼岗冲突时整批取消。</p>`:`
            <h4>基本信息 · ${esc(company)}</h4>
            ${kind==="new"?`<div class="ac-kind" role="radiogroup" aria-label="账号类型">
              <label><input type="radio" name="ac-kind" value="" checked>园内员工</label>
              ${data.roles.filter(r=>portal(r.id)).map(r=>`<label><input type="radio" name="ac-kind" value="${esc(r.id)}">${esc(r.label)}</label>`).join("")}
            </div><div id="ac-association" hidden></div>`:""}
            ${!user&&Object.keys(data.options.employees).length?`<label>关联在岗员工（可选）<select id="ac-employee"><option value="">暂不关联</option>${opts(data.options.employees)}</select></label>`:""}
            <div class="ac-split">${text("name","姓名 *",source.first_name)}${text("username","用户名 *",source.username)}</div>
            <div class="ac-hint"><small id="ac-note" role="status">${user?"修改用户名会改变该用户的登录方式。":"按姓名推荐拼音，可手动修改。"}</small>${btn("suggest","按姓名生成","ac-link")}</div>
            <div class="ac-split">${text("phone","手机号码",source.phone,"tel")}
            ${user?`<label>电子邮箱<input readonly value="${esc(source.email||"未填写")}"></label>`:text("email","电子邮箱（选填）","","email")}</div>
            ${data.login.username&&data.login.password?"":"<small class='ac-attn'>站点未启用用户名密码登录，请确认其他登录方式可用。</small>"}
            ${user?"":`<label>账号激活方式<select id="ac-delivery">
              <option value="setup">一次性链接 · 首次使用前本人设置密码</option>
              <option value="password">生成安全密码 · 仅显示一次</option>
              <option value="mail">发送激活邮件 · 需要真实邮箱</option>
            </select></label><small id="ac-delivery-note">保存后复制链接，核对身份后交给本人。系统不会发送邮件。</small>`}
            <div id="ac-staff"><label>套用岗位模板<select id="ac-template"><option value="">手动配置</option>${opts(templateOptions,source.template)}</select></label>`}
          <h4>岗位分配 *</h4>${checks("roles",rowRoles,source.roles)}
          <small>管理员与园长由系统管理员授权。</small>
          ${!preset&&!bulk?'<h4>数据范围</h4><small>带星号的范围必选。其余留空时沿用岗位在本园的可见范围。</small><div id="ac-scopes"></div>':""}
          <div id="ac-rights"></div>
          ${!bulk?btn("restore","恢复标准岗位权限","ac-link"):""}${!preset&&!bulk?"</div>":""}`,
          buttons+btn("save",preset?"保存模板":bulk?"确认增加岗位":user?"保存修改":"保存并启用","ac-primary"));
        refreshRoles(source);
        if(bulk)$("#ac-rights").hidden=true;
    }
    const teacherRows=()=>all("#ac-teachers tbody tr").map(tr=>({
        name:tr.querySelector("[data-name]").value.trim(),username:tr.querySelector("[data-login]").value.trim(),
        classes:Array.from(tr.querySelectorAll("[data-class]:checked"),el=>el.value)
    }));
    const started=row=>row.name||row.username||row.classes.length;
    function teacherEditor(rows=[]){
        if(!rows.length)rows=[{name:"",username:"",classes:[]}];
        const valid=data.options.classes;
        const ready=Object.keys(valid).length&&data.login.username&&data.login.password;
        const body=rows.map(({name,username,classes,error},i)=>{
            const extra=classes.filter(c=>!Object.hasOwn(valid,c));
            return `<tr><td>${i+1}</td>
                <td><input data-name maxlength="60" aria-label="第${i+1}行姓名" placeholder="姓名" value="${esc(name)}"></td>
                <td><details><summary>${esc(classes.join("、")||"请选择班级，可多选")}</summary>
                    ${[...extra,...Object.keys(valid)].map(key=>`<label><input type="checkbox" data-class value="${esc(key)}" ${classes.includes(key)?"checked":""}>${esc(Object.hasOwn(valid,key)?valid[key]:key+"（请取消无效班级）")}</label>`).join("")}
                </details></td>
                <td><input data-login maxlength="32" aria-label="第${i+1}行用户名" placeholder="按姓名生成" value="${esc(username)}"></td>
                <td class="ac-attn">${esc(error)}</td><td>${btn("teacher-remove","删除","ac-link",i)}</td></tr>`;
        }).join("");
        edit={kind:"teachers"};
        $("aside").classList.add("ac-wide");
        open("开通教师 · "+company,`<p>仅开通「班级教师」岗位，按所选班级授权。可稍后完善人事资料，已有员工请在「新建用户」中关联。</p>
          ${!ready?`<p class="ac-attn">${!Object.keys(valid).length?"请先维护本园当前有效的班级。":"未启用用户名密码登录，请使用「新建用户」。"}</p>`:""}
          <div class="ac-tools ac-import">${btn("teacher-template","下载 Excel 模板")}${btn("teacher-file","导入 Excel")}
            <input id="ac-teacher-file" type="file" hidden accept=".xlsx">
            ${btn("teacher-add","＋ 添加一行","","",rows.length>=50)}<small>${rows.length} / 50 人</small>
          </div>
          <details><summary>从表格粘贴</summary><small>按姓名、任教班级、用户名（选填）三列粘贴。一人一行，多班用顿号分隔。</small>
            <textarea id="ac-teacher-paste" rows="3" aria-label="粘贴教师名单"></textarea>${btn("teacher-paste","追加到名单")}</details>
          <div class="ac-scroll"><table id="ac-teachers"><thead><tr><th>#</th><th>姓名 *</th><th>任教班级 *</th><th>用户名</th><th>待核对</th><th></th></tr></thead>
          <tbody>${body}</tbody></table></div>`,
          btn("teacher-preview","检查并预览","ac-primary","",!ready));
    }
    function appendTeachers(lines){
        const rows=teacherRows().filter(started),before=rows.length;
        for(const line of lines){
            if(!line.some(x=>x.trim()))continue;
            if(line.length>3)throw Error("请按姓名、任教班级、用户名三列填写。");
            const [name,groups="",username=""]=line.map(x=>x.trim());
            if(name==="姓名"&&groups==="任教班级")continue;
            rows.push({name,username,classes:[...new Set(groups.split("、").map(x=>x.trim()).filter(Boolean))]});
        }
        if(before===rows.length)throw Error("请先填写需要开通的教师。");
        if(rows.length>50)throw Error("每次最多处理 50 人，原名单已保留。");
        teacherEditor(rows);
    }
    async function teacherFile(file){
        if(!file)return;
        if(!/\.xlsx$/i.test(file.name)||!file.size||file.size>512*1024)throw Error("请上传 512 KB 以内的 .xlsx 模板。");
        const content=await new Promise((resolve,reject)=>{
            const reader=new FileReader();
            reader.onerror=()=>reject(Error("文件读取失败，请重新选择。"));
            reader.onload=()=>resolve(reader.result.split(",")[1]);
            reader.readAsDataURL(file);
        });
        appendTeachers(await rpc("teacher_sheet",{content}));
    }
    async function teacherPreview(){
        const records=teacherRows().filter(started);
        if(!records.length)throw Error("请先填写教师姓名和任教班级。");
        const rows=await rpc("teacher_accounts",{records});
        if(JSON.stringify(records)!==JSON.stringify(teacherRows().filter(started)))throw Error("名单已修改，请重新检查。");
        const count=rows.filter(row=>!row.error).length;
        if(!count){teacherEditor(rows);throw Error("请先处理名单中的待核对项。");}
        edit={kind:"teacher-preview",rows};
        open("核对教师 · "+company,`<p>可开通 ${count} 人，待核对 ${rows.length-count} 人。仅为勾选人员开通班级教师账号，不发送邮件。</p>
          <div class="ac-scroll"><table><thead><tr><th><input type="checkbox" id="ac-check-teachers" checked aria-label="全选可开通教师"></th>
          <th>姓名</th><th>任教班级</th><th>用户名</th><th>检查结果</th></tr></thead><tbody>
          ${rows.map((row,i)=>`<tr><td><input type="checkbox" data-teacher="${i}" ${row.error?"disabled":"checked"} aria-label="选择${esc(row.name)}"></td>
            <td>${esc(row.name)}</td><td>${esc(row.classes.join("、"))}</td><td>${esc(row.username)}</td>
            <td class="${row.error?"ac-attn":"ac-ok"}">${esc(row.error||"可开通")}</td></tr>`).join("")}</tbody></table></div>`,
          `<label><input type="checkbox" id="ac-teachers-verified">已核实所选教师身份与班级</label>`+
          btn("teacher-edit","返回修改")+btn("teacher-create","确认开通 "+count+" 人","ac-primary","",true));
    }
    async function teacherCreate(){
        const selected=new Set(all("[data-teacher]:checked:not(:disabled)").map(el=>Number(el.dataset.teacher)));
        if(!selected.size||!$("#ac-teachers-verified").checked)throw Error("请核实所选教师身份与任教班级。");
        const records=edit.rows.filter((row,i)=>selected.has(i));
        const remaining=edit.rows.filter((row,i)=>!selected.has(i));
        const pane=$("aside");
        pane.inert=true;
        let results;
        try{results=await rpc("teacher_accounts",{records,confirmed:1});}
        finally{pane.inert=false;}
        changed=true;
        edit={kind:"teacher-delivery",rows:remaining,results};
        const ttl=results[0].seconds;
        open("已开通 "+results.length+" 名教师",`<p>请逐一核对本人身份并交付设置链接。链接在 ${esc(ttl%60?ttl+" 秒":ttl/60+" 分钟")}内有效，关闭后无法再次查看。</p>
            <div class="ac-scroll"><table><thead><tr><th>姓名</th><th>班级</th><th>用户名</th><th>一次性激活链接</th></tr></thead><tbody>
            ${results.map((row,i)=>`<tr><td>${esc(records[i].name)}</td><td>${esc(records[i].classes.join("、"))}</td><td>${esc(row.username)}</td>
            <td>${btn("teacher-link","复制链接","",i)}</td></tr>`).join("")}</tbody></table></div>`,
            (remaining.length?btn("teacher-edit","继续处理 "+remaining.length+" 人"):"")+btn("back","完成","ac-primary"));
    }
    async function teacherProfile(user){
        const profile=await rpc("teacher_profile",{user:user.name,version:user.version});
        const choices=Object.fromEntries(Object.entries(profile.candidates).map(([id,item])=>[id,id+" · "+(item.department||"未分配部门")]));
        const genders=Object.fromEntries(profile.genders.map(g=>[g,({Male:"男",Female:"女",Other:"其他"})[g]||g]));
        const found=Object.keys(choices).length>0;
        edit={kind:"teacher-profile",source:user,profile};
        open("教师补档 · "+company,`<h4>${esc(user.first_name)} · ${esc(user.username)}</h4>
          <p>${esc(user.classes.join("、"))}</p><small>补档仅关联本园员工，不更改登录方式、岗位或任教范围。</small>
          ${found?`<label>本园已有同名员工，请核实后关联 *
              <select id="ac-teacher-employee"><option value="">请选择</option>${opts(choices)}</select></label>`:`
            <label>本校部门 *<select id="ac-teacher-dept"><option value="">请选择</option>${opts(profile.departments)}</select></label>
            <label>性别 *<select id="ac-teacher-gender"><option value="">请选择</option>${opts(genders)}</select></label>
            <div class="ac-split"><label>出生日期 *<input id="ac-teacher-birth" type="date" max="${esc(profile.today)}"></label>
            <label>入职日期 *<input id="ac-teacher-joined" type="date" max="${esc(profile.today)}"></label></div>`}
          <label><input id="ac-profile-ok" type="checkbox">已核实本人身份及员工档案</label>`,
          btn("teacher-profile-save",found?"确认关联":"建档并关联","ac-primary"));
    }
    async function saveTeacherProfile(){
        const {source,profile}=edit;
        if(!$("#ac-profile-ok").checked)throw Error("请核实本人身份及员工档案。");
        const fields={confirmed:true},employee=$("#ac-teacher-employee");
        if(employee){
            if(!employee.value)throw Error("请选择本园在岗员工。");
            fields.employee=employee.value;fields.stamp=profile.candidates[employee.value].version;
        }else{
            for(const key of ["dept","gender","birth","joined"]){
                const el=$("#ac-teacher-"+key);
                if(!el.value||!el.checkValidity()){el.focus();throw Error("请填写完整、有效的入职资料。");}
                fields[key]=el.value;
            }
            if(fields.birth>=fields.joined)throw Error("出生日期需早于入职日期。");
        }
        await rpc("teacher_profile",{user:source.name,version:source.version,data:fields});
    }
    function importSheet(){
        open("批量导入",`<p>从表格复制数据，每行一个账号。按姓名、邮箱、手机、岗位、食堂、班级、仓库、用户名的顺序粘贴，列间用制表符分隔，多个值用「、」分隔。</p>
          <small>不含表头，每次最多 50 行，仅导入园内账号。用户名留空自动生成，兼容原七列。不会发邮件。无邮箱时，请在「管理」中签发设置链接。</small>
          <textarea aria-label="粘贴账号资料" id="ac-sheet" rows="7" placeholder="姓名   邮箱   手机   岗位   食堂   班级   仓库   用户名"></textarea>
          ${["sites","classes","warehouses"].map((key,i)=>`<details><summary>${["食堂","班级","仓库"][i]}可选值</summary>${esc(Object.values(data.options[key]).join("、"))}</details>`).join("")}`,
          btn("import-save","确认导入","ac-primary"));
    }
    function parseRows(){
        const parse=(ids,map)=>ids.split("、").map(s=>s.trim()).filter(Boolean).map(value=>{
            const found=Object.keys(map).filter(k=>map[k]===value||k===value);
            if(found.length!==1)throw Error("请核对导入值 "+value);
            return found[0];
        });
        return $("#ac-sheet").value.split(/\r?\n/).filter(s=>s.trim()).map(s=>{
            const fields=s.split("\t").map(x=>x.trim());
            if(fields.length<4||fields.length>8)throw Error("请核对导入列数");
            const [name,email,phone,ids,sites="",classes="",warehouses="",username=""]=fields;
            const chosenRoles=parse(ids,roles);
            if(chosenRoles.some(portal))throw Error("门户账号需单独关联档案");
            return {data:{name,email,phone,...(username?{username}:{}),roles:chosenRoles,sites:parse(sites,data.options.sites),
                classes:parse(classes,data.options.classes),warehouses:parse(warehouses,data.options.warehouses)}};
        });
    }
    async function save(){
        const party=identity(), s=edit.source;
        const selected=party?[party]:selectedValues("roles");
        if(party&&!$("#ac-party").value){
            const field=$("#ac-party");
            field.setAttribute("aria-invalid","true");
            field.focus();
            field.scrollIntoView({block:"nearest"});
            throw Error(party==="家长"?"请选择要关联的监护人档案。":"请选择要关联的供应商档案。");
        }
        if(!selected.length)throw Error("请至少选择一个岗位");
        if(edit.kind==="template"){
            return rpc("save_template",{title:$("#ac-title").value,role_set:selected,disabled:getLimits(),template:s.id||"",modified:s.modified||""});
        }
        if(edit.kind==="bulk"){
            const changes=data.users.filter(u=>chosen.has(u.name)).map(u=>({user:u.name,version:u.version,
              data:{name:u.first_name,phone:u.phone,sites:u.sites,warehouses:u.warehouses,classes:u.classes,
                roles:[...new Set([...u.roles,...selected])],disabled:u.disabled}}));
            return rpc("batch",{changes});
        }
        const payload={name:$("#ac-name").value,phone:$("#ac-phone").value,roles:selected};
        if(!payload.name.trim()){
            $("#ac-name").focus();
            throw Error("请填写姓名。");
        }
        if(!party)Object.assign(payload,{disabled:getLimits(),template:$("#ac-template").value,
            sites:selectedValues("sites"),classes:selectedValues("classes"),warehouses:selectedValues("warehouses")});
        let username=$("#ac-username").value.trim();
        if(!edit.manual&&!username&&payload.name.trim()){
            username=(await rpc("preview",{name:payload.name})).username;
            if(edit.manual||identity()!==party||$("#ac-name").value!==payload.name)throw Error("账号资料已变化，请核对后重新保存。");
            $("#ac-username").value=username;
        }
        if(!username)throw Error("请填写用户名");
        payload.username=username;
        if(s.name&&s.username&&username!==s.username&&!window.confirm("修改后请通知本人使用新用户名 "+username+" 登录。是否继续？"))return null;
        if(!s.name){
            payload.email=$("#ac-email").value.trim();
            if(party)payload.association=$("#ac-party").value;
            else payload.employee=$("#ac-employee")?.value||"";
            const delivery=$("#ac-delivery").value;
            if(delivery==="mail"){
                if(!payload.email)throw Error("发送激活邮件需要填写真实邮箱");
                if(!window.confirm("确认向 "+payload.email+" 发送激活邮件？"))return null;
            }
            return rpc("create_account",{data:payload,delivery});
        }
        return rpc("save_account",{data:payload,user:s.name||"",version:s.version||""});
    }
    async function draw(key){
        current=key;back();
        $("nav").innerHTML=Object.entries(tabs).map(([k,t])=>btn("tab",t,k===key?"ac-selected":"",k)).join("");
        if(key==="review"){box.close();review();return;}
        if(key==="history")return history();
        if(key==="positions")return positions();
        if(key==="handover")return handover();
        users();
    }
    async function reload(){
        data=await rpc("workspace",{},"GET");
        roles=Object.fromEntries(data.roles.map(r=>[r.id,r.label]));
        const teachers=!current&&view==="teachers";
        chosen.clear();await draw(teachers?"users":current||view);
        if(teachers)teacherEditor();
    }
    box.addEventListener("input",e=>{
        if(e.target.id==="ac-name"&&!edit.manual)suggest(false);
        if(e.target.id==="ac-username")suggest(true);
        if(e.target.id==="ac-search"){search=e.target.value.toLowerCase().trim();table();}
    });
    box.addEventListener("change",e=>{
        const el=e.target;
        if(edit?.kind==="teacher-profile"&&el.id!=="ac-profile-ok")$("#ac-profile-ok").checked=false;
        if(el.id==="ac-teacher-file"){
            const file=el.files?.[0];
            el.value="";
            return guard(()=>teacherFile(file));
        }
        if(el.hasAttribute("data-class")){
            const area=el.closest("details");
            area.querySelector("summary").textContent=Array.from(area.querySelectorAll(":checked"),x=>x.value).join("、")||"请选择班级，可多选";
        }
        if(el.hasAttribute("data-teacher")||el.id==="ac-check-teachers"||el.id==="ac-teachers-verified"){
            const valid=all("[data-teacher]:not(:disabled)");
            if(el.id==="ac-check-teachers")valid.forEach(item=>item.checked=el.checked);
            const count=valid.filter(x=>x.checked).length;
            $("#ac-check-teachers").checked=count===valid.length;
            $("#ac-check-teachers").indeterminate=count>0&&count<valid.length;
            const verify=$("#ac-teachers-verified");
            if(el!==verify)verify.checked=false;
            const confirm=$('[data-move="teacher-create"]');
            confirm.textContent="确认开通 "+count+" 人";
            confirm.disabled=!count||!verify.checked;
            return;
        }
        if(el.id==="ac-username"&&el.value!==edit.source.username)el.value=el.value.trim().toLowerCase();
        if(el.name==="ac-kind")chooseIdentity(el.value);
        if(el.id==="ac-party"){el.removeAttribute("aria-invalid");message();}
        if(el.id==="ac-employee")guard(()=>employeeContact(el));
        if(el.id==="ac-delivery")$("#ac-delivery-note").textContent={
            setup:"保存后复制链接，核对身份后交给本人。系统不会发送邮件。",
            password:"生成 24 位随机密码，无需首次改密。请当面交付并提醒本人及时修改。",
            mail:"确认后发送邮件，由本人设置密码。"
        }[el.value];
        if(el.id==="ac-roles"){role=el.value;table();}
        if(el.hasAttribute("data-user")){
            if(el.checked)chosen.add(el.dataset.user);else chosen.delete(el.dataset.user);
            table();
        }
        if(el.hasAttribute("data-all")){
            data.users.filter(u=>available(u)&&visible(u)).forEach(u=>el.checked?chosen.add(u.name):chosen.delete(u.name));
            table();
        }
        if(el.dataset.group==="roles"){
            if($("#ac-template"))$("#ac-template").value="";
            refreshRoles();
        }
        if(el.hasAttribute("data-restrict")&&$("#ac-template"))$("#ac-template").value="";
        if(el.id==="ac-template"){
            const t=data.templates.find(t=>t.id===el.value);if(!t)return;
            all('[data-group="roles"]').forEach(x=>x.checked=t.roles.includes(x.value));
            refreshRoles();$("#ac-rights").innerHTML=rights(t.roles,t.disabled);
        }
    });
    box.addEventListener("click",e=>guard(async()=>{
        const b=e.target.closest("button[data-move]");
        if(!b)return;
        const {move,value}=b.dataset;
        const u=data?.users.find(u=>u.name===value),template=data?.templates.find(t=>t.id===value);
        switch(move){
            case "close": return box.close();
            case "tab": return draw(value);
            case "back": return dismiss();
            case "suggest": return suggest(false);
            case "copy-secret":
                try{
                    await navigator.clipboard.writeText($("#ac-secret").value);
                    $("#ac-copy-status").textContent="已复制，请仅交给本人。";
                }catch{
                    $("#ac-secret").select();
                    $("#ac-copy-status").textContent="请手动复制已选内容。";
                }
                return;
            case "filter": status=value;return users();
            case "prev": offset=Math.max(0,offset-30);return history();
            case "next": offset+=30;return history();
            case "provision": return frappe.tjyOpenProvisioning(company,{refresh:()=>{changed=true;return reload();}});
            case "new": return editor("new");
            case "teachers": return teacherEditor();
            case "teacher-profile": return teacherProfile(u);
            case "teacher-profile-save": await saveTeacherProfile();break;
            case "teacher-file": return $("#ac-teacher-file").click();
            case "teacher-template":{
                const link=document.createElement("a");
                link.href="data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,"+await rpc("teacher_sheet");
                link.download="教师开通模板.xlsx";link.click();return;
            }
            case "teacher-paste": return appendTeachers($("#ac-teacher-paste").value.split(/\r?\n/).map(line=>line.split("\t")));
            case "teacher-add":{
                const rows=teacherRows();
                rows.push({name:"",username:"",classes:[]});
                teacherEditor(rows);all("[data-name]").at(-1).focus();return;
            }
            case "teacher-remove": return teacherEditor(teacherRows().filter((_,i)=>i!==Number(value)));
            case "teacher-preview": return teacherPreview();
            case "teacher-edit": return teacherEditor(edit.rows);
            case "teacher-create": return teacherCreate();
            case "teacher-link":{
                const path=location.origin+edit.results[Number(value)].path;
                try{await navigator.clipboard.writeText(path);b.textContent="已复制";}catch{
                    const input=document.createElement("input");
                    input.readOnly=true;input.value=path;input.setAttribute("aria-label","一次性链接，请手动复制");
                    b.replaceWith(input);input.select();
                }
                return;
            }
            case "edit": return editor("edit",u);
            case "bulk": return editor("bulk");
            case "import": return importSheet();
            case "preset": return editor("template",template);
            case "copy": return editor("template",{roles:template.roles,disabled:template.disabled,title:template.title+" 副本"});
            case "base": return editor("template",{roles:[value]});
            case "restore":
                if($("#ac-template"))$("#ac-template").value="";
                $("#ac-rights").innerHTML=rights(selectedValues("roles"));return;
            case "activate":
                if(!window.confirm((u.enabled?"停用":"启用")+"账号 "+account(u.name)+"？"))return;
                await rpc("set_active",{user:u.name,version:u.version,enabled:u.enabled?0:1});break;
            case "reset":
                if(!u.email){
                    if(!window.confirm("请先核对 "+account(u.name)+" 本人身份。签发后原设置链接立即失效，确认继续？"))return;
                    return showDelivery(await rpc("setup_link",{user:u.name,version:u.version}),"已签发设置链接");
                }
                if(!window.confirm("向 "+u.email+" 发送密码重置邮件？"))return;
                await rpc("send_reset",{user:u.name,version:u.version});back();message("已提交密码重置请求，请核对邮件送达情况。");return;
            case "draft":{
                const {user,doctype,name,modified}=data.drafts[Number(value)],successor=$("#ac-draft-"+value).value;
                if(!successor)throw Error("请选择草稿接替人");
                if(!window.confirm("将 "+name+" 的办理待办转交给 "+account(successor)+"？"))return;
                await rpc("transfer_draft",{user,doctype,name,modified,successor});break;
            }
            case "transfer":{
                const t=data.checks[Number(value)], successor=$("#ac-to-"+value).value;
                if(!successor)throw Error("请先选择接替人");
                if(!window.confirm("把未完成的「"+t.kind+"」任务转交给 "+account(successor)+"？"))return;
                const result=await rpc("transfer",{user:t.user,project:t.project,kind:t.kind,successor,modified:t.modified});
                changed=true;await reload();message(`已转交 ${result.changed[t.kind]} 项，保留 ${result.preserved[t.kind]} 项`);return;
            }
            case "save":{
                const result=await save();
                if(result===null)return;
                if(result?.delivery==="password"||result?.delivery==="setup")return showDelivery(result,"账号已创建");
                break;
            }
            case "import-save": await rpc("batch",{changes:parseRows()});break;
            default:return;
        }
        changed=true;await reload();message("已保存，账号与岗位列表已更新。");
    }));
    box.addEventListener("cancel",e=>{if(busy||!$("aside").hidden){e.preventDefault();if(!busy)guard(dismiss);}});
    box.onclose=()=>{box.remove();if(changed)refresh?.();};
    $("main").textContent="正在读取本园用户和岗位…";
    await guard(reload);
};
