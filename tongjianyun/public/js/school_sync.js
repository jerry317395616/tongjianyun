(() => {
    "use strict";
    const names={classes:"班级与教师", students:"学生名册", families:"家长关联"};
    const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
    const options=(entries,value)=>entries.map(([id,label])=>`<option value="${esc(id)}" ${value===id?"selected":""}>${esc(label)}</option>`).join("");
    const btn=(op,text,cls="",key="",disabled=false)=>`<button type="button" class="${cls}" data-sync="${op}" data-key="${esc(key)}" ${disabled?"disabled":""}>${esc(text)}</button>`;
    const field=(key,title,entries,value)=>`<select aria-label="${title}" data-field="${key}">${options(entries,value)}</select>`;
    const count=o=>Object.keys(o).length;
    const statuses=["全部班级","已关联","推荐关联","待新增","待核对"];
    const status=r=>statuses.slice(1,4).includes(r.status)?r.status:"待核对";
    const approved=r=>r.old&&r.target&&!r.missing;
    const title=r=>r.name+(r.student?" · "+r.student+" "+r.relation:"");
    const labelOf=(r,v,local)=>choices(r,local).find(pair=>pair[0]===v)?.[1]||"";
    function choices(r,local) {
        if(r.choices)return Object.entries(r.choices);
        const list=r.missing?[]:local.filter(b=>!r.old||b===r.old).map(b=>["link:"+b,b]);
        if(!r.old && r.status==="待新增"){
            if(r.standard)list.unshift(["new","新建 · "+r.standard]);
            if(r.original&&r.original!==r.standard)list.push(["original","原名新建 · "+r.original]);
        }
        if(r.rename)list.push(["rename","统一为 "+r.rename]);
        if(r.old)list.push(["detach","解除关联，保留班级"]);
        return list;
    }
    function suggested(r,style="standard"){
        if(r.status==="推荐关联")return "link:"+r.target;
        if(r.status==="待新增")return style==="original"&&r.original&&r.original!==r.standard?"original":"new";
        return "";
    }
    function conflicts(selected) {
        const links=Object.values(selected).filter(v=>v.startsWith("link:"));
        return new Set(links).size!==links.length;
    }
    function filtered(rows,f) {
        return rows.filter(r=>(!f.grade||r.grade===f.grade||r.batch===f.grade)
            &&(!f.status||(r.choices?r.status:status(r))===f.status)
            &&(!f.search||[r.name,r.target,r.batch,r.path,r.student,r.standard,...(r.teachers||[]).map(t=>t.name)]
                .join(" ").toLowerCase().includes(f.search.trim().toLowerCase())));
    }
    function retained(previous,next,picks,saved={}){
        const before=new Map(previous.map(r=>[r.key,r]));
        const kept={};
        for(const row of next.rows) {
            const k=row.key, old=before.get(k), v=picks[k];
            if(!v || saved[k] || !old || row.status!==old.status || row.name!==old.name ||
                row.target!==old.target || row.old!==old.old || row.student!==old.student)continue;
            if(labelOf(row,v,next.local)===labelOf(old,v,next.local)&&labelOf(row,v,next.local))kept[k]=v;
        }
        return kept;
    }
    function quickPlan(rows,style){
        return Object.fromEntries(rows.map(r=>[r.key,suggested(r,style)]).filter(([,v])=>v));
    }
    if(typeof module!=="undefined")module.exports={choices,suggested,conflicts,options,filtered,retained,quickPlan};
    frappe.tjySchoolSync=(host,company,d,refresh,entry={})=>{
        let mode=Object.hasOwn(names,entry.mode)?entry.mode:"classes";
        let year=entry.year||"", revision=d.revision, home, data, selected={}, scope=entry.keys||[], busy=false;
        let style="standard", message="", failed=false, classTop=0, classFilters, auto=false;
        const emptyFilter=()=>({search:"",grade:"",status:""});
        let filter=emptyFilter();
        const el=s=>host.querySelector(s);
        const available=()=>data.local.filter(b=>!data.groups.some(g=>g.target===b));
        const classes=()=>mode==="classes";
        const groups=()=>home?.groups.filter(g=>g.active&&(!home.rows||home.rows.some(
            r=>r.key===g.key&&approved(r)&&r.status!=="名称或年级变更"
        )))||[];
        const rows=()=>data?.rows||[];
        const visible=()=>filtered(rows(),filter);
        const active=()=>host.isConnected;
        const panel=host.closest(".tjy-integrations");
        const setBusy=value=>{
            busy=value;
            host.setAttribute("aria-busy",String(busy));
            if(panel&&active())panel.inert=busy&&!auto;
            pendingControls();
        };
        function pendingControls(){
            for(const b of host.querySelectorAll("[data-pending]")){
                b.disabled=false;
                b.removeAttribute("data-pending");
            }
            if(!busy)return;
            for(const b of host.querySelectorAll('button[data-sync]:not(:disabled),select[data-field="year"]')){
                if(auto&&["status","clear-filter","clear","bulk"].includes(b.dataset.sync))continue;
                b.disabled=true;
                b.dataset.pending="1";
            }
        }
        function info(msg,error=false){
            message=msg;failed=error;
            const node=el(".sc-note");
            if(node){node.textContent=message;node.classList.toggle("sc-error",failed);}
        }
        function api(action,args={}){
            return frappe.call({method:"tongjianyun.tongjianyun_integrations.school_sync."+action,
                type:"POST",silent:true,args:{company,revision,year,...args}}).then(r=>r.message);
        }
        const args=()=>({mode,group:classes()?"":scope.join(",")});
        function reason(e){
            try{return JSON.parse(JSON.parse(e._server_messages)[0]).message||"请求失败";}catch{}
            return "读取未完成，请检查连接后重试。如刚提交过，请先刷新核对。";
        }
        async function load(action="preview",changes={}){
            if(busy||!active())return;
            const init=action==="overview", saving=action==="apply";
            const scroll=el(".sc-scroll")?.scrollTop??(classes()?classTop:0);
            auto=init||(!saving&&classes()&&!!data?.rows);
            setBusy(true);
            try{
                if(init){
                    const overview=await api("overview");
                    if(!active())return;
                    year=overview.year;
                    entry.onYear?.(year);
                    home=overview;
                    if(!classes()){
                        data=null;
                        scope=scope.filter(key=>groups().some(g=>g.key===key));
                        info("");
                        render();
                        if(!scope.length)return;
                        auto=false;
                        setBusy(true);
                        info("正在读取所选班级数据…");
                    }else{
                        data=overview;
                        info(overview.cached?"已显示上次结果，正在核对钉钉最新数据…":"正在读取钉钉班级与教师…");
                        render(scroll);
                    }
                }else info(saving?"正在核对最新数据并保存…":"正在读取钉钉数据…");
                const result=await api(saving?"apply":"preview",{...args(),
                    ...(saving?{stamp:data.stamp,selections:JSON.stringify(changes),confirm:company}:{})});
                if(!active())return;
                const left=retained(rows(),result,selected,changes);
                for(const [k,v] of Object.entries(left)){
                    if(classes()&&v.startsWith("link:")&&result.groups.some(g=>g.key!==k&&g.target===v.slice(5)))delete left[k];
                }
                const removed=Object.keys(selected).some(k=>!changes[k]&&!left[k]);
                const top=el(".sc-scroll")?.scrollTop??scroll;
                revision=result.revision;
                if(classes())home=result;
                else Object.assign(home,{revision,progress:result.progress,groups:result.groups});
                selected=left;data=result;
                info((result.message||"")+(removed?" 部分选择因资料变化已取消，请重新核对。":""),removed);
                render(top);
            }catch(e){
                if(!active())return;
                info(reason(e),true);
                if(!home||init&&!data?.rows)host.innerHTML=`<div class="sc-note sc-error">${esc(message)}</div>${btn("reset","重新读取")}`;
                else render(el(".sc-scroll")?.scrollTop??scroll);
            }finally{
                setBusy(false);auto=false;
            }
        }
        function switchMode(next,keys=[]){
            if(busy)return;
            if(classes()){classFilters=filter;classTop=el(".sc-scroll")?.scrollTop||0;}
            mode=next;
            filter=classes()?classFilters||emptyFilter():emptyFilter();
            selected={};info("");
            scope=keys;
            data=classes()?home:null;
            render(classes()?classTop:0);
            if(classes())load();
            else if(scope.length)load();
        }
        function discard(fn){
            if(!count(selected))return fn();
            frappe.confirm("切换将清除尚未保存的选择，是否继续？",()=>{if(active()&&!busy)fn();});
        }
        function steps(){
            const p=home.progress;
            const links=groups().length;
            const total=home.rows?.filter(r=>!r.missing).length;
            const totals={classes:total==null?links+" 已关联":links+" / "+total,students:p.students+" 人",
                families:p.families+" 条",staff:p.enabled+" / "+p.teachers};
            return Object.entries(d.can_provision===false?names:{...names,staff:"教师账号"}).map(([k,name],i)=>
                `<button type="button" class="sc-step ${mode===k?"on":""}" data-sync="mode" data-key="${k}" ${k==="staff"&&!d.synced_at?"disabled":""}>
                <span>${i+1}</span>${name}<b>${esc(totals[k])}</b></button>`).join("");
        }
        function render(scroll=0){
            const checked=data?.checked||home.checked;
            const n=home.rows?.filter(r=>r.rename).length;
            const hasRows=!!data?.rows;
            const source=`<div class="sc-source"><span>钉钉来源 <b>${esc(d.title)}</b>　→　接收学校 <b>${esc(company)}</b></span>
            ${field("year","学年",Object.entries(home.years).map(([k,v])=>[k,v.name]),year)}
            <small>${checked&&(classes()||data)?"读取于 "+esc(checked.slice(5,16)):""}</small>
            ${classes()||data?btn("refresh","刷新钉钉数据"):""}</div>`;
            const bar=classes()?`<div class="sc-counts">${statuses.map((s,i)=>{
                const amount=hasRows?(i?rows().filter(r=>status(r)===s):rows()).length:"—";
                return `<button type="button" class="sc-kpi ${filter.status===(i?s:"")?"on":""}" data-sync="status" data-key="${i?s:""}">${s}<b>${amount}</b></button>`;
            }).join("")}</div>`:groupPicker();
            const footer=hasRows?'<div class="sc-foot"></div>':"";
            host.innerHTML=source+`<div class="sc-steps">${steps()}</div>${bar}
              <div class="sc-note ${failed?"sc-error":""}" role="status">${esc(message)}</div>
              ${hasRows?`<div class="sc-tools">
              <input type="search" placeholder="${classes()?"查找班级、教师":"搜索姓名或班级"}" data-field="search" aria-label="搜索" value="${esc(filter.search)}">
              <div class="sc-filters"></div><div class="sc-actions">
              ${classes()?field("style","新增班级命名",[["standard","标准班名"],["original","保留钉钉原名"]],style)
                +(n?btn("rename","统一名称 · "+n):"")+btn("quick","批量关联班级","ti-main"):
                btn("bulk",mode==="students"?"勾选待新增":"勾选可关联")}
              </div></div><div class="sc-scroll"></div>`:""}${footer}`;
            if(hasRows){
                drawFilters();
                draw(scroll);
            }else pendingControls();
        }
        function groupPicker(){
            if(!groups().length)return `<div class="sc-empty">请先在「班级与教师」关联本学年的有效班级。${btn("mode","返回班级","","classes")}</div>`;
            const chosen=groups().filter(g=>scope.includes(g.key));
            const text=chosen.length?chosen.length===1?chosen[0].target:"已选 "+chosen.length+" 个班级":"请选择本次要读取的班级";
            return `<div class="sc-scope"><b>${esc(text)}</b>${btn("scope",scope.length?"切换班级":"选择班级","ti-main")}
                <small>按所选班级读取${names[mode]}，仅在确认后保存。</small></div>`;
        }
        function drawFilters(){
            const unique=k=>[...new Set(rows().map(r=>r[k]).filter(Boolean))].map(x=>[x,x]);
            const types=classes()?statuses.slice(1).map(x=>[x,x]):unique("status");
            if(!types.some(([k])=>k===filter.status))filter.status="";
            if(!unique(classes()?"grade":"batch").some(([k])=>k===filter.grade))filter.grade="";
            el(".sc-filters").innerHTML=field("grade",classes()?"年级":"班级",[["",classes()?"全部年级":"全部班级"],...unique(classes()?"grade":"batch")],filter.grade)
                +field("status","状态",[["","全部状态"],...types],filter.status);
        }
        const def=r=>suggested(r,style)||(r.choices?.family?"family":"");
        const picked=r=>selected[r.key]||def(r);
        function pickOptions(r){
            const opts=choices(r,r.old?data.local:available());
            if(!opts.length)return "—";
            const v=picked(r);
            if(r.status==="已关联"&&!selected[r.key])return `<b>${esc(r.target)}</b>`;
            if(!def(r))opts.unshift(["","选择处理方式"]);
            return `<select data-pick="${esc(r.key)}" aria-label="${esc(r.name)}的处理方式">${options(opts,v)}</select>`;
        }
        function line(r){
            const v=picked(r),k=r.key;
            const tick=`<td><input type="checkbox" aria-label="选择${esc(r.name)}" data-check="${esc(k)}" ${selected[k]?"checked":""} ${!v?"disabled":""}></td>`;
            const badge=`<td><span class="sc-badge ${r.status==="已关联"?"ok":def(r)?"ready":"review"}">${esc(r.status)}</span></td>`;
            const controls=`<td>${pickOptions(r)}</td>`;
            const op=v?btn("single",v==="detach"?"解除":v==="new"||v==="original"?"新增":v==="move"?"转班":v==="graduate"?"毕业":v==="rename"?"改名":r.old?"更新":"关联","sc-link",k):"";
            const left=`<tr class="${selected[k]?"is-picked":""}">${tick}`;
            if(!classes())return left+`<td>${esc(r.name)}</td>${mode==="families"?`<td>${esc(r.student)} · ${esc(r.relation)}</td>`:""}
                <td>${esc(r.batch||groups().find(g=>g.key===scope[0])?.target)}</td>${badge}${controls}<td>${op||"—"}</td></tr>`;
            return left+`<td>${btn("details",r.name,"sc-link bold",k)}</td><td>${esc(r.grade||"—")}</td>${controls}
                <td>${r.teachers.length?btn("teachers",r.teachers.length+" 人","sc-link",k):"—"}</td>${badge}
                <td><div class="sc-row-actions">${op}${btn("details",approved(r)?"查看":"详情","sc-link",k)}
                ${r.old?btn("detach","解除","sc-link muted",k):""}</div></td></tr>`;
        }
        function draw(top){
            const node=el(".sc-scroll");
            if(!node)return;
            const list=visible();
            const selectable=list.filter(picked);
            const all=selectable.length&&selectable.every(r=>selected[r.key]);
            const headers=classes()?["钉钉班级","年级","童健云班级","教师","状态","操作"]:
                [mode==="families"?"家长":"学生",...(mode==="families"?["学生 / 关系"]:[]),"本园班级","状态","处理方式","操作"];
            const y=top??node.scrollTop, x=node.scrollLeft;
            node.innerHTML=`<table><thead><tr><th><input type="checkbox" data-all aria-label="选择当前可处理项" ${all?"checked":""} ${selectable.length?"":"disabled"}></th>
                ${headers.map(h=>`<th>${h}</th>`).join("")}</tr></thead><tbody>${list.map(line).join("")}</tbody></table>
                ${!list.length?`<div class="sc-empty">${rows().length?"没有符合筛选条件的记录。":"钉钉未返回该范围的记录。"}${rows().length?btn("clear-filter","清除筛选"):""}</div>`:""}`;
            node.scrollTop=y;node.scrollLeft=x;
            const n=count(selected),dup=conflicts(selected);
            const next=classes()?"students":mode==="students"?"families":"staff";
            const nextText=classes()?"下一步 · 学生名册":mode==="students"?"下一步 · 家长关联":"教师账号";
            const hint=dup?"同一班级或档案只能关联一次。":n>200?"请每次选择不超过 200 项。":!n&&classes()?"一键同步只处理推荐关联和待新增。":"";
            el(".sc-foot").innerHTML=`<strong>已选 ${n} 项</strong><small>共 ${list.length} 项</small>
                ${n?btn("clear","取消选择","sc-link"):""}<small>${hint}</small><span></span>
                ${n?btn("save","确认同步 "+n+" 项","ti-main","",dup||n>200):btn("mode",nextText,"",next,next==="staff"?(!d.synced_at||d.can_provision===false):!groups().length)}`;
            const rename=el('[data-sync="rename"]');
            if(rename){
                const total=list.filter(r=>r.rename).length;
                rename.hidden=!total;
                rename.textContent="统一名称 · "+total;
            }
            const quick=el('[data-sync="quick"]');
            if(quick){
                quick.removeAttribute("data-pending");
                const eligible=count(quickPlan(list,style));
                quick.disabled=!eligible;
                quick.textContent=eligible?"一键同步 · "+eligible:"一键同步";
            }
            pendingControls();
        }
        function confirmChanges(changes){
            const keys=count(changes);
            if(!keys || keys>200 || conflicts(changes))return info("请核对重复选择，每次可确认 1 至 200 项。",true);
            const totals={};
            const lines=rows().filter(r=>changes[r.key]).map(r=>{
                const v=changes[r.key],desc=labelOf(r,v,data.local);
                const action=({new:"新增",original:"新增",rename:"统一名称",detach:"解除",graduate:"毕业",move:"转班",family:"关联家长"})[v]||"关联或更新";
                totals[action]=(totals[action]||0)+1;
                return `<li>${esc([r.batch,v==="rename"?r.old:title(r)].filter(Boolean).join(" · "))} → ${esc(desc)}</li>`;
            });
            const warning=totals["毕业"]?"毕业会停用供餐档案，请先核实学生已毕业。":totals["统一名称"]?"更名将同步更新本园班级引用。不会合并班级。":"";
            const stamp=data.stamp;
            const summary=Object.entries(totals).map(([name,n])=>name+" "+n+" 项").join("，");
            frappe.confirm(`<p>钉钉来源　${esc(d.title)}<br>接收学校　<b>${esc(company)}</b><br>${esc(home.years[year].name)}
                ${!classes()&&scope.length===1?" · "+esc(groups().find(g=>g.key===scope[0])?.target):""}</p>
                <b>${esc(summary)}</b><div style="max-height:35vh;overflow:auto;margin:10px 0"><ol>${lines.join("")}</ol></div>
                <p>${warning}确认办理以上 ${keys} 项？不会开通账号、调整权限或发送邀请。</p>`,
                ()=>{if(active()&&data?.stamp===stamp)load("apply",changes);});
        }
        function drawer(heading,html){
            const box=document.createElement("dialog");
            box.className="sc-drawer";
            box.setAttribute("aria-label",heading);
            box.innerHTML=`<div class="sc-title"><b>${esc(heading)}</b>${btn("close","关闭")}</div>${html}`;
            host.append(box);
            box.addEventListener("close",()=>box.remove(),{once:true});
            box.showModal();
            return box;
        }
        function chooseGroups(){
            const valid=groups();
            if(!valid.length)return;
            const box=drawer("选择班级 · "+names[mode],`<div class="sc-scope">
                ${btn("select-groups","全选")}${btn("unselect-groups","清空")}</div>
                <div class="sc-group-list">${valid.map(g=>`<label><input type="checkbox" data-group="${esc(g.key)}" ${scope.includes(g.key)?"checked":""}>
                ${esc(g.target)}<small>${esc(g.path)}</small></label>`).join("")}</div>
                <div class="sc-end">${btn("read","读取所选班级","ti-main")}</div>`);
            box.querySelector('[data-sync="read"]').disabled=!scope.length;
        }
        async function details(r,teachersOnly){
            const canRead=approved(r)&&r.status!=="名称或年级变更";
            const box=drawer(r.name+" · 班级详情",`<small>${esc(r.path)}</small>
                <p>童健云班级　<b>${esc(r.old||"尚未关联")}</b></p>
                <div class="sc-scope"><b>任教人员 · ${r.teachers.length} 人</b>${canRead&&d.can_provision!==false&&d.synced_at&&r.teachers.some(t=>t.matched)?btn("open","人员快速开通","",r.key):""}</div>
                ${r.teachers.map(t=>`<div class="sc-person"><b>${esc(t.name)}</b>${t.adviser?"班主任":"任课教师"}<small>${t.matched?"已匹配内部人员":"待核对"}</small></div>`).join("")||"<p>未读取到任教人员。</p>"}
                ${r.previous.length?`<p>请核对原教师权限 · ${esc(r.previous.join("、"))}</p>`:""}
                ${!canRead?"<p>请先确认本班关联，再读取学生名册。</p>":
                    `<div class="sc-scope">${btn("roster","学生名册","",r.key)}${btn("parents","家长关联","",r.key)}</div>
                      <div class="sc-preview"></div>`}`);
            if(teachersOnly||!canRead)return;
            const area=box.querySelector(".sc-preview");
            area.textContent="正在读取钉钉本班学生…";
            try{
                const plan=await api("preview",{mode:"students",group:r.key});
                if(!box.open)return;
                area.innerHTML=`<b>学生名册 · ${plan.rows.length} 条</b>`+plan.rows.map(s=>`<div class="sc-person">${esc(s.name)}<small>${esc(s.status)}</small></div>`).join("");
            }catch(e){area.textContent=reason(e);}
        }
        function switchTo(next,keys=[]){
            discard(()=>{
                if(next==="staff")return d.can_provision!==false&&frappe.tjyOpenProvisioning(company,{refresh});
                if(entry.navigate && mode!==next)return entry.navigate(next,keys);
                switchMode(next,keys);
                if(!classes()&&!keys.length&&groups().length)chooseGroups();
            });
        }
        function bulk(list){
            const result={...selected};
            for(const r of list){
                if(count(result)>=200)break;
                if(!result[r.key]&&picked(r))result[r.key]=picked(r);
            }
            selected=result;
            if(list.some(r=>picked(r)&&!selected[r.key]))info("每次最多勾选 200 项，保存后可继续处理。");
            draw();
        }
        host.addEventListener("click",e=>{
            const hit=e.target.closest("[data-sync]");
            if(!hit)return;
            const {sync:op,key}=hit.dataset,box=hit.closest("dialog");
            if(op==="close")return box.close();
            if(busy&&(!auto||!["status","clear-filter","clear","bulk"].includes(op)))return;
            if(op==="reset")return refresh();
            if(op==="refresh")return failed&&message.includes("已变化")?discard(refresh):load();
            if(op==="mode")return key===mode?(!classes()&&groups().length?chooseGroups():undefined):switchTo(key);
            if(op==="scope")return chooseGroups();
            if(op.endsWith("-groups")){
                for(const input of box.querySelectorAll("[data-group]"))input.checked=op==="select-groups";
                box.querySelector('[data-sync="read"]').disabled=op!=="select-groups";
                return;
            }
            if(op==="read"){
                const keys=Array.from(box.querySelectorAll("[data-group]:checked"),i=>i.dataset.group);
                if(!keys.length)return;
                box.close();
                return switchTo(mode,keys);
            }
            if(op==="status"||op==="clear-filter"){
                if(op==="status")filter.status=key;
                else filter=emptyFilter();
                return render(0);
            }
            if(op==="clear"){selected={};return draw();}
            if(op==="save")return confirmChanges({...selected});
            if(op==="bulk")return bulk(visible().filter(r=>def(r)));
            if(op==="quick"){
                const plan=quickPlan(visible(),style);
                if(Object.keys(plan).some(k=>selected[k]&&selected[k]!==plan[k])){
                    return info("部分班级已手动指定处理方式，请使用下方「确认同步」或先取消选择。",true);
                }
                return confirmChanges(plan);
            }
            if(op==="rename")return confirmChanges(Object.fromEntries(visible().filter(r=>r.rename).map(r=>[r.key,"rename"])));
            const row=rows().find(r=>r.key===key);
            if(!row)return;
            if(op==="single")return confirmChanges({[key]:picked(row)});
            if(op==="detach")return confirmChanges({[key]:"detach"});
            if(op==="teachers"||op==="details")return details(row,op==="teachers");
            if(box)box.close();
            if(op==="open"&&d.can_provision!==false)return discard(()=>frappe.tjyOpenProvisioning(company,{batch:row.target,refresh}));
            if(op==="roster"||op==="parents")return switchTo(op==="roster"?"students":"families",[key]);
        });
        host.addEventListener("input",e=>{
            if(e.target.dataset.field==="search"){filter.search=e.target.value;draw(0);}
        });
        host.addEventListener("change",e=>{
            e.stopPropagation();
            const input=e.target,{field:prop,pick,check,group}=input.dataset, v=input.value;
            if(prop==="year"){
                input.value=year;
                if(busy)return;
                return discard(()=>{
                    year=v;home=data=null;scope=[];classFilters=null;classTop=0;
                    filter=emptyFilter();selected={};host.textContent="正在切换学年…";load("overview");
                });
            }
            if(prop==="style"){
                style=v;
                for(const row of rows())if(["new","original"].includes(selected[row.key]))selected[row.key]=def(row);
                return draw();
            }
            if(prop==="grade"||prop==="status"){
                filter[prop]=v;
                return render(0);
            }
            if(group){
                const box=input.closest("dialog");
                box.querySelector('[data-sync="read"]').disabled=!box.querySelector("[data-group]:checked");
                return;
            }
            if(input.hasAttribute("data-all")){
                if(input.checked)return bulk(visible());
                for(const row of visible())delete selected[row.key];
            }else if(pick){
                if(v)selected[pick]=v;else delete selected[pick];
            }else if(check){
                const row=rows().find(r=>r.key===check);
                if(input.checked)selected[check]=def(row);else delete selected[check];
            }else return;
            draw();
        });
        load("overview");
        return {discard};
    };
})();
