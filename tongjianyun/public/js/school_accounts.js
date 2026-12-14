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
        method:"tongjianyun."+ (method==="save_template"?"account_policy":"school_accounts")+"."+method,
        args:{company,...args},type, silent:true
    })).message;
    if(document.querySelector(".tjy-acct[open]"))return;
    box.className="tjy-acct";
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
    const roleName=id=>roles[id]||id;
    const selectedValues=key=>all(`input[data-group="${key}"]:checked`).map(el=>el.value);
    const guard=async fn=>{
        if(busy)return;
        busy=true;box.setAttribute("aria-busy","true");message();
        try{await fn();}
        catch(e){
            let msg=e?.message;
            try{msg=JSON.parse(JSON.parse(e._server_messages)[0]).message;}catch{}
            message(msg&&!msg.includes("Traceback")?msg:"操作未完成，请核对权限和输入后重试。",true);
        }finally{busy=false;box.removeAttribute("aria-busy");}
    };
    const scopeLabel=u=>[...u.classes,...u.sites.map(v=>data.options.sites[v]||v),...u.warehouses].join("、")||
        (u.portal?"门户关联":"本园");
    const warning=u=>Boolean(u.enabled&&(u.conflicts.length||u.departed||!u.roles.length||
        (u.roles.includes("班级教师")&&!u.classes.length)||(u.roles.includes("库存主管")&&!u.warehouses.length)));
    const available=u=>u.enabled&&!u.portal&&!u.locked&&!u.departed;
    const visible=u=>(!role||u.roles.includes(role))&&(!search||[u.full_name,u.phone,u.name].join(" ").toLowerCase().includes(search))&&
        (!status||(status==="gap"&&warning(u))||(status==="active"&&u.enabled)||(status==="off"&&!u.enabled));
    function table(){
        const list=data.users.filter(visible);
        const chooseable=list.filter(available);
        const rows=list.map(u=>`<tr>
          <td><input type="checkbox" aria-label="选择${esc(u.full_name)}" data-user="${esc(u.name)}" ${chosen.has(u.name)?"checked":""} ${available(u)?"":"disabled"}></td>
          <td><strong>${esc(u.full_name)}</strong><small>${esc(u.name)} ${esc(u.phone)}</small></td>
          <td>${u.roles.map(r=>`<em>${esc(roleName(r))}</em>`).join("")||"待分配"}</td>
          <td>${esc(scopeLabel(u))}</td><td><span class="${!u.enabled?"":warning(u)?"ac-attn":"ac-ok"}">${!u.enabled?"已停用":u.departed?"待交接":warning(u)?"待完善":"已启用"}</span></td>
          <td>${btn("edit",u.locked?"查看":"管理","ac-link",u.name)}</td></tr>`).join("");
        $("#ac-list").innerHTML=`<table><thead><tr><th><input type="checkbox" aria-label="全选可操作账号" data-all ${chooseable.length&&chooseable.every(u=>chosen.has(u.name))?"checked":""}></th>
          <th>姓名 / 账号</th><th>岗位</th><th>数据范围</th><th>状态</th><th>操作</th></tr></thead>
          <tbody>${rows}</tbody></table>${rows?"":'<p>没有符合条件的单园账号</p>'}`;
        $("#ac-total").textContent=`共 ${list.length} 人，已选 ${chosen.size} 人`;
        $('[data-move="bulk"]').disabled=!chosen.size;
    }
    function users(){
        const list=data.users;
        const counts=[["","全部用户",list.length],["active","已启用",list.filter(u=>u.enabled).length],
            ["gap","待完善",list.filter(warning).length],["off","已停用",list.filter(u=>!u.enabled).length]];
        const filterMap=Object.fromEntries([...new Set(list.flatMap(u=>u.roles))].map(k=>[k,roleName(k)]));
        $("main").innerHTML=`<div class="ac-top"><h2>用户管理</h2>${btn("import","批量导入")}${btn("new","＋ 新建用户","ac-primary")}</div>
          <div class="ac-counts">${counts.map(([k,t,n])=>btn("filter",t+"   "+n,status===k?"ac-selected":"",k)).join("")}</div>
          <div class="ac-tools"><input type="search" id="ac-search" aria-label="搜索账号" placeholder="搜索姓名、手机或登录邮箱" value="${esc(search)}">
          <select aria-label="岗位筛选" id="ac-roles"><option value="">全部岗位</option>${opts(filterMap,role)}</select>
          <span id="ac-total"></span>${btn("bulk","批量增加岗位")}</div>
          <div id="ac-list" class="ac-scroll"></div><small>只列本园单园账号。自己、园长、管理员及带其他系统权限的账号仅供查看。</small>`;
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
            <td><select id="ac-to-${i}" aria-label="选择接替人"><option value="">请选择接替人</option>${opts(Object.fromEntries(t.candidates.map(id=>[id,data.users.find(u=>u.name===id)?.full_name+" · "+id])))}</select></td>
            <td>${t.separate?btn("transfer","转交","ac-link",i):"请核对学期项目"}</td></tr>`).join("")}</tbody></table>
            ${data.checks.length?"":"<p>暂无需要核对的周任务</p>"}</div>
            <h3>采购、配送与验收草稿</h3><small>转交后为接替人建立待办，保留制单人和原始审核记录。提交前会核对其单据权限。</small>
            <div class="ac-scroll"><table><thead><tr><th>原办理人</th><th>类型</th><th>单据</th><th>接替人</th><th>操作</th></tr></thead><tbody>
            ${data.drafts.map((d,i)=>`<tr><td>${esc(d.user)}</td><td>${esc(d.title)}</td><td>${esc(d.name)}</td>
              <td><select aria-label="草稿接替人" id="ac-draft-${i}"><option value="">请选择接替人</option>
              ${opts(Object.fromEntries(data.users.filter(u=>u.name!==d.user&&u.enabled&&!u.departed&&!u.portal&&
                u.roles.some(r=>data.matrix[d.doctype]?.grants[r]?.includes("write"))).map(u=>[u.name,u.full_name+" · "+u.name])))}</select></td>
              <td>${btn("draft","转交","ac-link",i)}</td></tr>`).join("")}</tbody></table>
              ${data.drafts.length?"":"<p>暂无需要转交的草稿</p>"}</div>`;
    }
    async function history(){
        const rows=await rpc("history",{start:offset},"GET");
        $("main").innerHTML=`<div class="ac-top"><h2>操作日志</h2>${btn("prev","上一页","","",!offset)}${btn("next","下一页","","",rows.length<30)}</div>
        <div class="ac-scroll"><table><thead><tr><th>时间</th><th>操作人</th><th>对象</th><th>操作</th><th>变更内容</th></tr></thead><tbody>
        ${rows.map(d=>`<tr><td>${esc(d.creation.slice(0,16))}</td><td>${esc(d.actor)}</td><td>${esc(d.target_account)}</td><td>${esc(d.operation)}</td><td>${esc(d.summary)}</td></tr>`).join("")}</tbody></table>${rows.length?"":"<p>暂无管理操作</p>"}</div>`;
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
        $(".ac-edit input:not([disabled])")?.focus();
    }
    function back(){
        $("aside").hidden=true;$("aside").innerHTML="";$("main").inert=false;$("nav").inert=false;edit=null;message();
    }
    function renderScopes(selected,values){
        const party=selected.find(portal);
        $("#ac-scopes").innerHTML=party?
          `<h4>${party==="家长"?"关联监护人":"关联供应商"} *</h4><select id="ac-party"><option value="">请选择本园档案</option>${opts(data.parties[party])}</select>`:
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
    function editor(kind,source={}){
        const preset=kind==="template", bulk=kind==="bulk", user=source.name;
        edit={kind,source};
        const disabled=source.locked||source.portal||source.departed||user&&!source.enabled;
        const rowRoles=Object.fromEntries(data.roles.filter(r=>!portal(r.id)||kind==="new").map(r=>[r.id,r.label]));
        const text=(id,title,value="",type="text")=>`<label>${title}<input type="${type}" id="ac-${id}" value="${esc(value)}"></label>`;
        const buttons=user&&!source.locked?btn("activate",source.enabled?"停用账号":"启用账号","",user)+
            (source.enabled&&!source.departed?btn("reset","重置密码","",user):""):"";
        if(disabled){
            open(source.full_name,`<p>${esc(user)}</p><p>${esc(source.roles.map(roleName).join("、"))} · ${esc(scopeLabel(source))}</p>
              <p>${source.locked?"受保护账号，请由系统管理员办理。":source.portal?"门户档案由系统管理员核对。":"停用或离职账号，请先交接未完工作。"}</p>
              ${rights(source.roles,source.disabled,true)}`,buttons||btn("back","关闭"));return;
        }
        const templateOptions=Object.fromEntries(data.templates.map(t=>[t.id,t.title]));
        open(preset?"岗位模板":bulk?"批量增加岗位":user?"管理用户":"新建用户",`
          ${preset?text("title","本园模板名称 *",source.title):bulk?`<p>将为选定的 ${chosen.size} 人增加岗位，保留现有权限与范围。范围缺失或兼岗冲突时整批取消。</p>`:`
            <h4>基本信息</h4><p>${esc(company)}</p>
            ${user?`<p>${esc(user)}</p>`:text("email","登录邮箱 *","","email")}
            <div class="ac-split">${text("name","姓名 *",source.first_name)}${text("phone","手机号码",source.phone,"tel")}</div>
            ${user?"":`<label>关联在岗员工（可选）<select id="ac-employee"><option value="">暂不关联</option>${opts(data.options.employees)}</select></label>`}
            <label>套用岗位模板<select id="ac-template"><option value="">手动配置</option>${opts(templateOptions,source.template)}</select></label>`}
          <h4>岗位分配 *</h4>${checks("roles",rowRoles,source.roles)}
          <small>管理员与园长由系统管理员授权。供应商和家长使用独立网站账号。</small>
          ${!preset&&!bulk?'<h4>数据范围</h4><small>带星号的范围必选。其余留空时沿用岗位在本园的可见范围。</small><div id="ac-scopes"></div>':""}
          <div id="ac-rights"></div>
          ${!bulk?btn("restore","恢复标准岗位权限","ac-link"):""}
          ${kind==="new"?"<p>创建后不会自动发送邀请。如需设置密码，请保存后单独发起重置。</p>":""}`,
          buttons+btn("save",preset?"保存模板":bulk?"确认增加岗位":user?"保存修改":"保存并启用","ac-primary"));
        refreshRoles(source);
        if(bulk)$("#ac-rights").hidden=true;
    }
    function importSheet(){
        open("批量导入",`<p>从表格复制数据，每行一个账号。按姓名、登录邮箱、手机、岗位、食堂、班级、仓库的顺序粘贴，列间用制表符分隔，多个值用「、」分隔。</p>
          <small>不含表头，每次最多 50 行，仅导入园内账号。不自动发送邮件。</small>
          <textarea aria-label="粘贴账号资料" id="ac-sheet" rows="7" placeholder="姓名   登录邮箱   手机   岗位   食堂   班级   仓库"></textarea>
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
            if(fields.length<4||fields.length>7)throw Error("请核对导入列数");
            const [name,email,phone,ids,sites="",classes="",warehouses=""]=fields;
            const chosenRoles=parse(ids,roles);
            if(chosenRoles.some(portal))throw Error("门户账号需单独关联档案");
            return {data:{name,email,phone,roles:chosenRoles,sites:parse(sites,data.options.sites),
                classes:parse(classes,data.options.classes),warehouses:parse(warehouses,data.options.warehouses)}};
        });
    }
    async function save(){
        const selected=selectedValues("roles"), s=edit.source;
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
        const payload={name:$("#ac-name").value,phone:$("#ac-phone").value,roles:selected,
            disabled:getLimits(),template:$("#ac-template").value,
            sites:selectedValues("sites"),classes:selectedValues("classes"),warehouses:selectedValues("warehouses")};
        if(!s.name)Object.assign(payload,{email:$("#ac-email").value.trim(),employee:$("#ac-employee").value,association:$("#ac-party")?.value});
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
        chosen.clear();await draw(current||view);
    }
    box.addEventListener("input",e=>{
        if(e.target.id==="ac-search"){search=e.target.value.toLowerCase().trim();table();}
    });
    box.addEventListener("change",e=>{
        const el=e.target;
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
            if(el.checked)all('[data-group="roles"]').forEach(x=>{if(x!==el&&(portal(x.value)||portal(el.value)))x.checked=false;});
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
            case "back": return back();
            case "filter": status=value;return users();
            case "prev": offset=Math.max(0,offset-30);return history();
            case "next": offset+=30;return history();
            case "new": return editor("new");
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
                if(!window.confirm((u.enabled?"停用":"启用")+"账号 "+u.name+"？"))return;
                await rpc("set_active",{user:u.name,version:u.version,enabled:u.enabled?0:1});break;
            case "reset":
                if(!window.confirm("向 "+u.name+" 发送密码重置邮件？"))return;
                await rpc("send_reset",{user:u.name,version:u.version});back();message("已提交密码重置请求，请核对邮件送达情况。");return;
            case "draft":{
                const {user,doctype,name,modified}=data.drafts[Number(value)],successor=$("#ac-draft-"+value).value;
                if(!successor)throw Error("请选择草稿接替人");
                if(!window.confirm("将 "+name+" 的办理待办转交给 "+successor+"？"))return;
                await rpc("transfer_draft",{user,doctype,name,modified,successor});break;
            }
            case "transfer":{
                const t=data.checks[Number(value)], successor=$("#ac-to-"+value).value;
                if(!successor)throw Error("请先选择接替人");
                if(!window.confirm("把未完成的「"+t.kind+"」任务转交给 "+successor+"？"))return;
                const result=await rpc("transfer",{user:t.user,project:t.project,kind:t.kind,successor,modified:t.modified});
                changed=true;await reload();message(`已转交 ${result.changed[t.kind]} 项，保留 ${result.preserved[t.kind]} 项`);return;
            }
            case "save": await save();break;
            case "import-save": await rpc("batch",{changes:parseRows()});break;
            default:return;
        }
        changed=true;await reload();message("已保存，账号与岗位列表已更新。");
    }));
    box.addEventListener("cancel",e=>{if(busy||!$("aside").hidden){e.preventDefault();if(!busy)back();}});
    box.onclose=()=>{box.remove();if(changed)refresh();};
    $("main").textContent="正在读取本园用户和岗位…";
    await guard(reload);
};
