(()=>{
    "use strict";
    const route="regional-staff",tabs={"":"人员授权",checks:"人员权限检查",handover:"调动与交接"};
    const scopes={sites:"食堂",classes:"班级",warehouses:"仓库"};
    const editable=r=>!r.locked&&r.enabled&&!r.departed;
    const ref=r=>({user:r.user,company:r.company,version:r.version,posting_version:r.posting_version});
    const distinct=values=>Array.from(new Set(values));
    const needs=(roles,k)=>k==="classes"?roles.includes("班级教师"):k==="warehouses"?roles.includes("库存主管"):
        roles.some(r=>["厨房经办员","库存主管","采购经办员","现场验收员","食品安全员","保健与食品安全员"].includes(r));
    function visibleMenus(model,company,roles){
        const limits=model.restrictions.filter(x=>x.company===company);
        return model.menus.filter(m=>roles.some(r=>m.roles.includes(r)&&!limits.some(x=>x.role===r&&x.denied.includes(m.key))));
    }
    function problems(rules,selected){
        return rules.filter(([left,right])=>left.some(r=>selected.includes(r))&&right.some(r=>selected.includes(r))).map(r=>r[2]);
    }
    function filtered(rows,school,filter,tab){
        const q=filter.text.trim().toLowerCase();
        return rows.filter(r=>(!school||r.company===school)&&(!filter.role||r.roles.includes(filter.role))&&
            (!filter.status||filter.status===state(r))&&(tab!=="checks"||r.issues.length)&&
            [r.title,r.username,r.user,r.company].some(v=>v?.toLowerCase().includes(q)));
    }
    function state(row){
        return !row.user?"待开户":!row.enabled?"已停用":row.departed?"已离职":row.period==="有效"?"已启用":row.period;
    }
    function batchRows(rows,add,values){
        return rows.map(r=>{
            const item={...ref(r),roles:add};
            for(const k of Object.keys(scopes)){
                if(!r[k].length&&needs([...r.roles,...add],k))item[k]=values.get(r.company)?.[k]||[];
            }
            return item;
        });
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={filtered,visibleMenus,problems,batchRows,state,editable};
    if(typeof frappe==="undefined")return;
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"人员与角色管理",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-staff";
        page.main.empty().append(root);
        const $=s=>root.querySelector(s), all=s=>[...root.querySelectorAll(s)];
        const esc=v=>frappe.utils.escape_html(String(v??""));
        const button=(a,label,cls="",id="",disabled=false)=>`<button type="button" class="${cls}" data-cmd="${a}" data-id="${esc(id)}" ${disabled?"disabled":""}>${esc(label)}</button>`;
        const opt=(items,empty,selected="")=>`<option value="">${esc(empty)}</option>`+items.map(([k,v])=>
            `<option value="${esc(k)}" ${selected===k?"selected":""}>${esc(v)}</option>`).join("");
        const tag=(value,tone="")=>`<span class="st-tag ${tone}">${esc(value)}</span>`;
        const box=(k,v,label,checked)=>`<label class="st-check"><input type="checkbox" name="${k}" value="${esc(v)}" ${checked?"checked":""}>${esc(label)}</label>`;
        const checked=k=>all(`[name="${k}"]:checked`).map(el=>el.value);
        const rpc=async(method,data)=>{
            const res=await frappe.call({method:"tongjianyun.tongjianyun_supervision.staff."+method,
                type:data?"POST":"GET",args:data?{data}:{},silent:true});
            if(res.exc)throw res;
            return res.message;
        };
        const roleLabel=id=>model.labels[id]||id;
        const title=r=>r.title||r.username||"未命名";
        const name=c=>schools.get(c)?.title||c;
        let tab,model,schools,school="",focus,rows=[],selected=new Set(),dirty=false,wait=false,seq=0,start=0;
        const limit=30;
        let filter={text:"",role:"",status:""},draft,back=null,ok=null;
        const msg=error=>{
            let message;
            try{
                const e=error.responseJSON||error;
                const text=JSON.parse(e._server_messages||"[]").at(-1);
                message=(typeof text==="string"?JSON.parse(text):text)?.message;
            }catch{}
            const el=$("dialog[open] .st-error")||$(".st-pane .st-error");
            if(el){el.textContent=message||"未完成，请检查岗位冲突、授权范围和账号状态后重试。";el.scrollIntoView({block:"nearest"});}
            else frappe.show_alert({indicator:"red",message:esc(message||"操作未完成，请刷新核对。")});
        };
        const discard=()=>!dirty||window.confirm("放弃当前尚未保存的权限调整？");
        const staffList=()=>model.people.filter(r=>selected.has(r.user));
        async function run(fn){
            if(wait)return;
            wait=true;root.setAttribute("aria-busy","true");
            try{await fn();}catch(e){msg(e);}finally{wait=false;root.removeAttribute("aria-busy");}
        }
        async function load(){
            const n=++seq;
            const jump=frappe.tjySuite?.takeRegional?.(route);
            if(jump){school=jump.school||"";filter={text:"",role:"",status:""};focus=null;}
            const old=focus?.user;
            $("dialog")?.close();
            root.innerHTML='<div class="st-empty">正在核对学校、账号和岗位权限…</div>';
            try{
                const data=await rpc("roster");
                if(n!==seq)return;
                model=data;schools=new Map(data.schools.map(s=>[s.id,s]));
                if(!schools.has(school))school="";
                selected.clear();dirty=false;start=0;
                const path=frappe.get_route();
                const part=path[path.indexOf(route)+1];
                tab=Object.hasOwn(tabs,part)?part:"";
                focus=model.people.find(r=>r.user&&r.user===old);
                render();
            }catch(e){
                if(n===seq)root.innerHTML=`<div class="st-empty">人员清单未加载，请核对学校的人员管理授权。${button("reload","重新加载")}</div>`;
            }
        }
        function render(){
            const pending=model.people.filter(r=>r.issues.length).length;
            root.innerHTML=`<header><nav>${Object.keys(tabs).map(k=>button("tab",tabs[k]+(k==="checks"?`（${pending}）`:""),tab===k?"on":"",k)).join("")}</nav>
                <div>${button("reload","刷新")}${model.admin?button("users","校内用户管理"):""}${button("batch","批量增加岗位","primary")}</div></header>
                <main><section class="st-schools"><h3>管辖学校 <span>${schools.size}</span></h3>
                <input type="search" name="schools" aria-label="搜索学校" placeholder="搜索学校、区域">
                <div class="st-scroll"></div></section>
                <section class="st-list"><div class="st-filters">
                <input type="search" name="find" aria-label="搜索人员" value="${esc(filter.text)}" placeholder="姓名、用户名或账号">
                <select name="role" aria-label="筛选岗位">${opt(Object.entries(model.labels),"全部岗位",filter.role)}</select>
                <select name="status" aria-label="筛选状态">${opt(["已启用","已停用","已离职","待开户","未生效","已到期"].map(v=>[v,v]),"全部状态",filter.status)}</select></div>
                <div class="st-scroll"></div><footer></footer></section>
                <section class="st-pane"></section></main><dialog></dialog>`;
            drawSchools();drawList();drawPane();
        }
        function drawSchools(){
            const q=$('[name=schools]').value.trim().toLowerCase();
            const counts=new Map();
            for(const r of model.people)counts.set(r.company,(counts.get(r.company)||0)+1);
            $(".st-schools .st-scroll").innerHTML=button("school","全部学校 · "+model.people.length,school?"":"on")+
                model.schools.filter(s=>[s.title,s.id,s.area,s.code].some(v=>v?.toLowerCase().includes(q))).map(s=>
                `<button data-cmd="school" data-id="${esc(s.id)}" class="${s.id===school?"on":""}">
                ${esc(s.title)}<small>${esc(s.area||"区划待补")} · ${counts.get(s.id)||0} 人</small></button>`).join("");
        }
        function drawList(){
            rows=filtered(model.people,school,filter,tab);
            if(start>=rows.length)start=0;
            const current=rows.slice(start,start+limit);
            if(!current.includes(focus))focus=current[0];
            $(".st-list .st-scroll").innerHTML=`<table><thead><tr><th><input type="checkbox" aria-label="选择本页" data-all></th>
                <th>姓名 / 用户名</th><th>学校与岗位</th><th>${tab==="handover"?"待交接":"状态"}</th></tr></thead><tbody>
                ${current.map((r,i)=>`<tr class="${r===focus?"on":""}" data-row="${start+i}">
                <td><input type="checkbox" aria-label="选择${esc(title(r))}" data-select="${start+i}" ${editable(r)?"":"disabled"} ${selected.has(r.user)?"checked":""}></td>
                <td>${button("select",title(r),"plain",start+i)}<small>${esc(r.username||"—")}</small></td>
                <td>${esc(name(r.company))}<small>${esc(r.roles.map(roleLabel).join("、")||"待分配")}</small></td>
                <td>${tab==="handover"?tag((r.tasks+r.drafts)+" 项",r.tasks+r.drafts?"warn":""):tag(state(r),state(r)==="已启用"?"":"warn")}
                ${r.issues.length?`<small class="st-warn">${esc(r.issues[0])}</small>`:r.locked?"<small>仅查看</small>":""}</td></tr>`).join("")}
                </tbody></table>${current.length?"":`<div class="st-empty">${tab==="checks"?"当前范围内没有待核对项":"当前范围暂无人员"}</div>`}`;
            counts();
        }
        function counts(){
            const current=rows.slice(start,start+limit).filter(editable);
            const picked=current.filter(r=>selected.has(r.user));
            const check=$("[data-all]");
            check.checked=!!current.length&&picked.length===current.length;
            check.indeterminate=!!picked.length&&!check.checked;
            check.disabled=!current.length;
            $('[data-cmd=batch]').disabled=!selected.size;
            $(".st-list footer").innerHTML=`<span>共 ${rows.length} 人 · 含待开户员工，不含家长和供应商网站账号 · 跨页已选 ${selected.size}</span>${selected.size?button("clear","清空","plain"):""}
                <div>${button("prev","上一页","","",!start)} ${Math.floor(start/limit)+1} / ${Math.max(1,Math.ceil(rows.length/limit))} ${button("next","下一页","","",start+limit>=rows.length)}</div>`;
        }
        function scopeBoxes(company,existing,prefix="",only=null){
            return Object.entries(scopes).filter(([k])=>!only||only.includes(k)).map(([k,label])=>{
                const entries=Object.entries(model.options[company][k]);
                return `<h4>${label}${!prefix&&needs(existing.roles,k)?" *":""}</h4><div class="st-grid">
                    ${entries.map(([v,t])=>box(prefix+k,v,t,(existing[k]||[]).includes(v))).join("")||`<small>本校暂无有效${label}</small>`}</div>`;
            }).join("");
        }
        function roleBoxes(active,k){
            return model.roles.map(r=>box(k,r.id,r.title,active.includes(r.id))).join("");
        }
        function ops(){
            const conflicts=problems(model.conflicts,draft.roles);
            const available=visibleMenus(model,focus.company,draft.roles);
            const grants=Object.entries(model.matrix).map(([dt,m])=>{
                const allowed=new Set(draft.roles.flatMap(r=>m.grants[r]||[]));
                const controls=Object.entries(model.actions).filter(([id])=>allowed.has(id)).map(([id,label])=>
                    box("op",dt+"."+id,label,!draft.disabled.includes(dt+"."+id))).join("");
                const inherited=[["read","查看"],["export","导出"]].filter(([id])=>allowed.has(id)).map(([,text])=>text);
                if(!controls&&!inherited.length)return "";
                return `<div class="st-ops"><span>${esc(m.title)}${inherited.length?`<small>岗位 · ${inherited.join("、")}</small>`:""}</span><div>${controls}</div></div>`;
            }).join("");
            $(".st-access").innerHTML=`${conflicts.length?`<p class="st-error">岗位冲突 · ${esc(conflicts.join("、"))}</p>`:""}
                <details><summary>岗位菜单预览 · ${available.length} 项</summary><p>${esc(available.map(m=>m.label).join("、")||"暂无入口")}</p></details>
                <details><summary>个人操作权限</summary><small>勾选表示保留岗位权限，取消勾选将限制操作。审核、删除和导出仍受系统及业务规则约束。</small>
                ${grants||"<small>没有允许单独调整的操作</small>"}</details>`;
        }
        function drawPane(){
            const el=$(".st-pane");
            dirty=false;
            if(!focus){el.innerHTML='<div class="st-empty">选择人员查看权限</div>';return;}
            const r=focus,edit=editable(r);
            const related=r.related.map(u=>model.people.find(p=>p.user===u)).filter(Boolean);
            const intro=`<h3>${esc(title(r))} ${tag(state(r))}</h3><small>${esc(name(r.company))} · ${esc(r.username||"暂无用户名")}</small>
                ${r.issues.length?`<p class="st-note">${esc(r.issues.join(" · "))}</p>`:""}
                ${related.length?`<p>关联任职　${esc(related.map(p=>name(p.company)+" · "+p.roles.map(roleLabel).join("、")).join(" / "))}</p>`:""}`;
            if(tab==="handover"){
                const pending=r.tasks+r.drafts;
                el.innerHTML=`<div class="st-scroll">${intro}<h4>原校工作核对</h4>
                    <p>待交接周任务 ${r.tasks} 项 · 采购、配送与验收草稿 ${r.drafts} 项</p>
                    ${pending?`<p class="st-note">交接未完成，暂不能调出或停用。${model.admin?"":"请联系童健云管理员办理原校工作交接。"}</p>`:""}
                    ${model.admin?button("duties","办理工作交接"):""}
                    <h4>任职变更</h4><small>每校使用独立登录账号。跨校兼岗保留原账号，调动会停用原校账号，历史单据和员工档案留在原校。</small>
                    <div class="st-move">${r.locked?"该人员仅供查看。":
                        button("link","关联跨校兼岗","","",!edit)+button("transfer","跨校调动","","",!r.enabled||!!pending)+
                        button("leave","离职停用","danger","",!r.enabled||!!pending)+(related.length?button("unlink","解除任职关联"):"")}</div>
                    <p class="st-error"></p></div>`;
                return;
            }
            if(!edit){
                el.innerHTML=`<div class="st-scroll">${intro}<h4>现有岗位</h4>${esc(r.roles.map(roleLabel).join("、")||"未分配")}
                    <p>${r.user?"受保护、已停用或离职账号在此仅供核对。":"请由童健云管理员先创建校内用户并关联员工档案。"}</p>
                    ${model.admin?button("users","校内用户管理","",r.company):""}<p class="st-error"></p></div>`;
                return;
            }
            draft={roles:[...r.roles],disabled:[...r.disabled]};
            el.innerHTML=`<div class="st-scroll">${intro}
                <h4>岗位分配 ${button("copy","复制权限","plain")}</h4><div class="st-grid">${roleBoxes(r.roles,"jobs")}</div>
                <div class="st-access"></div>
                <h4>数据范围</h4><small>仅限本校。非必填范围留空表示本校全部，切换岗位后请核对范围。</small>
                <div class="st-scopes">${scopeBoxes(r.company,r)}</div>
                <h4>账号授权有效期</h4><div class="st-grid">${["valid_from","valid_until"].map((k,i)=>`<label>${i?"截止日":"开始日"}
                <input type="date" name="${k}" value="${esc(r[k])}"></label>`).join("")}</div>
                <small>起止日期均包含当天，留空不限制。有效期外不能使用该学校账号。</small>
                <p class="st-error"></p></div>
                <footer>${button("revert","撤销修改")}${button("save","预览并授权","primary")}</footer>`;
            ops();
        }


        function modal(heading,html,label,handler,previous=null){
            ok=handler;back=previous;
            const d=$("dialog");
            d.innerHTML=`<header><strong>${esc(heading)}</strong>${button("close","关闭")}</header>
                <div class="st-content">${html}<p class="st-error" role="alert"></p></div>
                <footer>${button("cancel",back?"返回":"取消")}${button("accept",label,"primary")}</footer>`;
            if(!d.open)d.showModal();
        }
        async function preview(data){
            const changes=await rpc("assign",data);
            if(!changes.length){$("dialog").close();frappe.show_alert("没有需要保存的改动");return;}
            modal("确认授权 · "+changes.length+" 人",changes.map(c=>{
                const user=model.people.find(r=>r.user===c.user);
                return `<section><b>${esc(name(c.company))} · ${esc(title(user))}（${esc(user.username)}）</b>
                <p>${esc(c.changes.join("。"))}</p></section>`;
            }).join("")+'<small>请核对每人的学校、岗位和数据范围。任一账号权限变更时整批停止。</small>',"确认授权",async()=>{
                const result=await rpc("assign",{...data,confirm:true});
                frappe.show_alert({message:`已更新 ${result.length} 人的权限`,indicator:"green"});
                await load();
            });
        }
        function collect(){
            const item={...ref(focus),roles:checked("jobs"),disabled:all('[name=op]:not(:checked)').map(el=>el.value),
                valid_from:$("[name=valid_from]").value,valid_until:$("[name=valid_until]").value};
            for(const k of Object.keys(scopes))item[k]=checked(k);
            return item;
        }
        function refreshScopes(){
            const existing=collect();
            $(".st-scopes").innerHTML=scopeBoxes(focus.company,existing);
        }
        function batchScopes(){
            const add=checked("add");
            const users=staffList();
            const conflicts=users.filter(r=>problems(model.conflicts,[...r.roles,...add]).length);
            const list=distinct(users.map(r=>r.company));
            $(".st-batch").innerHTML=(conflicts.length?`<p class="st-error">岗位冲突 · ${esc(conflicts.map(title).join("、"))}</p>`:"")+
                list.map((co,i)=>{
                    const missing=Object.keys(scopes).filter(k=>users.some(r=>r.company===co&&!r[k].length&&needs([...r.roles,...add],k)));
                    return missing.length?`<section><b>${esc(name(co))}</b>${scopeBoxes(co,{roles:[]},i+"_",missing)}</section>`:"";
                }).join("");
        }
        function batch(){
            const users=staffList();
            if(!users.length||users.length>50)return frappe.msgprint("一次请选择 1 至 50 个可授权账号。");
            const list=distinct(users.map(r=>r.company));
            modal(`跨校批量增加岗位 · ${list.length} 校 ${users.length} 人`,`<p>只增加岗位，保留当前个人限制与已有范围。缺少必填范围时按校补齐。</p>
                <div class="st-grid">${roleBoxes([],"add")}</div><div class="st-batch"></div>`,"预览授权",()=>{
                if(!checked("add").length)return warn("请先选择要增加的岗位。");
                const values=new Map(list.map((co,i)=>[co,Object.fromEntries(Object.keys(scopes).map(k=>[k,checked(i+"_"+k)]))]));
                return preview({mode:"add",rows:batchRows(users,checked("add"),values)});
            });
            batchScopes();
        }
        function warn(text){
            $(".st-content .st-error").textContent=text;
            $(".st-content .st-error").scrollIntoView({block:"nearest"});
        }
        function copy(){
            const choices=model.people.filter(r=>r!==focus&&editable(r));
            modal("复制人员权限",`<label>来源账号<select name="source">${opt(choices.map((r,i)=>[i,name(r.company)+" · "+title(r)+" · "+r.username]),"请选择人员")}</select></label>
                <p>仅复制岗位和个人操作限制。食堂、班级、仓库及有效期保留当前人员的设置。</p>`,"套用",()=>{
                const source=choices[$("[name=source]").value];
                if(!source)return warn("请选择来源账号。");
                draft.roles=[...source.roles];draft.disabled=[...source.disabled];dirty=true;
                all("[name=jobs]").forEach(el=>el.checked=draft.roles.includes(el.value));
                refreshScopes();ops();$("dialog").close();
            });
        }
        function move(action){
            const source=focus;
            const list=model.people.filter(r=>r.company!==source.company&&!r.locked&&
                (action==="unlink"?source.related.includes(r.user):editable(r)&&r.period==="有效"&&
                title(r).replace(/\s/g,"").toLowerCase()===title(source).replace(/\s/g,"").toLowerCase()));
            const label={link:"关联兼岗",transfer:"跨校调动",leave:"离职停用",unlink:"解除关联"}[action];
            const off=["leave","transfer"].includes(action);
            const destination=action!=="leave";
            modal(label,`<p>原校　${esc(name(source.company))} · ${esc(title(source))}（${esc(source.username)}）</p>
                ${destination?`<label>${action==="unlink"?"关联学校":"接收学校的同名账号"}<select name="destination">${opt(list.map((r,i)=>[i,name(r.company)+" · "+title(r)+" · "+r.username+" · "+r.roles.map(roleLabel).join("、")]),"请选择独立账号")}</select></label>
                ${list.length?"":"<p>未找到匹配账号，请先核对两校授权并在接收学校准备同名独立账号。</p>"}`:""}
                <p class="st-note">${off?"确认后将停用原校账号。历史单据、签名及人事档案保留在原校。":action==="link"?"两校独立登录，岗位与范围分别管理。":"本账号将退出任职关联组，原权限保持不变。"}</p>
                <label>办理原因<textarea maxlength="200" name="reason"></textarea></label>
                ${box("verified","1","已核对人员身份、账号和办理范围",false)}`,"确认"+label,async()=>{
                const rows=[ref(source)];
                if(destination){
                    const target=list[$("[name=destination]").value];
                    if(!target)return warn("请选择接收或关联账号。");
                    rows.push(ref(target));
                }
                if(!$("[name=reason]").value.trim()||!$("[name=verified]").checked)return warn("请填写原因并核实身份。");
                const result=await rpc("move",{action,rows,verified:true,reason:$("[name=reason]").value.trim()});
                frappe.show_alert({message:esc(result)+"已完成",indicator:"green"});await load();
            });
        }
        async function openUsers(company,view){
            await frappe.require("/assets/tongjianyun/js/regional_accounts.js?v=20261226.teachers.js");
            return frappe.tjySchoolAccounts(company,view,load);
        }
        function selectUser(i){
            if(focus===rows[i]||!discard())return;
            focus=rows[i];drawList();drawPane();
        }
        root.addEventListener("input",e=>{
            if(e.target.name==="schools")return drawSchools();
            if(e.target.name==="find"){
                if(dirty&&!discard()){e.target.value=filter.text;return;}
                filter.text=e.target.value;start=0;drawList();drawPane();
            }
            if(["valid_from","valid_until"].includes(e.target.name))dirty=true;
        });
        root.addEventListener("change",e=>{
            const el=e.target,d=el.dataset;
            if(["status","role"].includes(el.name)){
                if(!discard()){el.value=filter[el.name];return;}
                filter[el.name]=el.value;start=0;drawList();drawPane();
            }
            if("select" in d||"all" in d){
                const group="select" in d?[rows[Number(d.select)]]:rows.slice(start,start+limit).filter(editable);
                for(const r of group)if(el.checked)selected.add(r.user);else selected.delete(r.user);
                all("[data-select]").forEach(t=>t.checked=selected.has(rows[t.dataset.select].user));counts();
            }
            if(el.name==="jobs"){draft.roles=checked("jobs");dirty=true;refreshScopes();ops();}
            if(el.name==="op"){
                draft.disabled=all("[name=op]:not(:checked)").map(t=>t.value);dirty=true;
            }
            if(Object.hasOwn(scopes,el.name))dirty=true;
            if(el.name==="add")batchScopes();
        });
        root.addEventListener("click",e=>{
            if(wait)return;
            const b=e.target.closest("button");
            if(!b){
                const tr=e.target.closest("[data-row]");
                if(tr&&e.target.tagName!=="INPUT")selectUser(Number(tr.dataset.row));
                return;
            }
            const {cmd:a,id}=b.dataset;
            if(a==="select")return selectUser(Number(id));
            if(a==="tab"&&id===tab)return;
            if(a==="revert")return drawPane();
            if(a==="close"||a==="cancel"){$("dialog").close();if(a==="cancel"&&back)back();return;}
            if(a==="accept")return run(ok);
            if(a==="save")return run(()=>preview({mode:"edit",rows:[collect()]}));
            if(a==="copy")return copy();
            if(a==="clear"){selected.clear();return drawList();}
            if(!discard())return;
            if(a==="reload")return load();
            if(a==="tab"){if(id!==tab)frappe.set_route(route,...(id?[id]:[]));return;}
            if(a==="school"){school=id;start=0;drawSchools();drawList();drawPane();return;}
            if(a==="prev"||a==="next"){start+=a==="next"?limit:-limit;drawList();drawPane();return;}
            if(a==="batch")return batch();
            if(["link","leave","transfer","unlink"].includes(a))return move(a);
            if(a==="duties")return run(()=>openUsers(focus.company,"handover"));
            if(a==="users"){
                if(id||school||schools.size===1)return run(()=>openUsers(id||school||model.schools[0].id,"users"));
                modal("校内用户管理",`<select name="grant-school">${opt(model.schools.map(s=>[s.id,s.title]),"请选择学校")}</select>`,"进入",()=>{
                    const company=$("[name=grant-school]").value;
                    if(!company)return warn("请选择学校。");
                    $("dialog").close();return openUsers(company,"users");
                });
            }
        });
        wrapper.refreshStaff=load;
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.refreshStaff();
})();
