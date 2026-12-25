(() => {
    "use strict";
    const names={classes:"班级与教师", students:"学生名册", families:"家长关联"};
    const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
    const btn=(op,text,cls="",off=false)=>`<button type="button" class="${cls}" data-sync="${op}" ${off?"disabled":""}>${esc(text)}</button>`;
    const options=(entries,value)=>entries.map(([id,label])=>`<option value="${esc(id)}" ${value===id?"selected":""}>${esc(label)}</option>`).join("");
    function choices(r,local) {
        if(r.choices)return Object.entries(r.choices);
        const matches=local.filter(b=>!r.old||b===r.old).map(b=>["link:"+b,b]);
        if(!r.old&&!r.missing&&!r.target)matches.unshift(["new","新建供餐班级"]);
        if(r.missing)matches.length=0;
        if(r.old)matches.push(["detach","解除关联，保留班级"]);
        return matches;
    }
    function suggested(r) {
        if(r.status==="推荐关联")return "link:"+r.target;
        if(r.status==="待新增")return "new";
        return "";
    }
    function conflicts(selected) {
        const links=Object.values(selected).filter(v=>v.startsWith("link:"));
        return new Set(links).size!==links.length;
    }
    if(typeof module!=="undefined")module.exports={choices,suggested,conflicts,options};
    frappe.tjySchoolSync=(host,company,d,refresh)=>{
        let mode="classes",group="",year="",data=null,selected={},active="",busy=false,notice="",query="";
        let revision=d.revision;
        const el=s=>host.querySelector(s);
        const groups=()=>data.groups.filter(g=>g.active);
        const current=()=>groups().find(g=>g.key===group);
        const alive=()=>host.isConnected;
        async function load(action,extra={}) {
            if(busy||!alive())return;
            busy=true;
            host.setAttribute("aria-busy","true");
            host.inert=true;
            const msg=action==="overview"?"正在读取本园设置…":action==="preview"?"正在从钉钉只读获取资料…":"正在重新核对并保存…";
            if(el(".sc-note"))el(".sc-note").textContent=msg;
            else host.textContent=msg;
            try {
                const result=(await frappe.call({method:"tongjianyun.tongjianyun_integrations.school_sync."+action,
                    type:"POST",silent:true,args:{company,revision,year,...(action==="overview"?{}:{group,mode}),...extra}})).message;
                if(!alive())return;
                data=result;
                revision=result.revision;
                year=result.year;
                selected={};query="";
                if(!current())group=groups()[0]?.key||"";
                active=result.rows?.[0]?.key||group;
                notice=result.message||(result.rows?"已读取钉钉数据，仅预览。勾选并确认后才会写入。":"");
                render();
            } catch(e) {
                if(!alive())return;
                let reason="读取失败，请刷新后重试。";
                try {reason=JSON.parse(JSON.parse(e._server_messages)[0]).message||reason;}catch{}
                if(!el(".sc-note")||action==="overview")host.innerHTML='<div class="ti-note sc-note"></div>'+btn("refresh","重新读取");
                el(".sc-note").textContent=reason;
            } finally {busy=false;host.inert=false;host.removeAttribute("aria-busy");}
        }
        function render(){
            const rows=data.rows;
            host.innerHTML=`<div class="sc-source"><div><small>钉钉来源</small><strong>${esc(d.title)}</strong></div>
                <span>→</span><div><small>接收学校</small><strong>${esc(company)}</strong></div>
                <select data-field="year" aria-label="学年">${options(Object.entries(data.years).map(([k,v])=>[k,v.name]),year)}</select>
                ${btn("preview",rows?"重新预览":"读取钉钉"+(mode==="classes"?"班级":names[mode]),"ti-main",mode!=="classes"&&!group)}</div>
                <div class="sc-tabs">${Object.entries(names).map(([key,title])=>btn("mode-"+key,title,key===mode?"on":"")).join("")}
                ${mode!=="classes"?`<select aria-label="已关联班级" data-field="group">${options(groups().map(g=>[g.key,g.target]),group)}</select>`:""}
                <span></span>${btn("open","人员快速开通","",!d.synced_at)}</div>
                <div class="sc-note" role="status">${esc(notice||(!group&&mode!=="classes"?"请先在「班级与教师」确认本学年班级。":
                    mode==="classes"?"只读预览班级与教师。已确认的任教关系会用于开通账号时建议班级。":
                    mode==="students"?"按班读取学生。转班和毕业只更新当前名册，保留历史考勤。":"仅为已关联学生核对家长。不会开通账号或发出邀请。"))}</div>
                <div class="sc-body"></div><div class="sc-foot"></div>`;
            const body=el(".sc-body");
            if(!rows){
                body.innerHTML=mode!=="classes"?
                    `<div class="ti-empty">${group?"已选择 "+esc(current().target)+"，点击右上方按钮预览。":"请先关联有效班级。"}${btn("mode-classes","查看班级")}</div>`:
                    `<div class="sc-saved"><strong>已关联 ${data.groups.length} 个班级 · 本园可用 ${data.local.length} 个班级</strong>
                    ${data.groups.map(g=>`<div><b>${esc(g.name)}</b><small>${esc(g.path)}</small><span>→　${esc(g.target)}</span>
                    <span>${g.active?g.count+" 条任教建议":"请核对有效期"}</span>
                    ${btn("students-"+g.key,"学生名册","",!g.active)}${btn("staff-"+g.key,"任教人员","",!g.count||!d.synced_at||!g.active)}</div>`).join("")||
                    '<div class="ti-empty">尚未关联班级。点击「读取钉钉班级」查看匹配建议。</div>'}</div>`;
                return;
            }
            if(!rows.length){
                body.innerHTML='<div class="ti-empty">钉钉未返回该范围的记录，请核对应用可见范围。现有资料保持不变。</div>';return;
            }
            const n=state=>rows.filter(r=>r.status===state).length;
            const summary=mode==="classes"?`推荐关联 ${n("推荐关联")}　待新增 ${n("待新增")}　已关联 ${n("已关联")}　待核对 ${rows.length-n("推荐关联")-n("已关联")-n("待新增")}`:
                `已关联 ${n("已关联")}　可办理 ${rows.filter(r=>Object.keys(r.choices).length).length}`;
            body.innerHTML=`<div class="sc-actions"><b>共 ${rows.length} ${mode==="classes"?"班":"条"}</b><small>${summary}</small>
                <input type="search" placeholder="搜索班级或姓名" aria-label="搜索班级或姓名" data-field="keyword">
                ${n("推荐关联")?btn("recommend","勾选推荐关联"):""}${n("待新增")?btn("create","勾选待新增"):""}</div>
                <div class="sc-list"></div>`;
            draw();
        }
        function picker(r) {
            const opts=choices(r,data.local);
            if(!opts.length)return "<small>无需操作</small>";
            return `<select data-pick="${esc(r.key)}" aria-label="${esc(r.name)}的处理方式">${options([["","暂不处理"],...opts],selected[r.key]||"")}</select>`;
        }
        const visible=()=>data.rows.filter(r=>[r.path,r.name,r.student,r.status,...(r.teachers||[]).map(t=>t.name)].join(" ").includes(query));
        function draw(){
            const rows=visible();
            const list=el(".sc-list");
            if(!rows.length)list.innerHTML='<div class="ti-empty">没有匹配的结果</div>';
            else if(mode==="classes"){
                const r=rows.find(x=>x.key===active)||rows[0];
                active=r.key;
                const paths=new Map();
                for(const row of rows){
                    if(!paths.has(row.path))paths.set(row.path,[]);
                    paths.get(row.path).push(row);
                }
                const scroll=el(".sc-tree")?.scrollTop||0;
                list.innerHTML=`<div class="sc-columns"><div class="sc-tree">
                ${Array.from(paths,([path,items])=>`<small>${esc(path||"未分年级")}</small>${items.map(t=>
                    btn("pick-"+t.key,(selected[t.key]?"✓ ":"")+t.name+"　"+t.status,t.key===active?"on":"")).join("")}`).join("")}</div>
                <div class="sc-detail"><div><strong>${esc(r.name)}</strong>　<span class="ti-label">${esc(r.status)}</span></div>
                <small>${esc(r.path)}${r.old?"　原关联 "+esc(r.before)+" → "+esc(r.old):""}</small>
                <div class="sc-control"><b>本园班级</b>${picker(r)}${r.target&&!selected[r.key]?btn("adopt","使用 "+r.target):""}</div>
                ${r.target&&!selected[r.key]?"<small>建议关联至 "+esc(r.target)+"</small>":""}
                <b>任教人员 · ${r.teachers.length}</b>
                ${r.teachers.map(t=>`<div class="sc-teacher"><strong>${esc(t.name)}</strong><span>${t.adviser?"班主任":"任课教师"}</span>
                <small>${t.matched?"可推荐分班":"请核对内部通讯录"}</small></div>`).join("")||"<small>未读取到任教人员，不推定班主任。</small>"}
                ${r.previous.length?`<p>本次不再建议 · ${esc(r.previous.join("、"))}。请单独核对其现有权限。</p>`:""}
                ${r.old&&!r.missing&&r.target?`<div class="sc-actions">${btn("students-"+r.key,"学生名册")}${btn("staff-"+r.key,"任教人员","",!d.synced_at)}</div>`:""}
                </div></div>`;
                el(".sc-tree").scrollTop=scroll;
            }else{
                const top=el(".sc-scroll")?.scrollTop||0;
                list.innerHTML=`<div class="sc-scroll"><table><thead><tr><th>${mode==="students"?"学生姓名":"家长姓名"}</th>
                ${mode==="families"?"<th>学生 / 关系</th>":""}<th>匹配情况</th><th>处理方式</th></tr></thead><tbody>
                ${rows.map(r=>`<tr class="${selected[r.key]?"on":""}"><td>${esc(r.name)}</td>
                ${mode==="families"?`<td>${esc(r.student)} · ${esc(r.relation)}</td>`:""}<td>${esc(r.status)}</td><td>${picker(r)}</td></tr>`).join("")}</tbody></table></div>`;
                el(".sc-scroll").scrollTop=top;
            }
            const n=Object.keys(selected).length;
            el(".sc-foot").innerHTML=`<strong>已选 ${n} 项</strong>${btn("clear","取消选择","",!n)}
            <small>${conflicts(selected)?"同一档案只能关联一次，请核对。":"只保存选中项，不改变账号、角色和权限。"}</small>
            ${btn("confirm","核对并确认","ti-main",!n||conflicts(selected)||n>200)}`;
        }
        function confirmChanges(){
            const changes=data.rows.filter(r=>selected[r.key]).map(r=>{
                const desc=choices(r,data.local).find(([v])=>v===selected[r.key])?.[1];
                return `<li>${esc(r.name)}${r.student?" · "+esc(r.student)+" "+esc(r.relation):""} → ${esc(desc)}</li>`;
            });
            const caution=Object.values(selected).includes("graduate")?"<p>毕业将停用学生供餐档案，请确认学生已毕业且并非转班或权限变化。</p>":"";
            const snapshot={...selected}, stamp=data.stamp;
            const text=`<p>钉钉来源　${esc(d.title)}<br>接收学校　<b>${esc(company)}</b><br>${esc(data.years[year].name)}
                ${mode!=="classes"?" · "+esc(current().target):""}</p>${caution}
                <div style="max-height:36vh;overflow:auto"><ol>${changes.join("")}</ol></div>
                <p>确认办理以上 ${changes.length} 项？不会开通账号、调整权限或发出邀请。</p>`;
            frappe.confirm(text,()=>{
                if(alive()&&data?.stamp===stamp)load("apply",{stamp,selections:JSON.stringify(snapshot),confirm:company});
            });
        }
        function change(fn){
            if(Object.keys(selected).length)frappe.confirm("切换将清除尚未保存的选择，是否继续？",()=>{if(alive())fn();});
            else fn();
        }
        function switchTo(next,key=group){
            change(()=>{mode=next;group=key;selected={};data.rows=null;notice="";query="";render();});
        }
        host.addEventListener("click",ev=>{
            const op=ev.target.closest("[data-sync]")?.dataset.sync;
            if(!op||busy)return;
            if(op==="refresh")return refresh();
            if(op==="preview")return change(()=>load("preview"));
            if(op.startsWith("mode-"))return switchTo(op.slice(5));
            if(op.startsWith("students-"))return switchTo("students",op.slice(9));
            if(op==="open"||op.startsWith("staff-")){
                const batch=groups().find(g=>g.key===op.slice(6))?.target||"";
                return frappe.tjyOpenProvisioning(company,{batch,refresh});
            }
            if(op==="confirm")return confirmChanges();
            if(op==="clear")selected={};
            if(op.startsWith("pick-"))active=op.slice(5);
            if(op==="adopt")selected[active]="link:"+data.rows.find(r=>r.key===active).target;
            if(op==="create"||op==="recommend"){
                for(const r of visible()){
                    const value=suggested(r);
                    if(value&&(value==="new")===(op==="create")&&!selected[r.key])selected[r.key]=value;
                }
                el(".sc-note").textContent="已按当前搜索结果选择，请核对后确认。";
            }
            draw();
        });
        host.addEventListener("input",ev=>{
            if(ev.target.dataset.field==="keyword"){query=ev.target.value.trim();draw();}
        });
        host.addEventListener("change",ev=>{
            ev.stopPropagation();
            const {value,dataset:{field,pick}}=ev.target;
            if(field==="year"){ev.target.value=year;return change(()=>{year=value;group="";mode="classes";load("overview");});}
            if(field==="group"){ev.target.value=group;return switchTo(mode,value);}
            if(pick){
                if(value)selected[pick]=value;
                else delete selected[pick];
                draw();
            }
        });
        load("overview");
    };
})();
