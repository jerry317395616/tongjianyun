(()=>{
    "use strict";
    const route="regional-home";
    const fields={
        quality:["档案完整率","已填必填项 / 全部必填项","数据完整性"],
        closed:["本周执行率","已核实日结或交接 / 本周截至今日应核对数","数据运行"],
        resolved:["整改完成率","已销项 / 全部未作废整改记录","数据运行"],
    };
    const sum=(rows,field)=>rows.reduce((n,r)=>n+(r[field]||0),0);
    const known=(rows,field)=>rows.some(r=>r[field]!=null)?sum(rows,field):null;
    const percent=(n,d)=>n==null||!d?null:100*n/d;
    function totals(rows){
        const workforce=rows.map(s=>s.workers).filter(Boolean);
        const visits=rows.map(s=>s.visits).filter(Boolean);
        return {sites:sum(rows,"sites"),students:known(rows,"students"),enrolled:rows.filter(s=>s.students!=null).length,
            workers:known(workforce,"count"),workerSchools:workforce.length,
            serving:rows.filter(s=>s.people>0).length,people:known(rows,"people"),
            visits:visits.length,required:sum(visits,"required"),done:sum(visits,"done"),unknown:sum(visits,"unknown")};
    }
    function ranking(rows,type,count){
        return rows.map(s=>{
            const [n,d]=type==="quality"?[s.complete,count]:type==="closed"?[s.closed,s.expected]:[s.resolved,s.issues];
            return {school:s,n,d,rate:percent(n,d)};
        }).filter(r=>r.rate!=null).sort((a,b)=>b.rate-a.rate||a.school.title.localeCompare(b.school.title,"zh"));
    }
    function tasks(schools,count,admin){
        const list=[];
        for(const s of schools){
            const put=(group,level,n,label,unit,to,filter="")=>{
                if(n>0)list.push({group,level,n,label,unit,to,filter,school:s});
            };
            put("risk",2,s.complaints?.late,"投诉逾期未结","件","投诉督办","逾期未结");
            put("task",1,s.complaints?.pending,"投诉待办结","件","投诉督办","期限内未结");
            put("risk",2,s.workers?.expired,"健康证已过期","人","健康证监管","已过期");
            put("risk",2,s.workers?.checks,"今日晨午检异常","条","晨午检记录","abnormal");
            put("risk",2,s.late,"整改已逾期","项","数据运行");
            put("risk",1,s.workers?.soon,"健康证即将到期","人","健康证监管","即将到期");
            put("risk",1,s.samples,"本周实供餐次缺留样","餐次","数据运行");
            put("risk",1,s.missing,"本周日结或交接逾期未核实","项","数据运行");
            put("task",1,s.pending-s.late,"整改待跟进","项","数据运行");
            put("task",1,s.visits?.pending,admin?"今日陪餐预约待审核":"今日预约待学校审核","项","陪餐预约","待审核");
            put("task",1,s.visits?.required-s.visits?.done,"今日待补陪餐记录","餐次","陪餐执行分析","缺陪餐");
            put("task",0,s.visits?.unknown,"今日陪餐规则待核对","餐次","陪餐执行分析","规则待核对");
            put("task",0,s.expected-s.closed-s.missing,"今日待核实日结或交接","项","数据运行");
            if(s.complete!=null)put("task",0,count-s.complete,"学校档案待完善","项","数据完整性");
        }
        return list.sort((a,b)=>b.level-a.level||b.n-a.n||a.school.title.localeCompare(b.school.title,"zh"));
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={totals,ranking,tasks};
    if(typeof frappe==="undefined")return;
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"监管首页",single_column:true});
        const root=document.createElement("section");
        root.className="rh-home";
        page.main.empty().append(root);
        const $=q=>root.querySelector(q);
        const esc=v=>frappe.utils.escape_html(String(v??""));
        const icon=name=>frappe.utils.icon(name,"sm");
        const fmt=n=>n==null?"—":n.toLocaleString("zh-CN");
        const pct=n=>n==null?"—":n.toFixed(1)+"%";
        const empty=(text,hint="")=>`<div class="rh-empty">${esc(text)}<small>${esc(hint)}</small></div>`;
        let records,active="",group="risk",sort="closed",epoch=0,links,actions;
        const jump=(to,html,cls="",school=active,extra={})=>{
            if(!links.has(to))return `<div class="${cls}">${html}</div>`;
            const id=actions.push({to,params:{school,...extra}})-1;
            return `<button type="button" data-jump="${id}" class="${cls}" title="打开${esc(to)}">${html}</button>`;
        };
        const stat=(label,value,unit,help,symbol,to,cls="",extra={})=>jump(to,`<span>${icon(symbol)}${label}</span>
            <strong>${fmt(value)}${value==null?"":`<i>${unit}</i>`}</strong><small>${esc(help)}</small>`,"rh-stat "+cls,active,extra);
        function render(){
            actions=[];
            const rows=records.schools.filter(s=>!active||s.company===active);
            const t=totals(rows),today=records.today;
            const todayOnly={start:today,end:today};
            const coverage=n=>n===rows.length?"覆盖全部所选学校":`已统计 ${n} / ${rows.length} 所学校`;
            const canVisit=t.visits>0&&links.has("陪餐执行分析");
            const companion=canVisit?stat("今日陪餐完成率",pct(percent(t.done,t.required)),"",
                (t.required?`已完成 ${t.done} / ${t.required} 餐次`:"暂无应陪餐依据")+
                    (t.unknown?` · ${t.unknown} 餐次待核对`:""),
                "utensils","陪餐执行分析","",{day:today}):"";
            const worker=t.workerSchools>0&&links.has("工勤人员档案")?stat("工勤人员",t.workers,"人",
                t.workers?coverage(t.workerSchools):"暂无已登记人员","users","工勤人员档案"):"";
            const entries=[
                ["学校管理","学校档案","school"],["人员与角色管理","人员管理","users"],["学校菜品档案","菜品监管","layers"],
                ["食谱成本分析","食谱成本","chart-bar"],["采购监管","采购看板","shopping-cart"],["健康证监管","健康证","shield-check"],["陪餐记录","陪餐记录","utensils"],
                ["数据运行","运行看板","list-checks"],["数据概览","数据概览","chart-bar"]
            ].filter(([to])=>links.has(to)).slice(0,6);
            const all=tasks(rows,records.fields,records.admin).filter(a=>links.has(a.to));
            const list=all.filter(r=>r.group===group);
            const scope=`${records.start} 至 ${today}`;
            const weekly={start:records.start,end:today};
            const tasksHTML=list.map(r=>jump(r.to,`<b class="rh-priority p${r.level}">${icon(r.level===2?"alert-triangle":r.level?"clock":"list-checks")}</b>
                <span>${esc(r.label)}<small>${esc(r.school.title)}</small></span>
                <em>${fmt(r.n)} ${r.unit}</em>${icon("chevron-right")}`,"rh-task",r.school.company,
                {filter:r.filter,day:today,...weekly,detail:true})).join("");
            const showQuality=links.has("数据完整性")&&rows.some(s=>s.complete!=null);
            if(!showQuality&&sort==="quality")sort="closed";
            const ranked=ranking(rows,sort,records.fields);
            let rank=0;
            const rankingHTML=ranked.map((r,i)=>{
                if(!i||ranked[i-1].rate!==r.rate)rank=i+1;
                const to=sort==="quality"&&r.rate===100?"学校管理":fields[sort][2];
                return jump(to,`<i>${rank}</i><span>${esc(r.school.title)}<small>${esc(r.school.area||r.school.company)}</small></span>
                    <div><strong>${pct(r.rate)}</strong> <small>${r.n} / ${r.d}</small>
                    <div class="rh-track"><b style="width:${Math.min(100,r.rate)}%"></b></div></div>${icon("chevron-right")}`,
                    "rh-rank",r.school.company,{...weekly,detail:true});
            }).join("");
            const toggle=(attr,key,label,current)=>`<button type="button" data-${attr}="${key}" aria-pressed="${key===current}">${label}</button>`;
            $(".rh-body").innerHTML=`<section class="rh-summary">
                ${stat("辖内学校",rows.length,"所",active?"当前所选学校":"当前账号管辖范围","school","数据概览")}
                ${stat("启用食堂",t.sites,"个","含园外供餐","utensils","数据运行","",{...weekly,detail:!!active})}
                ${stat("在册学生",t.students,"人",t.enrolled?coverage(t.enrolled):"暂无有效班级","book-open","数据概览")}
                ${worker}
                ${stat("今日供餐学校",t.people==null?null:t.serving,"所","按已核实记录统计","check-circle","数据运行","rh-live",todayOnly)}
                ${stat("今日实供人次",t.people,"人次","逐餐累计，含园外供餐","users","数据概览","rh-live",todayOnly)}
                ${companion}</section>
                ${entries.length?`<nav class="rh-quick" aria-label="快捷入口"><strong>快捷入口</strong>${entries.map(([k,label,symbol])=>
                    jump(k,icon(symbol)+label,"rh-entry",active,k==="陪餐记录"?{day:today}:{})).join("")}</nav>`:""}
                <main><section class="rh-panel"><header><h3>监管事项</h3><div>
                ${[["risk","风险预警"],["task","工作待办"]].map(([k,v])=>toggle("group",k,v+" "+all.filter(x=>x.group===k).length,group)).join("")}</div></header>
                <div class="rh-scroll">${tasksHTML||empty(group==="risk"?"暂无可核实的预警":"暂无待跟进事项",
                    "仅展示已获授权、具备核对依据的记录")}</div>
                <small class="rh-note">按学校和事项分类汇总 · 本周统计 ${esc(scope)}</small></section>
                <section class="rh-panel"><header><h3>学校排名</h3><div>
                ${Object.entries(fields).filter(([k])=>k!=="quality"||showQuality).map(([k,[v]])=>toggle("sort",k,v,sort)).join("")}</div></header>
                <div class="rh-scroll">${rankingHTML||empty("暂无可排名的学校","缺少核对依据的学校不参与排名")}</div>
                <small class="rh-note">${fields[sort][1]} · ${ranked.length} 所参与</small></section></main>
                <small class="rh-explain">“—” 表示暂无统计依据。工勤和陪餐按专项授权汇总。${canVisit?"陪餐覆盖 "+t.visits+" 所学校。":""}点击指标可查看对应记录。</small>`;
        }
        function clear(){
            epoch++;records=links=null;actions=[];root.replaceChildren();
        }
        async function load(){
            clear();const request=epoch;
            root.setAttribute("aria-busy","true");
            root.innerHTML=empty("正在核对辖内学校的供餐和监管记录…");
            try{
                const result=await frappe.call({method:"tongjianyun.tongjianyun_supervision.regional_home.overview",type:"GET"});
                if(request!==epoch)return;
                records=result.message;
                links=new Set(frappe.tjySuite.regionalLinks().map(r=>r.label));
                if(!records.schools.some(s=>s.company===active))active="";
                if(!records.schools.some(s=>s.complete!=null)&&sort==="quality")sort="closed";
                root.innerHTML=`<header class="rh-header">
                    <div><strong>${icon("calendar")} ${esc(records.today)}</strong><span>${esc(records.role)}</span></div>
                    <div><select aria-label="学校范围"><option value="">全部管辖学校</option>
                    ${records.schools.map(s=>`<option value="${esc(s.company)}" ${active===s.company?"selected":""}>${esc(s.title)}</option>`).join("")}
                    </select><button type="button" data-refresh>${icon("refresh")} 刷新</button></div>
                    </header><div class="rh-body"></div>`;
                if(!records.schools.length){
                    $(".rh-body").innerHTML=empty("暂无管辖学校","请联系管理员核对学校授权。");
                    return;
                }
                const available=tasks(records.schools,records.fields,records.admin);
                if(!available.some(t=>t.group===group))group=available[0]?.group||"risk";
                render();
            }catch{
                if(request===epoch)root.innerHTML=empty("监管首页未能加载","请核对学校、区域和账号授权。")+
                    '<button type="button" data-refresh>重新加载</button>';
            }finally{if(request===epoch)root.removeAttribute("aria-busy");}
        }
        root.addEventListener("change",e=>{
            if(e.target.tagName==="SELECT"){
                active=e.target.value;
                const rows=records.schools.filter(s=>!active||s.company===active);
                const available=tasks(rows,records.fields,records.admin);
                if(!available.some(t=>t.group===group))group=available[0]?.group||"risk";
                render();
            }
        });
        root.addEventListener("click",e=>{
            const btn=e.target.closest("button");
            if(!btn)return;
            const d=btn.dataset;
            if("refresh" in d)return load();
            if("jump" in d){
                const action=actions[+d.jump];
                return frappe.tjySuite.regionalJump(action.to,action.params);
            }
            if(d.sort)sort=d.sort;
            if(d.group)group=d.group;
            render();
            if(d.sort||d.group)$(d.sort?`[data-sort="${sort}"]`:`[data-group="${group}"]`)?.focus({preventScroll:true});
        });
        frappe.router?.on("change",()=>{if(!frappe.get_route().includes(route)){active="";clear();}});
        wrapper.refreshRegionalHome=load;
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.refreshRegionalHome();
})();
