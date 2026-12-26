// The Frappe page include keeps its leading line comment on this line.
function tjyWarningUI(route){
    "use strict";
    const local=route==="school-warnings",mode=local?"school":"";
    const titles=local?{cycles:"预警周期配置",receivers:"预警接收配置"}:{"":"预警监管总览",records:"学校预警记录",cycles:"预警周期配置",receivers:"预警接收配置",messages:"预警发送记录",cases:"预警处理与整改",analysis:"预警统计分析"};
    const current=path=>path[0]===route&&Object.hasOwn(titles,path[1])?path[1]:local?"cycles":"";
    const interval=v=>v?`每 ${v} 天`:"不重复";
    const tone=v=>["高","逾期","关闭"].includes(v)?"red":["已恢复","已销项","已发送","自定义","已读"].includes(v)?"green":["已登记","继承","一般","待复核"].includes(v)?"blue":"amber";
    if(typeof frappe==="undefined")return {current,interval,tone,titles};
    const api="tongjianyun.tongjianyun_supervision.regional_warnings.";
    const esc=v=>frappe.utils.escape_html(String(v??"")).replaceAll('"',"&quot;").replaceAll("'","&#39;");
    const call=async(name,args={},type="GET")=>(await frappe.call({method:name.includes(".")?name:api+name,args,type})).message;
    const btn=(action,title,value="",cls="",off=false)=>`<button type="button" data-act="${action}" data-val="${esc(value)}" class="${cls}" ${off?"disabled":""}>${esc(title)}</button>`;
    const sm=t=>`<small>${esc(t)}</small>`;
    const tag=t=>`<span class="rp-tag ${tone(t)}">${esc(t)}</span>`;
    const sel=(key,title,opts,val)=>`<select name="${key}" aria-label="${esc(title)}">${(title?[["",title],...opts]:opts).map(o=>{
        const [k,v]=Array.isArray(o)?o:[o,o];
        return `<option value="${esc(k)}" ${val===k?"selected":""}>${esc(v)}</option>`;
    }).join("")}</select>`;
    const table=(headers,rows)=>`<table><thead><tr>${headers.map(k=>`<th>${esc(k)}</th>`).join("")}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(v=>`<td>${v}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    const grid=pairs=>`<div class="lg-grid">${pairs.map(([k,v])=>`<div>${sm(k)}${esc(v||"—")}</div>`).join("")}</div>`;
    function metrics(d){
        const t=d.stats;
        return `<div class="rp-kpis">${[["全部预警",t.count,""],["待跟进",t.active,"待跟进"],["高风险未结",t.high,"高风险未结"],["逾期未结",t.late,"逾期未结"],["待复核",t.review,"待复核"],["已销项或恢复",t.closed,"已销项或恢复"]].map(([label,n,id])=>
            `<button data-act="metric" data-val="${id}"><span>${label}</span><b>${n}</b> 项</button>`).join("")}</div>`;
    }
    function analysis(s){
        const bars=(title,rows)=>{
            const max=Math.max(1,...rows.map(v=>v[1]));
            return `<div><h4>${title}</h4>${rows.map(([k,v])=>`<div class="wa-line"><span>${esc(k)}</span><i><b style="width:${100*v/max}%"></b></i>${v}</div>`).join("")}</div>`;
        };
        return `<div class="wa-panels">${bars("首次发现趋势",s.days)}${bars("预警类型分布",s.types)}</div>
           <div class="rp-note">学校按跟进分排序。每项未结记 1 分，高风险和逾期各加 2 分。仅统计授权范围内有预警的学校，供确定核查顺序。</div>
           ${table(["学校","预警总数","待跟进","高风险未结","逾期未结","重复问题组","跟进分"],s.ranking.map(r=>[btn("org",r.title,r.company,"link"),r.total,r.active,r.high,r.late,r.repeat,`<strong>${r.score}</strong>`]))}`;
    }
    function listing(d){
        const v=d.filters.view;
        if(!d.rows.length)return `<div class="rp-empty"><b>暂无匹配记录</b>${sm(local?"请确认区域端是否开放本校规则调整。":"请核对日期、学校和专项授权范围。")}</div>`;
        if(v==="analysis")return analysis(d.stats);
        const org=r=>`<b>${esc(r.school)}</b>${sm(r.canteen)}`;
        if(v==="cycles"||v==="receivers"){
            const cycle=v==="cycles";
            return table(["学校 / 食堂","预警类型","规则来源",...(cycle?["首次核对","二次提醒","重复频率"]:["接收对象","通知渠道"]),"升级提醒","学校调整","操作"],d.rows.map((r,i)=>[
                org(r),esc(r.title),tag(r.mode)+sm(r.effective||"当前业务规则"),
                ...(cycle?[esc(r.cycle),r.second<0?"—":"提前 "+r.second+" 天",r.channel==="仅展示"?"仅展示":interval(r.repeat)]:[`<div class="wa-wrap">${esc(r.receiver)}</div>`,esc(r.channel)]),
                r.escalate?r.escalate+" 天后":"—",r.delegated?"已开放":"未开放",r.editable?btn("edit","调整",i,"link"):"只读"
            ]));
        }
        if(v==="messages")return table(["发送日期","学校 / 食堂","预警类型","关联编号","接收人","阶段","结果","阅读状态"],d.rows.map(r=>[
            esc(r.date),org(r),esc(r.title),esc(r.ref),esc(r.recipient),esc(r.stage),tag(r.outcome),r.read?tag("已读"):"未见回执"]));
        return table(["首次发现","学校 / 食堂","预警类型","风险","预警摘要","处理状态","操作"],d.rows.map((r,i)=>[
            esc(r.date)+sm(r.live?"实时核对":"最近 "+r.last),org(r),esc(r.title),tag(r.level),
            `<div class="wa-wrap">${esc(r.summary)}${sm("业务日期 "+r.due)}</div>`,tag(r.status)+(r.late?" "+tag("逾期"):""),btn("detail","查看 ›",i,"link")]));
    }
    function editor(r,info){
        const cfg=info.settings;
        const check=(k,label,value,on)=>`<label><input type="checkbox" name="${k}" value="${esc(value)}" ${on?"checked":""}> ${esc(label)}</label>`;
        const number=(name,label,min,max,off=false)=>`<label>${label}<input type="number" step="1" min="${min}" max="${max}" name="${name}" value="${cfg[name]}" ${off?"disabled":""}></label>`;
        return `<h3>${esc(r.title)}</h3><div class="rp-note">按学校保存，对本校所有食堂生效。继承保留原有提醒，自定义接管本类型站内信，关闭后仍可查询风险。</div>
          <div class="rp-row">通知方式 ${sel("mode","",["继承","自定义","关闭"],info.mode)}</div>
          <section class="wa-custom">
          <h4>提醒时间</h4>
          <div class="wa-pair">${info.expiry?number("first","首次提前天数",0,366)+number("second","二次提前天数（-1 关闭）",-1,365):""}
            ${number("repeat","每隔几天重复（0 关闭）",0,90)}
            ${number("escalate","未处理几天后升级（0 关闭）",0,90,local)}</div>
          ${sm("每日核对一次。升级提醒仅发送给仍有本校对应预警权限的市、区县监管人员。")}
          <h4>本校接收人</h4>${check("manager","食堂负责人","1",cfg.manager)}
          <div class="wa-pair">${info.roles.map(k=>check("roles",k,k,cfg.roles.includes(k))).join("")}</div>
          <h4>指定人员</h4><div class="wa-people">${info.users.map(([k,v])=>check("users",v,k,cfg.users.includes(k))).join("")||"暂无符合条件的账号"}</div>
          ${sm("指定人员仅用于单校。发送前按当前岗位、学校及食堂复核，重复接收人仅发一次。")}</section>
          <h4>应用范围</h4>
          <div class="wa-people">${info.targets.map(t=>check("target",t.title,t.company,t.company===r.company)).join("")}</div>
          ${local?"":check("delegated","允许园务负责人调整此类预警","1",info.delegated)}
          <div class="rp-row">${btn("save","保存规则","","primary")}</div>`;
    }
    function detail(r){
        return `<h3>${esc(r.title)} ${tag(r.level)} ${tag(r.status)}</h3>
            <p class="rp-note">${esc(r.summary)}</p>
            ${grid([["学校",r.school],["食堂",r.canteen],["首次发现",r.date],["业务日期",r.due],["来源编号",r.source],["提醒方式",r.mode||"按权限查看"],["整改编号",r.task],["整改期限",r.deadline],
            ...(r.feedback?[["整改说明",r.feedback]]:[]),...(r.opinion?[["复核意见",r.opinion]]:[])])}
            <div class="rp-row">${r.route?btn("source","查看关联业务"):""}${r.photo?btn("photo","整改凭证"):""}</div><div class="lg-image"></div>
            ${r.actions.length?`<h4>处理预警</h4>${r.actions.includes("下发整改")?sel("assignee","选择本校责任人",r.candidates.map(c=>[c.value,c.label]))+' <input name="due" aria-label="整改期限" type="date">':""}
            <textarea name="note" maxlength="250" placeholder="请填写核对要求或复核意见"></textarea>
            <div class="rp-row">${r.actions.map(k=>btn("process",k,k,k==="退回"?"":"primary")).join("")}</div>`:sm("已有专项流程的预警请在关联业务中核对处理。") }`;
    }
    frappe.pages[route].on_page_load=w=>{
        const page=frappe.ui.make_app_page({parent:w,title:local?"本校预警设置":"预警监管",single_column:true});
        const root=document.createElement("section");root.className="tjy-rp tjy-lg tjy-wa";
        page.main.empty().append(root);
        let data,dialog,serial=0,selected,info,ai;
        const $=s=>root.querySelector(s),read=k=>$(`[name="${k}"]`)?.value||"";
        const checked=k=>[...dialog.querySelectorAll(`[name="${k}"]:checked`)].map(v=>v.value);
        function show(title,html){
            dialog?.close();
            const el=document.createElement("dialog");dialog=el;
            el.setAttribute("aria-label",title);
            el.innerHTML=`<div class="rp-header"><h3>${esc(title)}</h3>${btn("close","关闭")}</div><div class="rp-body">${html}</div>`;
            root.append(el);el.onclose=()=>el.remove();el.showModal();
        }
        function draw(d){
            const q=d.filters,policy=["cycles","receivers"].includes(q.view),scope=policy||q.view==="messages",analysis=q.view==="analysis";
            const range=policy?"":`<input type="date" aria-label="开始日期" name="start" value="${q.start}" max="${d.today}"> 至
                <input type="date" aria-label="截止日期" name="end" value="${q.end}" max="${d.today}">`;
            root.innerHTML=`<div class="rp-header"><h3>${local?"本校预警设置":titles[q.view]}</h3>
                ${btn("help","规则说明","","link")}${range}${btn("search","刷新") }${d.ai?btn("preview","风险解读","","primary"):""}</div>
                ${policy?"":`<div class="rp-note">${esc(q.start)} 至 ${esc(q.end)} · 更新于 ${esc(d.refreshed_at)}${scope?"":` · 预警 ${esc(d.stats.count)} 项，待跟进 ${esc(d.stats.active)} 项。全部预警含已销项和已恢复记录，高风险与逾期可能重叠。`}</div>`}
                ${scope?"":metrics(d)}
                <section class="rp-panel"><div class="rp-tabs">${Object.entries(titles).map(([id,title])=>btn("tab",title,id,q.view===id?"active":"")).join("")}</div>
                <div class="rp-filters">${local?"":sel("area","全部区域",[...new Set(d.schools.map(s=>s.area))],q.area)}
                ${sel("company","全部学校",d.schools.filter(s=>!q.area||s.area===q.area).map(s=>[s.id,s.title]),q.company)}
                ${q.company&&!policy?sel("site","全部食堂",Object.entries(d.sites),q.site):""}
                ${sel("kind","全部类型",Object.entries(d.kinds),q.kind)}
                ${scope?"":sel("status","全部状态",d.states,q.status)+sel("level","全部风险",["高","一般"],q.level)}
                <input type="search" aria-label="关键词" name="search" placeholder="搜索学校、类型或编号…" maxlength="140" value="${esc(q.search)}">
                ${btn("search","查询","","primary")}${btn("reset","重置","","link")}</div>
                <div class="rp-note">${policy?"显示当前有效规则。关闭通知仍会保留预警记录。":scope?"显示站内信记录和可核实的已读状态。":"含当日实时核对与区间内归档的预警，状态取最新结果。点击类型和状态筛选。"} ${d.notes.length?btn("notes","数据提示 · "+d.notes.length,"","link"):""}</div>
                <div class="rp-scroll">${listing(d)}</div>
                <div class="rp-foot"><span>共 ${d.total} 条</span>${analysis?"":btn("page","上一页",d.page-1,"",d.page<=1)+" "+d.page+" / "+Math.max(1,Math.ceil(d.total/20))+" "+btn("page","下一页",d.page+1,"",d.page*20>=d.total)}</div></section>`;
        }
        async function load(extra={},page=1){
            const id=++serial;
            dialog?.close();
            root.setAttribute("aria-busy","true");
            try{
                const d=await call("dashboard",{filters:JSON.stringify({...data?.filters,...extra,mode}),page});
                if(serial===id){data=d;draw(d);}
            }catch(e){
                if(id===serial)root.innerHTML=`<div class="rp-empty">查询未完成，请核对日期和当前学校授权。${btn("reset","重新加载")}</div>`;
            }finally{if(id===serial)root.removeAttribute("aria-busy");}
        }
        function query(){
            return load(Object.fromEntries(["area","company","site","status","kind","search","level","start","end"].map(k=>[k,read(k)])));
        }
        root.onchange=e=>{
            if(e.target.closest("dialog")){
                if(e.target.name==="mode")$(".wa-custom").hidden=read("mode")!=="自定义";
                return;
            }
            if(e.target.name==="area")return load({area:read("area"),company:"",site:"",kind:""});
            if(e.target.name==="company")return load({company:read("company"),site:"",kind:""});
            if(e.target.matches("select"))return query();
        };
        root.onkeydown=e=>{if(e.key==="Enter"&&e.target.name==="search")query();};
        async function save(){
            const chosen=checked("target");
            if(!chosen.length)return frappe.msgprint("请选择应用规则的学校。");
            const targets=Object.fromEntries(info.targets.filter(t=>chosen.includes(t.company)).map(t=>[t.company,t.version]));
            const cfg={manager:!!checked("manager").length,roles:checked("roles"),users:checked("users")};
            for(const k of ["first","second","repeat","escalate"])if($('[name="'+k+'"]')){
                if(read("mode")==="自定义"&&!read(k))return frappe.msgprint("请填写完整的提醒周期。");
                cfg[k]=Number(read(k));
            }
            if(read("mode")==="自定义"&&chosen.length>1&&cfg.users.length)return frappe.msgprint("应用到多校时请只选岗位或食堂负责人。");
            const payload={targets,mode:read("mode"),kind:selected.kind,settings:cfg,delegated:!!checked("delegated").length};
            if(!window.confirm(`将“${selected.title}”调整为“${payload.mode}”，影响 ${chosen.length} 所学校。保存后从下次每日核对起执行，确认保存？`))return;
            await call("configure",{mode,data:JSON.stringify(payload)},"POST");
            frappe.show_alert({message:"预警规则已保存",indicator:"green"});
            await load({},data.page);
        }
        root.onclick=async e=>{
            const b=e.target.closest("[data-act]");if(!b||b.disabled)return;
            const {act:a,val:v}=b.dataset,n=serial,filters=JSON.stringify(data?.filters||{});
            const ref={company:selected?.company,uid:selected?.id,version:selected?.version};
            b.disabled=true;
            try{
                if(a==="reset"){const view=data?.filters.view??current(frappe.get_route());data=null;return load({view});}
                if(a==="tab")return load({view:v,company:"",site:"",area:"",search:"",status:"",level:"",kind:""});
                if(a==="org")return load({company:v,view:"records",site:""});
                if(a==="metric")return load({status:v,level:"",search:"",view:"records"});
                if(a==="close")return dialog.close();
                if(a==="search")return query();
                if(a==="page")return load({},Number(v));
                if(a==="notes")return show("数据提示",data.notes.map(v=>`<p>${esc(v)}</p>`).join(""));
                if(a==="help")return show("核对与通知规则",`<h4>统计范围</h4><p>预警按授权学校和业务权限汇总，每日快照按同一来源合并。查询截至今天时也会核对当前业务。实时记录尚未写入每日归档。没有保留快照的日期无法回溯。</p>
                    <h4>周期与接收</h4><p>继承沿用证照和食材效期提醒，按当前食堂政策发送给有权阅读的负责人。其他类型默认仅展示。自定义规则支持到期前两次、重复和升级提醒。新规则不补发启用前的历史事项。</p>
                    <h4>处置与分析</h4><p>原有台账、AI 报警在对应模块办理。独立预警可下发本校整改，责任人提交照片与说明后由其他人员复核。恢复表示最近一次核对已不再触发，销项表示完成复核。统计按首次发现日展示，同校同食堂同类型多项未结计为一组重复问题。</p>`);
                if(a==="edit"){
                    const row=data.rows[v];
                    const config=await call("editor",{company:row.company,kind:row.kind,mode});
                    if(n!==serial)return;
                    info=config;selected=row;
                    show("预警规则 · "+row.school,editor(row,info));$(".wa-custom").hidden=info.mode!=="自定义";
                }
                if(a==="save")await save();
                if(a==="detail"){
                    const row=data.rows[v],item=await call("detail",{company:row.company,uid:row.id});
                    if(n!==serial)return;
                    selected={...item,company:row.company};
                    show("预警详情",detail(item));
                }
                if(a==="source"){dialog.close();frappe.set_route(selected.route);}
                if(a==="photo"){
                    const target=$(".lg-image"),img=await call("image",ref,"POST");
                    if(target.isConnected)target.innerHTML=`<img alt="整改照片" src="data:image/jpeg;base64,${esc(img)}">`;
                }
                if(a==="process"){
                    if(!read("note").trim()||(v==="下发整改"&&(!read("assignee")||!read("due"))))return frappe.msgprint("请补全办理信息。");
                    if(v==="通过"&&!$(".lg-image img"))return frappe.msgprint("请先查看整改凭证。");
                    await call("act",{...ref,action:v,note:read("note"),assignee:read("assignee"),due:read("due")},"POST");
                    await load({},data.page);
                }
                if(a==="preview"){
                    ai=await call("preview",{filters});if(n!==serial)return;
                    show("预警分析",`<p>确认后通过 Frappe Flow 将下面的匿名计数发送至 DeepSeek，仅供人工核查。</p>${grid(Object.entries(ai.facts))}${btn("analyze","确认并分析","","primary")}<p class="lg-output"></p>`);
                }
                if(a==="analyze"){
                    const out=$(".lg-output");out.textContent="分析中…";
                    let res=await call("analyze",{filters,fingerprint:ai.fingerprint,consent:"DeepSeek"},"POST");
                    for(let i=0;i<45&&out.isConnected;i++){
                        await new Promise(resolve=>setTimeout(resolve,2000));if(!out.isConnected)return;
                        res=await call("tongjianyun.canteen_ops.flow_assistant.result",{run:res.run},"POST");
                        if(res.status!=="Running"){out.textContent=res.text||res.message||"分析未完成";return;}
                    }
                    out.textContent="已停止等待，请核查原始业务。";
                }
            }catch(e){frappe.show_alert({message:"操作未完成，请核对输入及权限。",indicator:"orange"});}
            finally{if(b.isConnected)b.disabled=false;}
        };
        w.showWarnings=()=>{data=null;return load({view:current(frappe.get_route())});};
    };
    frappe.pages[route].on_page_show=w=>w.showWarnings();
}
if(typeof module!=="undefined"&&module.exports)module.exports=tjyWarningUI;
