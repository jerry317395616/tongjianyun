(() => {
    "use strict";
    const route="school-role-menus";
    function draft(model, role, schools, changes){
        const items=model.menus.filter(item=>item.roles.includes(role));
        const saved=new Map(model.saved.filter(r=>r.role===role).map(r=>[r.school,r]));
        const enabled=new Map(items.map(item=>[item.key,0]));
        const rows=schools.map(id=>{
            const row=saved.get(id);
            const old=new Set(row?.denied||[]);
            const denied=[],added=[],removed=[];
            for(const item of items){
                const active=changes.get(item.key)??!old.has(item.key);
                if(!active)denied.push(item.key);
                else enabled.set(item.key,enabled.get(item.key)+1);
                if(active&&old.has(item.key))added.push(item.label);
                if(!active&&!old.has(item.key))removed.push(item.label);
            }
            return {id,version:row?.version||"",denied,added,removed};
        });
        return {items,enabled,rows,dirty:rows.filter(r=>r.added.length||r.removed.length)};
    }
    function payload(role,rows){
        return {role,versions:Object.fromEntries(rows.map(r=>[r.id,r.version])),
            denied:Object.fromEntries(rows.map(r=>[r.id,r.denied]))};
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={draft,payload};
    if(typeof frappe==="undefined")return;

    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"角色与菜单权限",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-rm";
        page.main.empty().append(root);
        const $=s=>root.querySelector(s);
        const esc=v=>frappe.utils.escape_html(String(v??""));
        const btn=(action,text,css="")=>`<button type="button" data-action="${action}" class="${css}">${text}</button>`;
        const options=(rows,label)=>`<option value="">${label}</option>`+rows.map(([id,name])=>
            `<option value="${esc(id)}">${esc(name)}</option>`).join("");
        const check=(attr,state,label)=>`<label><input type="checkbox" ${attr} ${state==="all"?"checked":state==="some"?"data-mixed":""}>${label}</label>`;
        const tick=(count,total)=>count&&count===total?"all":count?"some":"";
        const finishChecks=()=>root.querySelectorAll("input[data-mixed]").forEach(el=>el.indeterminate=true);
        const call=async (name,data)=>{
            const r=await frappe.call({method:"tongjianyun.tongjianyun_supervision.school_menus."+name,
                type:data?"POST":"GET",args:data?{data}:{}});
            if(r.exc)throw new Error("保存失败");
            return r.message;
        };
        let model,role,schoolMap,selected=new Set(),changes=new Map(),plan,visible=[],matching=[],busy=false,seq=0;
        const roleTitle=()=>model.roles.find(r=>r.id===role)?.title||"";
        const templates=()=>model.templates.filter(t=>t.role===role);
        const schoolLabel=s=>s.title+(s.code?" · "+s.code:"");
        const confirmDiscard=()=>!plan?.dirty.length||window.confirm("尚有未保存的菜单调整，确认放弃？");
        const templateVersion=title=>templates().find(t=>t.title===title)?.version||"";
        async function load(){
            const n=++seq;
            $("dialog")?.close();
            root.innerHTML='<div class="rm-empty">正在读取授权学校和业务岗位…</div>';
            try{
                const response=await call("settings");
                if(n!==seq)return;
                model=response;
                if(!model.schools.length||!model.roles.length){
                    root.innerHTML=`<div class="rm-empty">暂无可配置的学校和岗位，请先检查学校档案及授权。 ${btn("reload","刷新")}</div>`;
                    return;
                }
                schoolMap=new Map(model.schools.map(s=>[s.id,s]));
                selected=new Set([...selected].filter(id=>schoolMap.has(id)));
                if(!selected.size)selected.add(model.schools[0].id);
                if(!model.roles.some(r=>r.id===role))role=model.roles[0].id;
                changes.clear();plan=null;
                root.innerHTML=`<header class="rm-tools"><div><strong>学校岗位菜单</strong>
                    <small>默认继承岗位权限。取消勾选可关闭入口并限制访问，兼岗人员保留其他岗位允许的功能。</small></div>
                    <div>${btn("reload","刷新")}${btn("copy","复制其他学校")}${btn("templates","权限模板")}</div></header>
                    <main>
                    <section class="rm-card rm-schools"><h3>学校范围 <span data-count></span></h3>
                        <input type="search" name="school" placeholder="搜索学校、编码或区划" aria-label="搜索学校">
                        <div class="rm-select-all"></div><div class="rm-scroll rm-choices"></div></section>
                    <section class="rm-card rm-roles"><h3>业务角色</h3><div class="rm-scroll"></div></section>
                    <section class="rm-card rm-menus"><h3><b></b><span></span></h3>
                        <div class="rm-filter"><input type="search" name="menu" aria-label="搜索菜单" placeholder="搜索功能或分组">
                        ${btn("enable","全选")}${btn("disable","全不选")}</div>
                        <div class="rm-scroll rm-groups"></div></section></main>
                    <footer><div class="rm-summary" aria-live="polite"></div>
                        <div>${btn("reset","恢复默认")}${btn("preview","权限预览")}${btn("save","保存配置","rm-primary")}</div></footer>
                    <dialog></dialog>`;
                renderSchools();renderRoles();renderMenus();
            }catch(e){
                if(n===seq){plan=null;root.innerHTML=`<div class="rm-empty">未能加载，请核对学校菜单管理授权。 ${btn("reload","重试")}</div>`;}
            }
        }
        function renderSchools(){
            const text=$("[name=school]").value.trim().toLowerCase();
            visible=model.schools.filter(s=>[s.title,s.area,s.code,s.id].some(t=>t?.toLowerCase().includes(text)));
            $("[data-count]").textContent=selected.size+" / "+model.schools.length;
            $(".rm-select-all").innerHTML=check("data-all",tick(visible.filter(s=>selected.has(s.id)).length,visible.length),
                text?"全选筛选结果":"全部学校");
            $(".rm-choices").innerHTML=visible.map((s,i)=>check(`data-school="${i}"`,selected.has(s.id)?"all":"",
                `<div>${esc(s.title)}<small>${esc([s.code,s.area||"区划待补"].filter(Boolean).join(" · "))}</small></div>`)).join("")
                ||'<div class="rm-empty">未找到学校</div>';
            finishChecks();
        }
        function renderRoles(){
            $(".rm-roles .rm-scroll").innerHTML=model.roles.map((r,i)=>{
                const count=model.saved.filter(v=>selected.has(v.school)&&v.role===r.id).length;
                return `<button type="button" data-role="${i}" aria-pressed="${role===r.id}"><strong>${esc(r.title)}</strong>
                    <small>${count?count+" 校已调整":"继承默认"}</small></button>`;
            }).join("");
        }
        function renderMenus(){
            plan=draft(model,role,[...selected],changes);
            const text=$("[name=menu]").value.trim().toLowerCase();
            matching=plan.items.filter(i=>(i.label+i.group).toLowerCase().includes(text));
            const groups=new Map();
            for(const item of matching){
                if(!groups.has(item.group))groups.set(item.group,[]);
                groups.get(item.group).push(item);
            }
            $(".rm-menus h3 b").textContent=roleTitle()+" · 菜单权限";
            const all=plan.items.filter(i=>plan.enabled.get(i.key)===selected.size).length;
            const some=plan.items.filter(i=>tick(plan.enabled.get(i.key),selected.size)==="some").length;
            $(".rm-menus h3 span").textContent=selected.size?`${all} / ${plan.items.length} 项已开通${some?" · "+some+" 项有差异":""}`:"";
            $(".rm-groups").innerHTML=!selected.size?'<div class="rm-empty">请先选择学校</div>':
                Array.from(groups,([group,items])=>{
                    const count=items.reduce((sum,i)=>sum+plan.enabled.get(i.key),0);
                    return `<section><div class="rm-heading">${check(`data-group="${esc(group)}"`,
                        tick(count,items.length*selected.size),`<b>${esc(group)}</b>`)}<small>${items.length} 项</small></div>
                        <div class="rm-grid">${items.map(i=>{
                            const state=tick(plan.enabled.get(i.key),selected.size);
                            return check(`data-key="${esc(i.key)}"`,state,`<span>${esc(i.label)}${state==="some"?" · 部分学校":""}</span>`);
                        }).join("")}</div></section>`;
                }).join("")||'<div class="rm-empty">没有匹配的可用菜单</div>';
            $(".rm-summary").textContent=`已选 ${selected.size} 校 · ${roleTitle()} · ${plan.dirty.length?plan.dirty.length+" 校待保存":"暂无改动"}`;
            root.querySelectorAll("[data-action]").forEach(b=>{
                b.disabled=(!selected.size&&b.dataset.action!=="reload")||(b.dataset.action==="save"&&!plan.dirty.length);
            });
            finishChecks();
        }
        function modal(title,body,actions){
            const dialog=$("dialog");
            dialog.innerHTML=`<header><b>${esc(title)}</b>${btn("close","关闭")}</header>
                <div class="rm-content">${body}</div><footer>${actions}</footer>`;
            if(!dialog.open)dialog.showModal();
        }
        function preview(saving){
            const scope=saving?plan.dirty:plan.rows;
            modal((saving?"确认保存":"权限预览")+" · "+roleTitle(),`<small>${saving?"仅调整本次变动的学校与角色。保存后请相关人员刷新工作台。":"本岗位可用入口汇总，实际操作仍受单据和个人权限限制。"}</small>
                ${scope.map(r=>`<section><strong>${esc(schoolMap.get(r.id).title)} · ${plan.items.length-r.denied.length} 项可用</strong>
                ${r.added.length?`<p>恢复　${esc(r.added.join("、"))}</p>`:""}
                ${r.removed.length?`<p class="rm-warn">关闭　${esc(r.removed.join("、"))}</p>`:""}
                ${!saving?`<p>${esc(plan.items.filter(i=>!r.denied.includes(i.key)).map(i=>i.label).join("、")||"无可用菜单")}</p>`:""}
                </section>`).join("")}`,btn("close","返回")+(saving?btn("confirm","确认保存","rm-primary"):""));
        }
        function templatePicker(){
            const choices=templates();
            modal("权限模板 · "+roleTitle(),`<label>我的模板<select name="saved">${options(choices.map((t,i)=>[i,t.title]),"请选择模板")}</select></label>
                <div>${btn("use","套用至所选学校")}${btn("delete","删除模板")}</div>
                <section><label>将当前配置另存为模板<input name="title" maxlength="50" placeholder="输入模板名称"></label>
                <small>同一角色下同名模板将被更新。多校菜单有差异时，请先选择一所学校。</small></section>`,
                btn("close","返回")+btn("store","保存模板","rm-primary"));
        }
        function applySet(denied){
            changes=new Map(plan.items.map(i=>[i.key,!denied.includes(i.key)]));
            $("dialog").close();renderMenus();
        }
        async function commit(name,data){
            if(busy)return;
            busy=true;root.inert=true;
            try{
                const result=await call(name,data);
                $("dialog")?.close();
                if(name==="apply"){
                    frappe.show_alert({message:`已更新 ${result} 所学校的角色菜单`,indicator:"green"});
                    await load();
                }else{
                    model.templates=result;
                    frappe.show_alert({message:"模板已更新",indicator:"green"});
                }
            }catch(e){
                $("dialog")?.close();
                frappe.show_alert({message:"未保存，请核对授权和配置版本。",indicator:"orange"});
            }finally{busy=false;root.inert=false;}
        }
        root.addEventListener("input",e=>{
            if(e.target.name==="school")renderSchools();
            if(e.target.name==="menu")renderMenus();
        });
        root.addEventListener("change",e=>{
            if(busy)return;
            const {dataset:d,checked}=e.target;
            if("school" in d||"all" in d){
                if(!confirmDiscard())return renderSchools();
                for(const s of ("school" in d?[visible[Number(d.school)]]:visible)){
                    if(checked)selected.add(s.id);else selected.delete(s.id);
                }
                changes.clear();renderSchools();renderRoles();renderMenus();
            }else if("key" in d||"group" in d){
                for(const item of matching)if(item.key===d.key||item.group===d.group)changes.set(item.key,checked);
                renderMenus();
            }
        });
        root.addEventListener("click",e=>{
            const button=e.target.closest("button");
            if(!button||busy)return;
            const {role:index,action:a}=button.dataset;
            if(a==="close")return $("dialog").close();
            if(a==="reload")return confirmDiscard()&&load();
            if(index!==undefined){
                if(model.roles[Number(index)].id===role||!confirmDiscard())return;
                role=model.roles[Number(index)].id;changes.clear();$("[name=menu]").value="";
                renderRoles();renderMenus();$(".rm-groups").scrollTop=0;return;
            }
            if(a==="reset")return applySet([]);
            if(a==="enable"||a==="disable"){
                matching.forEach(i=>changes.set(i.key,a==="enable"));return renderMenus();
            }
            if(a==="save"||a==="preview")return preview(a==="save");
            if(a==="confirm")return commit("apply",payload(role,plan.dirty));
            if(a==="copy")return modal("复制其他学校 · "+roleTitle(),`<label>来源学校<select name="source">
               ${options(model.schools.filter(s=>!selected.has(s.id)).map(s=>[s.id,schoolLabel(s)]),"请选择范围外的已授权学校")}</select></label>
               <small>复制来源学校已保存的本岗位菜单，确认保存前可继续调整。</small>`,btn("close","取消")+btn("use-copy","复制配置","rm-primary"));
            if(a==="use-copy"){
                const id=$("[name=source]").value;
                if(!id)return $("[name=source]").focus();
                return applySet(model.saved.find(r=>r.school===id&&r.role===role)?.denied||[]);
            }
            if(a==="templates")return templatePicker();
            if(a==="use"||a==="delete"){
                const value=$("[name=saved]").value;
                if(!value)return $("[name=saved]").focus();
                const t=templates()[Number(value)];
                if(a==="use")return applySet(t.denied);
                if(window.confirm("删除这个模板？已配置的学校将保持不变。"))return commit("template",{role,title:t.title,version:t.version,remove:true});
            }
            if(a==="store"){
                const title=$("[name=title]").value.trim();
                if(!title)return $("[name=title]").focus();
                if(plan.items.some(i=>tick(plan.enabled.get(i.key),selected.size)==="some"))return window.alert("请先选择配置一致的学校。");
                const version=templateVersion(title);
                if(version&&!window.confirm("确认更新同名模板？"))return;
                return commit("template",{role,title,denied:plan.rows[0].denied,version});
            }
        });
        wrapper.refreshRoleMenus=load;
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.refreshRoleMenus();
})();
