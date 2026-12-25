(() => {
    "use strict";
    const states = {all:"全部人员",pending:"待开通",review:"待核对",active:"已开通",skip:"无需账号"};
    const labels = {create:"开通",link:"关联已有账号",bind:"确认档案关联",bound:"已关联",skip:"恢复",review:"核对"};
    const editActions = ["create","link","bind"];
    const esc = v => frappe.utils.escape_html(String(v ?? ""));
    const button = (op,label,key="",kind="",off=false) =>
        `<button type="button" data-op="${op}" data-key="${esc(key)}" class="${kind}" ${off?"disabled":""}>${esc(label)}</button>`;
    const options = (values,current,blank="请选择") => (blank?`<option value="">${esc(blank)}</option>`:"")
        + Object.entries(values).map(([k,v])=>`<option value="${esc(k)}" ${current===k?"selected":""}>${esc(v)}</option>`).join("");
    const field = (k,label,control) => `<label>${esc(label)}${control}</label>`;
    const select = (k,values,v,blank) => `<select data-field="${k}">${options(values,v,blank)}</select>`;
    const distinct = a => [...new Set(a)];
    const scopeKeys = ["sites","classes","warehouses"];
    const scopeLabels = {sites:"食堂",classes:"班级",warehouses:"仓库"};
    function scopes(data, role) {
        return scopeKeys.filter(k=>k==="sites"?data.site_roles.includes(role):
            k==="classes"?role===data.teacher:role===data.stock);
    }
    function filtered(rows,status,query,unit,department,units) {
        const inBranch = id => {
            const seen = new Set();
            while(id && !seen.has(id)) {
                if(id===unit)return true;
                seen.add(id);
                id=units[id]?.parent;
            }
            return false;
        };
        return rows.filter(r=>(status==="all"||r.state===status) && (!unit||r.units.some(inBranch))
            && (!department||r.depts.includes(department))
            && (!query||[r.name,r.title,r.username,...r.units.map(k=>units[k]?.name)].join(" ").toLowerCase().includes(query)));
    }
    function draft(data,r) {
        const row={key:r.key,action:r.action,employee:r.employee,version:r.version,username:r.username,
            role:r.role,dept:r.dept,confirmed:false,user:r.choices.length===1?r.choices[0]:""};
        for(const k of scopeKeys)row[k]=scopes(data,row.role).includes(k) && Object.keys(data[k]).length===1?Object.keys(data[k]):[];
        if(row.role===data.teacher && r.class_hints?.length)row.classes=r.class_hints.filter(k=>Object.hasOwn(data.classes,k));
        return row;
    }
    function request(data,row) {
        const payload={key:row.key,action:row.action,employee:row.employee,version:row.version,confirmed:row.confirmed};
        if(!row.employee)Object.assign(payload,{birth:row.birth,joined:row.joined,gender:row.gender,dept:row.dept});
        if(row.action==="link")Object.assign(payload,{user:row.user,user_version:data.members[row.user]?.version});
        if(row.action==="create"){
            Object.assign(payload,{username:row.username,role:row.role,email:row.email});
            for(const k of scopes(data,row.role))payload[k]=row[k];
        }
        return payload;
    }
    function fillProfiles(text,drafts,rows,data){
        const lines=text.trim().split(/\r?\n/).filter(l=>l.trim()).map(l=>l.split("\t").map(v=>v.trim()));
        const used=new Set(), skipped=[];
        const date=s=>{
            const match=/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/.exec(s);
            if(!match)return "";
            const iso=match[1]+"-"+match[2].padStart(2,"0")+"-"+match[3].padStart(2,"0");
            const time=Date.parse(iso);
            return Number.isFinite(time)&&new Date(time).toISOString().slice(0,10)===iso?iso:"";
        };
        lines.forEach((line,i)=>{
            const [name,sex,birthTime,joinTime,deptName]=line;
            if(i===0 && name==="姓名")return;
            const d=drafts.find(x=>rows.get(x.key).name===name);
            const depts=Object.keys(data.departments).filter(k=>k===deptName || data.departments[k]===deptName);
            const gender=({男:"Male",女:"Female",其他:"Other"})[sex]||sex;
            const birth=date(birthTime), joined=date(joinTime);
            if(line.length!==5 || !d || d.employee || rows.get(d.key).duplicate || used.has(name) ||
               lines.filter(l=>l[0]===name).length!==1 || depts.length!==1 || !data.genders.includes(gender) ||
               !birth || !joined || birth>=joined || joined>data.today ||
               (d.dept && d.dept!==depts[0]) || d.gender || d.birth || d.joined) {
                skipped.push(i+1);return;
            }
            Object.assign(d,{gender,birth,joined,dept:depts[0],confirmed:false});
            used.add(name);
        });
        return {filled:used.size,skipped};
    }
    if(typeof module!=="undefined" && module.exports)module.exports={filtered,draft,request,scopes,fillProfiles};
    frappe.tjyProvisionPeople = async (company,{department="",batch="",refresh}={}) => {
        if(document.querySelector("dialog.tjy-open[open]"))return;
        const box=document.createElement("dialog");
        box.className="tjy-open";
        box.setAttribute("aria-label","人员快速开通");
        box.innerHTML=`<header><strong>人员快速开通</strong><span>${esc(company)}</span><small></small>${button("close","关闭")}</header>
            <div role="status" aria-live="polite"></div><main></main><footer></footer>`;
        document.body.append(box);
        box.showModal();
        const $=q=>box.querySelector(q), main=$("main"), foot=$("footer");
        let data, rows, units, busy=false, changed=false, step="list", status="all", query="", unit="", picked=new Set();
        let drafts=[], ready=[], errors={}, delivery="setup", applied=[], ruleDept="", page=0;
        const PAGE=30;
        const notice=(text="")=>{$('[role="status"]').textContent=text;};
        const rpc=async (method,args={})=>(await frappe.call({
            method:"tongjianyun.tongjianyun_integrations.provisioning."+method, type:"POST", silent:true,
            args:{company,...(method==="workspace"?{}:{revision:data.revision}),...args},
        })).message;
        async function run(fn) {
            if(busy)return;
            busy=true;
            notice();
            box.setAttribute("aria-busy","true");
            main.inert=true;foot.inert=true;
            try {await fn();}
            catch(e){
                let reason="";
                try {reason=JSON.parse(JSON.parse(e._server_messages)[0]).message;} catch {}
                notice(reason || "操作未完成，请核对权限、通讯录及连接。提交后如遇中断，请刷新确认结果。");
                if(!data)foot.innerHTML=button("reload","重新加载");
            } finally {busy=false;main.inert=false;foot.inert=false;box.removeAttribute("aria-busy");}
        }
        const unitNames=r=>r.units.map(k=>units[k]?.name).filter(Boolean).join("、");
        const roster=()=>batch?data.people.filter(r=>r.class_hints?.includes(batch)):data.people;
        const current=()=>filtered(roster(),status,query,unit,department,units);
        const editable=r=>editActions.includes(r.action);
        const visible=()=>current().slice(page*PAGE,(page+1)*PAGE);
        const counter=(key)=>key==="all"?roster().length:roster().filter(r=>r.state===key).length;
        const tabs=()=>Object.entries(states).map(([k,v])=>button("status",v+" "+counter(k),k,k===status?"selected":"")).join("");
        const check=(name,op,k,checked)=>`<input type="checkbox" data-op="${op}" data-key="${esc(k)}" aria-label="${esc(name)}" ${checked?"checked":""}>`;
        const info=r=>`<b>${esc(r.name)}</b><small>${esc(r.title||"未填职务")}</small>`;
        function table(){
            const list=current(), selected=visible().filter(editable), all=selected.length&&selected.every(r=>picked.has(r.key));
            $(".qp-grid").innerHTML=`<table><thead><tr><th>${check("选择本页可办理人员","all","",all)}</th>
                <th>姓名 / 职务</th><th>钉钉部门</th><th>登录用户名</th><th>岗位</th><th>状态与提示</th><th>操作</th></tr></thead>
                <tbody>${visible().map(r=>`<tr class="${picked.has(r.key)?"picked":""}">
                <td>${editable(r)?check("选择"+r.name,"pick",r.key,picked.has(r.key)):""}</td>
                <td>${info(r)}</td><td>${esc(unitNames(r)||"—")}</td><td>${esc(r.username||"—")}</td>
                <td>${r.roles.length?esc(r.roles.map(k=>data.roles[k]||k).join("、")):r.action==="create"?esc(data.roles[r.role]||"—")+`<small>${esc(r.hint)}</small>`:"—"}</td>
                <td><span class="qp-state ${r.state}">${states[r.state]}</span><small>${esc(r.reason)}</small></td>
                <td>${editable(r)?button("one",labels[r.action],r.key,"link",data.busy):
                    r.action==="skip"?button("restore","恢复",r.key,"link",data.busy):
                    r.state==="review"?button("help","核对",r.key,"link"):"—"}</td></tr>`).join("")}</tbody></table>
                ${!list.length?'<p class="qp-empty">本范围暂无人员，可切换部门或清除筛选。</p>':""}`;
            foot.innerHTML=`<span>共 ${list.length} 人　已选 ${picked.size} 人</span>${button("prev","上一页","","",!page)}
                ${page+1} / ${Math.max(1,Math.ceil(list.length/PAGE))} ${button("next","下一页","","",(page+1)*PAGE>=list.length)}
                ${button("skip","无需账号","","",!picked.size||data.busy)}
                ${button("batch","批量开通 / 关联","","primary",!picked.size||data.busy)}`;
        }
        function list(){
            step="list";
            applied=[];
            drafts=[];
            ready=[];
            main.innerHTML=`<div class="qp-tools"><nav>${tabs()}</nav>
                ${button("rules","部门岗位规则","","",data.busy)}${button("reload","刷新")}</div>
                <div class="qp-body"><aside><strong>钉钉组织架构</strong>${button("unit","全部部门","",!unit&&!department?"selected":"")}
                ${data.units.map(d=>`<div style="padding-left:${Math.min(4,Number(d.depth)||0)*10}px">
                    ${button("unit",d.name+" ("+d.count+")",String(d.id),unit===String(d.id)?"selected":"")}</div>`).join("")}</aside>
                <section><div class="qp-filter"><input type="search" placeholder="搜索姓名、部门、职务或用户名" aria-label="搜索人员" value="${esc(query)}">
                ${batch?button("unit","任教班级 · "+batch+" ×"):""}
                ${department?button("unit","本校部门 · "+(data.departments[department]||department)+" ×"):""}
                <small>${data.busy?"正在同步，请稍后刷新。":"岗位仅供参考，确认后才会开通。每批最多 50 人。"}</small></div>
                <div class="qp-grid"></div></section></div>`;
            table();
        }
        async function load(){
            const d=await rpc("workspace");
            data=d;
            picked.clear();
            step="list";
            page=0;
            $("header small").textContent=d.synced?"钉钉来源 · "+(d.source||"本校")+"　同步于 "+d.synced_at:"";
            if(!d.synced) {
                main.innerHTML='<div class="qp-empty"><h3>本校尚无钉钉通讯录</h3><p>请在第三方集成中心核对学校和应用后，手动同步组织与人员。</p></div>';
                foot.innerHTML=button("reload","重新读取")+button("close","返回","","primary");
                return;
            }
            rows=new Map(d.people.map(r=>[r.key,r]));
            units=Object.fromEntries(d.units.map(k=>[k.id,k]));
            if(!units[unit])unit="";
            list();
        }
        function rules(){
            step="rules";
            const branches=Object.fromEntries(data.units.filter(d=>Number(d.depth)>0).map(d=>[d.id,d.name]));
            main.innerHTML=`<div class="qp-sheet"><h3>部门岗位规则</h3>
                <p>只影响后续开通建议。已有账号的岗位及权限保持不变。</p>
                <div class="qp-fields">${field("unit","钉钉子部门",select("unit",branches,ruleDept))}
                ${field("role","建议岗位",select("rule",data.roles,data.rules[ruleDept],"取消建议"))}</div>
                <table><thead><tr><th>部门</th><th>建议岗位</th><th></th></tr></thead><tbody>
                ${Object.entries(data.rules).map(([k,v])=>`<tr><td>${esc(branches[k])}</td><td>${esc(data.roles[v])}</td>
                <td>${button("rule","编辑",k,"link")}</td></tr>`).join("")}</tbody></table></div>`;
            foot.innerHTML=button("back","返回")+button("saveRule","保存规则","","primary",!ruleDept);
        }


        const input=(k,v,type="text",extra="")=>`<input type="${type}" data-field="${k}" value="${esc(v)}" autocomplete="off" ${extra}>`;
        const scopeSelect=(k,vs)=>`<select multiple data-scope="${k}" size="${Math.max(1,Math.min(4,Object.keys(data[k]).length))}">
            ${Object.entries(data[k]).map(([id,name])=>`<option value="${esc(id)}" ${vs.includes(id)?"selected":""}>${esc(name)}</option>`).join("")}</select>`;
        const newAccount=d=>d.action==="create";
        function card(d,i){
            const r=rows.get(d.key);
            const users=Object.fromEntries(r.choices.map(k=>[k,[data.members[k].name,data.members[k].username,
                data.members[k].roles.map(v=>data.roles[v]||v).join("、")].filter(Boolean).join(" · ")]));
            const candidates=Object.fromEntries(Object.entries(data.employees).filter(([k,e])=>e.label===r.name)
                .map(([k,e])=>[k,k+" · "+(data.departments[e.dept]||e.label)+(e.linked?" · 已有账号":"")]));
            const genders=Object.fromEntries(data.genders.map(k=>[k,({Male:"男",Female:"女",Other:"其他"})[k]||k]));
            const profile=!r.employee && Object.keys(candidates).length?
                field("employee","核对同名员工",select("employee",candidates,d.employee,"请选择员工档案")):"";
            const hire=!d.employee&&!profile;
            return `<article data-index="${i}"><div class="qp-person">${info(r)}<small>${esc(unitNames(r))} · ${esc(r.reason)}</small>
                <strong>${d.employee?esc(d.employee):profile?"待关联":"同步建档"}</strong></div>
                ${errors[d.key]?`<p class="qp-error">${esc(errors[d.key])}</p>`:""}
                <div class="qp-fields">${profile}
                ${hire?field("dept","本校部门 *",select("dept",data.departments,d.dept))
                    +field("gender","性别 *",select("gender",genders,d.gender))
                    +field("birth","出生日期 *",input("birth",d.birth,"date",`max="${data.today}"`))
                    +field("joined","入职日期 *",input("joined",d.joined,"date",`max="${data.today}"`)):""}
                ${newAccount(d)?field("username","用户名 *",input("username",d.username,"text",'maxlength="32"'))
                    +field("role","岗位 * · "+r.hint,select("role",data.roles,d.role))
                    +scopes(data,d.role).map(k=>field(k,scopeLabels[k]+" *",scopeSelect(k,d[k]))).join("")
                    +(r.work_email?"<small>沿用员工工作邮箱</small>":field("email",delivery==="mail"?"激活邮箱 *":"电子邮箱（选填）",input("email",d.email,"email"))):
                    d.action==="link"?field("user","关联已有账号 *",select("user",users,d.user)):"<small>仅关联钉钉人员与员工档案，保留登录和权限。</small>"}
                </div>
                ${!r.bound || !newAccount(d)?`<label class="qp-confirm"><input type="checkbox" data-field="confirmed" ${d.confirmed?"checked":""}>已核实本人身份，确认${hire?"建立员工档案":d.action==="link"?"是同一账号持有人":"关联此员工"}</label>`:""}</article>`;
        }
        function edit(){
            step="edit";
            const creates=drafts.filter(newAccount);
            const scroll=$(".qp-cards")?.scrollTop||0;
            main.innerHTML=`<div class="qp-edit"><div class="qp-tools"><b>核对资料 · ${drafts.length} 人</b>
              ${creates.length?field("delivery","新账号激活",select("delivery",{setup:"本人通过一次性链接设置密码",password:"生成独立密码，仅显示一次",
                  ...(data.mail?{mail:"发送激活邮件"}:{})},delivery,"")):""}
              ${drafts.some(d=>!d.employee)?button("profiles","从表格补档"):""}
              ${creates.length>1?button("uniform","统一设置岗位及范围"):""}
              </div><div class="qp-cards">${drafts.map(card).join("")}</div></div>`;
            $(".qp-cards").scrollTop=scroll;
            foot.innerHTML='<span>同一关联只办理一次，带 * 的项目必须填写。</span>'+button("back","返回名单")+button("preview","检查并预览","","primary");
        }
        function uniform(role=""){
            step="uniform";
            main.innerHTML=`<div class="qp-sheet"><h3>批量设置 · 仅新账号</h3>
                <p>应用到本批全部新账号，仍可逐人修改。已有账号沿用原权限。</p>
                <div class="qp-fields">${field("role","岗位",select("role",data.roles,role))}
                ${scopes(data,role).map(k=>field(k,scopeLabels[k],scopeSelect(k,[]))).join("")}</div></div>`;
            foot.innerHTML=button("edit","取消")+button("set","应用到本批","","primary",!role);
        }
        const changes=ds=>({changes:ds.map(d=>request(data,d)),delivery});
        async function preview(){
            const result=await rpc("preview",changes(drafts));
            errors=Object.fromEntries(result.errors.map(row=>[row.key,row.reason]));
            ready=drafts.filter(d=>result.ready.includes(d.key));
            const n=ready.filter(newAccount).length;
            const sending=n && delivery==="mail";
            step="preview";
            const target=d=>newAccount(d)?[data.roles[d.role],...scopes(data,d.role).flatMap(k=>d[k].map(v=>data[k][v]))].join(" · "):"保留原有岗位及权限";
            main.innerHTML=`<div class="qp-sheet"><h3>确认办理 · ${ready.length} 人</h3>
              <p>新建 ${n} 个账号，关联 ${ready.length-n} 人，补建 ${ready.filter(d=>!d.employee).length} 份档案。${result.errors.length} 人需补充资料，将跳过。</p>
              ${n?`<p>${sending?"将向以下新账号发送激活邮件。":delivery==="setup"?"生成每人独立的一次性链接。请逐人交付，不会发送邮件。":"为每人生成独立密码，只显示一次。请逐人交付。"}</p>`:""}
              <table><thead><tr><th>姓名</th><th>操作</th><th>用户名</th><th>岗位 / 范围</th><th>检查</th></tr></thead>
              <tbody>${drafts.map(d=>`<tr><td>${esc(rows.get(d.key).name)}</td><td>${labels[d.action]}</td>
              <td>${esc(newAccount(d)?d.username:data.members[d.user]?.username||rows.get(d.key).username||"—")}
              ${sending&&newAccount(d)?`<small>${esc(d.email||"员工工作邮箱")}</small>`:""}</td><td>${esc(target(d))}</td>
              <td class="${errors[d.key]?"qp-error":""}">${esc(errors[d.key]||"可办理")}</td></tr>`).join("")}</tbody></table></div>`;
            foot.innerHTML=button("edit","返回修改")+button("apply",sending?"确认办理并发邮件":"确认办理 "+ready.length+" 人","","primary",!ready.length);
        }
        async function submit(){
            const result=await rpc("apply",changes(ready));
            changed=true;
            applied=result;
            drafts=[];ready=[];step="done";
            main.innerHTML=`<div class="qp-sheet"><h3>已办理 ${result.length} 人</h3>
                <p>已保留原有账号和权限。激活资料仅在本次结果中展示，请核实身份后逐人交付。关闭后本页不再保留。</p>
                <table><thead><tr><th>姓名</th><th>用户名</th><th>结果</th><th>交付</th></tr></thead><tbody>
                ${result.map((r,i)=>`<tr><td>${esc(r.name)}</td><td>${esc(r.username||"—")}</td>
                <td>${r.delivery==="mail"?"已申请发送邮件":r.path?"链接有效期 "+Math.ceil(r.seconds/60)+" 分钟":r.password?"独立初始密码":"已关联"}</td>
                <td>${r.path||r.password?button("copy","复制"+(r.path?"链接":"密码"),i,"link"):"—"}</td></tr>`).join("")}</tbody></table></div>`;
            foot.innerHTML=button("reload","完成并返回名单","","primary");
        }
        async function savePref(args){
            await rpc("preferences",args);
            changed=true;
            await load();
            notice("已保存，现有账号权限不变。");
        }
        async function action(b){
            const {op,key}=b.dataset;
            if(op==="close")return box.close();
            if(op==="reload")return load();
            if(op==="back")return list();
            if(op==="prev"||op==="next"){page+=op==="next"?1:-1;return table();}
            if(op==="unit"||op==="status"){
                if(op==="unit"){batch="";department="";unit=key;}else status=key;
                page=0;picked.clear();return list();
            }
            if(op==="help"){
                const r=rows.get(key);
                return notice(r.name+" · "+r.reason+"。请在集成中心核对人员匹配，或在学校组织架构、用户管理中处理调动及离职。");
            }
            if(op==="rule"||op==="rules"){ruleDept=key||"";return rules();}
            if(op==="saveRule")return savePref({action:"rule",unit:ruleDept,role:$('[data-field="rule"]').value});
            if(op==="restore")return savePref({action:"restore",keys:[key]});
            if(op==="skip"){
                step="skip";
                main.innerHTML=`<div class="qp-sheet"><h3>标记为无需账号</h3><p>${esc([...picked].map(k=>rows.get(k).name).join("、"))}</p>
                  <p>保留已有档案和钉钉人员资料，不会停用账号。可从“无需账号”恢复。</p></div>`;
                foot.innerHTML=button("back","取消")+button("mark","确认标记","","primary");return;
            }
            if(op==="mark")return savePref({action:"skip",keys:[...picked]});
            if(op==="one"||op==="batch"){
                errors={};delivery="setup";
                drafts=(op==="one"?[key]:[...picked]).map(k=>draft(data,rows.get(k)));
                return edit();
            }
            if(op==="profiles"){
                step="profiles";
                main.innerHTML=`<div class="qp-sheet"><h3>从表格补齐入职资料</h3>
                    <p>请从本校表格复制以下五列，日期使用 YYYY-MM-DD。只填本批未建档且姓名唯一的空白资料，匹配后请逐人核实。</p>
                    <label>姓名　性别　出生日期　入职日期　本校部门
                    <textarea rows="9" maxlength="24000" autocomplete="off" spellcheck="false" aria-label="粘贴本校入职资料"></textarea></label>
                    <small>本步只在当前页面匹配，不会上传原表。跳过同名、部门不明确、资料冲突或日期无效的行。</small></div>`;
                foot.innerHTML=button("edit","取消")+button("fill","匹配资料","","primary");return;
            }
            if(op==="fill"){
                const {filled,skipped}=fillProfiles($("textarea").value,drafts,rows,data);
                edit();
                notice(`已补齐 ${filled} 人，请逐人核实身份。`+(skipped.length?`跳过 ${skipped.length} 行，原表行号 ${skipped.slice(0,10).join("、")}。`:""));
                return;
            }
            if(op==="uniform")return uniform();
            if(op==="set"){
                const role=$('[data-field="role"]').value;
                for(const d of drafts.filter(newAccount)){
                    d.role=role;
                    for(const k of scopes(data,role))d[k]=Array.from($('[data-scope="'+k+'"]').selectedOptions,o=>o.value);
                }
                return edit();
            }
            if(op==="edit")return edit();
            if(op==="preview")return preview();
            if(op==="apply"&&step==="preview")return submit();
            if(op==="copy"){
                const r=applied[Number(key)], value=r.path?location.origin+r.path:r.password;
                try {await navigator.clipboard.writeText(value);b.textContent="已复制";notice("请仅交给 "+r.name+" 本人。");}
                catch {
                    const el=document.createElement("input");
                    el.readOnly=true;el.value=value;b.parentElement.replaceChildren(el);el.select();notice("请手动复制，仅交给本人。");
                }
            }
        }


        box.addEventListener("click",e=>{
            const b=e.target.closest("button[data-op]");
            if(b && !busy)run(()=>action(b));
        });
        box.addEventListener("input",e=>{
            const el=e.target;
            if(el.type==="search"){
                query=el.value.trim().toLowerCase();page=0;picked.clear();table();
            }
            if(el.closest("article") && ["text","email","date"].includes(el.type)){
                const d=drafts[Number(el.closest("article").dataset.index)];
                d[el.dataset.field]=el.value.trim();
            }
        });
        box.addEventListener("change",e=>{
            const el=e.target,{field:k,op,key,scope}=el.dataset;
            if(op==="pick"||op==="all"){
                for(const id of op==="pick"?[key]:visible().filter(editable).map(r=>r.key)){
                    if(!el.checked)picked.delete(id);
                    else if(picked.size<50)picked.add(id);
                    else notice("一次最多办理 50 人，请分批选择。");
                }
                return table();
            }
            if(k==="unit"){ruleDept=el.value;return rules();}
            if(k==="delivery"){delivery=el.value;return edit();}
            if(step==="uniform"&&k==="role")return uniform(el.value);
            const card=el.closest("article");
            if(!card)return;
            const d=drafts[Number(card.dataset.index)];
            if(scope){d[scope]=Array.from(el.selectedOptions,o=>o.value);return;}
            if(k==="confirmed"){d.confirmed=el.checked;return;}
            d[k]=el.value.trim();
            if(k==="employee"){
                const emp=data.employees[d.employee];
                d.version=emp?.version;
                d.action=emp?.linked?"bind":rows.get(d.key).action;
                d.confirmed=false;
                return edit();
            }
            if(k==="user")d.confirmed=false;
            if(k==="role"){
                const hints=rows.get(d.key).class_hints;
                if(d.role===data.teacher && hints?.length && !d.classes.length)d.classes=[...hints];
                for(const s of scopes(data,d.role))if(!d[s].length && Object.keys(data[s]).length===1)d[s]=Object.keys(data[s]);
                return edit();
            }
        });
        box.addEventListener("cancel",e=>{
            if(busy || step!=="list")e.preventDefault();
            if(busy)return;
            if(step==="preview"||step==="uniform")edit();
            else if(step==="done")notice("请确认已交付激活资料后点击完成。");
            else if(step!=="list")list();
        });
        box.addEventListener("close",()=>{
            applied=[];drafts=[];ready=[];data=null;rows=null;
            box.replaceChildren();box.remove();
            if(changed)refresh?.();
        },{once:true});
        await run(load);
    };
})();
