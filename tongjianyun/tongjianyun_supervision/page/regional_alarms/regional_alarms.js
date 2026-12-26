(()=>{
    "use strict";
    const route="regional-alarms",api="tongjianyun.tongjianyun_supervision.regional_alarms.";
    const tabs={"":"AI违规报警",tracking:"违规整改跟踪",analysis:"AI报警统计分析"};
    const tab=path=>path[0]===route&&Object.hasOwn(tabs,path[1])?path[1]:"";
    const rate=v=>v==null?"—":Number(v).toFixed(1)+"%";
    const color=k=>({"高风险":"red","重要":"amber","待确认":"amber","待复核":"blue","待下发":"amber","待核对":"red",
        "待整改":"amber","整改中":"blue","已闭环":"green","已逾期":"red"})[k]||"";
    const needsNote=a=>["误报","退回","通过"].includes(a);
    if(typeof module!=="undefined"&&module.exports)module.exports={tab,rate,color,needsNote};
    if(typeof frappe==="undefined")return;
    const esc=v=>frappe.utils.escape_html(String(v??"")).replaceAll('"',"&quot;").replaceAll("'","&#39;");
    const btn=(action,text,value="",cls="",disabled=false)=>`<button type="button" class="${cls}" data-action="${action}" data-value="${esc(value)}" ${disabled?"disabled":""}>${esc(text)}</button>`;
    const select=(k,title,value,options)=>`<select name="${k}" aria-label="${esc(title)}"><option value="">${esc(title)}</option>${options.map(v=>`<option value="${esc(v)}" ${v===value?"selected":""}>${esc(v)}</option>`).join("")}</select>`;
    const tag=v=>`<span class="rp-tag ${color(v)}">${esc(v)}</span>`;
    const small=v=>`<small>${esc(v)}</small>`;
    const empty=(title,note)=>`<div class="va-empty"><span class="va-shield" aria-hidden="true"><svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M12 2L3 6v6c0 5 6 9 9 10 3-1 9-5 9-10V6z"/><path d="M12 7v6m0 2v2"/></svg></span><b>${esc(title)}</b>${small(note)}</div>`;
    const table=(headers,rows)=>`<table><thead><tr>${headers.map(h=>`<th>${esc(h)}</th>`).join("")}</tr></thead>
        <tbody>${rows.map(row=>`<tr>${row.map(v=>`<td>${v}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    const call=async(method,args={},type="GET")=>(await frappe.call({method:method.includes(".")?method:api+method,args,type})).message;
    const warn=message=>frappe.show_alert({message,indicator:"orange"});
    const grid=pairs=>`<div class="rp-fields">${pairs.map(([k,v])=>`<div>${small(k)}<b>${esc(v??"—")}</b></div>`).join("")}</div>`;
    function cards(d){
        const s=d.summary;
        return `<div class="va-metrics">${[["今日报警",d.today_count,"今天全部上报"],["待确认",s.pending,"待人工核实"],
            ["待整改",s.waiting,"含待下发"],["整改中",s.active,"含待复核 "+s.review+" 笔"],["已闭环",s.closed,"已复核通过"],
            ["整改完成率",rate(s.rate),"已闭环 / 已确认"]].map(([k,v,t])=>`<article><span>${k}</span><b>${v}</b>${small(t)}</article>`).join("")}</div>`;
    }
    function schools(d,query=""){
        const groups=new Map();
        for(const s of d.schools){
            if(query&&!(s.area+s.title).includes(query))continue;
            if(!groups.has(s.area))groups.set(s.area,[]);
            groups.get(s.area).push(s);
        }
        return btn("org","全部学校","","va-org"+(!d.filters.company?" selected":""))+
            [...groups].map(([k,rows])=>`<details open><summary>${esc(k)} · ${rows.length}</summary>
                ${rows.map(r=>btn("org",r.title,r.id,"va-org"+(d.filters.company===r.id?" selected":""))).join("")}</details>`).join("");
    }
    function listing(d){
        const q=d.filters;
        const tracking=q.view==="tracking";
        const states=[...d.states.filter(v=>!tracking||!["误报","待确认"].includes(v)),"已逾期"];
        const tools=`<form class="rp-filters"><input type="search" name="search" value="${esc(q.search)}" aria-label="搜索点位或单号" placeholder="搜索学校、点位、整改编号">
            ${select("kind","全部类型",q.kind,d.types)}${select("severity","全部风险",q.severity,["高风险","重要","一般"])}
            ${select("status","全部状态",q.status,states)}<button type="submit" class="primary">查询</button>${btn("reset","重置","","link")}</form>`;
        const result=d.items.length?table(["违规时间","学校 / 点位","违规类型","风险等级",tracking?"责任人":"置信度","处置进度","整改期限","操作"],
            d.items.map(r=>[esc(r.time.slice(0,10))+small(r.time.slice(11)),esc(r.school)+small(r.site+" · "+r.label),
                `<b>${esc(r.kind)}</b>`,tag(r.severity),tracking?esc(r.owner||"待分配"):esc(r.confidence)+(r.confidence==="—"?"":"%"),
                tag(r.status)+(r.overdue?" "+tag("已逾期"):""),esc(r.due||"—"),btn("detail","查看 ›",r.id,"link")])):
            empty(tracking?"暂无已确认的整改事项":"当前范围暂无报警记录",tracking?"核实报警后可在这里下发整改并跟踪进度。":"请核对时间、学校和设备上报情况。无记录不代表设备在线。");
        return `${tools}<div class="rp-scroll">${result}</div><div class="rp-foot"><span>共 ${d.total} 条</span>
            ${btn("page","上一页",-1,"",d.page<=1)}${d.page} / ${Math.max(1,Math.ceil(d.total/20))}${btn("page","下一页",1,"",d.page*20>=d.total)}</div>`;
    }
    function analysis(d){
        const {by_school:rows,kinds,days,repeat}=d.stats;
        const max=Math.max(1,...days.map(r=>r[1]));
        const trend=days.length?`<div class="va-bars">${days.map(([day,n])=>`<div title="${esc(day)} · ${n} 笔"><span>${n}</span>
            <div style="height:${Math.round(n*95/max)}px"></div>${small(day.slice(5))}</div>`).join("")}</div>`:small("所选期间暂无报警");
        return `<div class="rp-scroll va-stats"><div class="va-split"><section><h4>报警趋势 · 有上报的日期</h4>${trend}</section>
            <section><h4>已确认问题类型</h4>${kinds.map(([t,n])=>`<div class="va-type"><span>${esc(t)}</span><progress value="${n}" max="${d.summary.confirmed}"></progress>${n} 笔</div>`).join("")||small("无已确认问题")}</section></div>
            <h4>学校对比</h4>${table(["学校","报警","待确认","高风险","误报","逾期","已闭环","完成率"],rows.map(r=>[btn("org",r.title,r.id,"link"),r.count,r.pending,r.high,r.false,r.late,r.closed,rate(r.rate)]))}
            <h4>同一摄像头重复发生的已确认问题</h4>${repeat.length?table(["学校","食堂","点位","类型","次数"],repeat.map(r=>[esc(r.school),esc(r.site),esc(r.label),esc(r.kind),r.count])):small("未发现同一通道重复出现的已确认问题。")}</div>`;
    }
    const photo=k=>`<section class="va-image"><b>${k}图片</b>${btn("photo","查看"+k+"图片",k)}</section>`;
    function actions(r,today){
        if(!r.actions.length)return "";
        const assign=r.actions.includes("下发整改");
        if(assign&&!r.candidates.length)return `<p class="rp-note">此食堂暂无具备整改写入权限的在岗账号，请核对食品安全员的学校和食堂授权。</p>`;
        return `<section class="va-action"><h4>${assign?"下发整改":r.status==="待复核"?"复核整改":"人工核实"}</h4>
            ${assign?`<div class="rp-row"><label>整改责任人<select name="assignee"><option value="">请选择责任人</option>
                ${r.candidates.map(v=>`<option value="${esc(v.value)}">${esc(v.label)}</option>`).join("")}</select></label>
                <label>整改期限<input type="date" name="due" min="${today}"></label></div>`:""}
            <textarea name="note" aria-label="办理说明" maxlength="300" rows="2" placeholder="误报或复核时请填写原因，最多 300 字"></textarea>
            <div class="rp-row">${r.actions.map(a=>btn("decide",({"确认":"确认违规","误报":"标记误报","通过":"复核通过","退回":"退回整改"})[a]||a,a,["误报","退回"].includes(a)?"":"primary")).join("")}</div>
            <div class="va-confirm"></div></section>`;
    }
    function detail(r,today){
        return `<div class="va-title"><h3>${esc(r.kind)}</h3>${tag(r.severity)}${tag(r.status)}</div>
            <p>${esc(r.school)} · ${esc(r.site)}</p>
            ${grid([["违规时间",r.time],["摄像头",r.label],["安装区域",r.zone],["置信度",r.confidence==="—"?"未提供":r.confidence+"%"],["责任人",r.owner||"未分配"],["整改期限",r.due||"—"]])}
            <h4>现场证据</h4>${r.images?`<div class="va-photos">${photo("抓拍")}${r.evidence?photo("整改"):""}</div>
            ${small("查看图片会记录操作日志。点击图片可放大查看。")}`:small("查看抓拍和整改图片需单独授权。")}
            ${r.finding?`<h4>整改记录 · ${esc(r.finding)}</h4><p>${esc(r.rectification||(r.images?"等待学校提交整改说明":"仅可查看进度"))}</p>
            ${r.review_note?small("上次复核意见 · "+r.review_note):""}`:""}
            ${actions(r,today)}
            <h4>办理记录</h4><div class="va-history"><p>平台上报 · ${esc(r.time)}</p>
            ${r.history.map(h=>`<p><b>${esc(h.action)}</b>　${esc(h.by)}${small(h.at+(h.note?" · "+h.note:""))}</p>`).join("")}
            ${r.finding&&r.rectification?`<p>学校已填写整改说明</p>`:""}</div>${small("报警编号 "+r.id)}`;
    }
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"AI违规报警",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-rp tjy-alarms";
        page.main.empty().append(root);
        const $=s=>root.querySelector(s),read=k=>$(`[name="${k}"]`)?.value||"";
        let data,serial=0,dialog,selected,ai,schoolQuery="";
        function show(title,html){
            dialog?.close();
            const el=document.createElement("dialog");
            dialog=el;
            el.setAttribute("aria-label",title);
            el.innerHTML=`<div class="rp-header"><h3>${esc(title)}</h3>${btn("close","关闭")}</div><div class="rp-body">${html}</div>`;
            root.append(el);el.onclose=()=>el.remove();el.showModal();
        }
        function draw(d){
            const q=d.filters,s=d.summary;
            root.innerHTML=`<div class="rp-header"><h3>AI 违规报警</h3>${btn("guide","统计口径","","link")}
                <div class="va-date"><input type="date" name="start" value="${q.start}" max="${d.today}" aria-label="开始日期"> 至
                <input type="date" name="end" value="${q.end}" max="${d.today}" aria-label="结束日期"></div>
                ${btn("refresh","刷新","","primary")}</div>
                ${cards(d)}<div class="va-work"><aside><h4>辖内学校</h4><input type="search" aria-label="搜索学校" name="schoolQuery" placeholder="搜索辖区、学校" value="${esc(schoolQuery)}">
                <div class="va-orgs">${schools(d,schoolQuery)}</div></aside>
                <section class="rp-panel"><div class="rp-tabs">${Object.entries(tabs).map(([k,v])=>btn("nav",v,k,q.view===k?"active":"")).join("")}
                ${d.can_ai?btn("preview","智能解读","","va-ai"):""}</div>
                <div class="va-notes"><b>${esc(d.schools.find(x=>x.id===q.company)?.title||"全部学校")}</b>　共 ${s.count} 笔 · 待复核 ${s.review} · 逾期 ${s.late} · 误报 ${s.false}
                ${!q.company&&q.view==="analysis"?" · 可选择单校分析":""}</div>
                ${q.view==="analysis"?analysis(d):listing(d)}</section></div>`;
        }
        function clear(){
            ++serial;dialog?.close();selected=null;ai=null;
            root.replaceChildren();
        }
        async function load(changes={},page=1,reset=false){
            const id=++serial;
            dialog?.close();selected=null;ai=null;
            root.setAttribute("aria-busy","true");
            try{
                const filters=JSON.stringify({...(reset?{}:data?.filters),...changes,view:tab(frappe.get_route())});
                const d=await call("dashboard",{filters,page});
                if(id===serial){data=d;draw(d);}
            }catch(e){
                if(id===serial)root.innerHTML=empty("读取失败","请核对日期范围和学校授权。")+btn("reset","重新加载");
                throw e;
            }finally{if(id===serial)root.removeAttribute("aria-busy");}
        }
        async function open(name){
            const id=++serial,r=await call("detail",{name});
            if(id!==serial)return;
            selected=r;show("报警详情",detail(r,data.today));
        }
        function query(){
            const start=read("start"),end=read("end");
            if(!start||!end||start>end||end>data.today||Date.parse(end)-Date.parse(start)>=366*86400000)
                return warn("请选择截至今天、最多 366 天的日期范围");
            return load({start,end,kind:read("kind"),severity:read("severity"),search:read("search"),status:read("status")});
        }
        root.onsubmit=e=>{e.preventDefault();return query();};
        root.oninput=e=>{
            if(e.target.name==="schoolQuery"){schoolQuery=e.target.value;$(".va-orgs").innerHTML=schools(data,schoolQuery);}
            if(dialog?.open&&$(".va-confirm"))$(".va-confirm").replaceChildren();
        };
        root.onchange=e=>{if(["kind","status","severity"].includes(e.target.name))return query();};
        async function act(action){
            const name=selected.id;
            await call("act",{name,version:selected.version,action,note:read("note"),assignee:read("assignee"),due:read("due")},"POST");
            frappe.show_alert({message:"办理结果已保存",indicator:"green"});
            await load({},data.page);
            if(action==="确认"&&data&&root.isConnected&&frappe.get_route()[0]===route)await open(name);
        }
        async function analyze(b){
            const output=$(".va-output");
            output.textContent="解读中…";
            let response=await call("analyze",{filters:JSON.stringify(data.filters),fingerprint:ai.fingerprint,consent:"DeepSeek"},"POST");
            for(let i=0;i<45&&b.isConnected;i++){
                await new Promise(resolve=>setTimeout(resolve,2000));
                if(!b.isConnected)return;
                response=await call("tongjianyun.canteen_ops.flow_assistant.result",{run:response.run},"POST");
                if(response.status!=="Running"){output.textContent=response.text||response.message||"解读未完成";return;}
            }
            output.textContent="已停止等待，请查看原始数据。";
        }
        root.onclick=async e=>{
            const b=e.target.closest("button[data-action]");
            if(!b||b.disabled)return;
            const {action:a,value:v}=b.dataset;
            if(a==="nav"){
                if(v===data.filters.view)return;
                data.filters.search=data.filters.kind=data.filters.severity=data.filters.status="";
                clear();return frappe.set_route(route,...(v?[v]:[]));
            }
            if(a==="org")return load({company:v});
            if(a==="reset"){schoolQuery="";return load({},1,true);}
            if(a==="page")return load({},data.page+Number(v));
            if(a==="refresh")return query();
            if(a==="close")return dialog.close();
            if(a==="guide")return show("报警统计口径",`<h4>时间和状态</h4><p>违规时间按站点时区显示，默认查询近 30 天。今日报警独立按今天计算，其他指标按所选学校和期间计算，使用当前办理状态。列表筛选不改变汇总。</p>
                <h4>人工核实</h4><p>报警来自已接入平台，置信度为设备上报值。核实后才能下发整改，误报单列。待整改含待下发，整改中含待复核。完成率为已闭环数除以确认问题数。高风险统计剔除误报。重复问题按同一摄像头同一类型的已确认记录统计。</p>
                <h4>接入</h4><p>请先在摄像头管理登记点位，再由管理员为平台账号配置可上报的点位。人工巡查不会生成 AI 报警。</p>`);
            if(a==="decide"){
                if(needsNote(v)&&!read("note").trim())return warn("请填写原因或复核意见");
                if(v==="下发整改"&&(!read("assignee")||!read("due")||read("due")<data.today))return warn("请选择责任人和有效期限");
                if(["确认","误报","通过"].includes(v)&&!dialog.querySelector(".va-image img"))return warn("请先查看图片再操作");
                if(v==="通过"&&dialog.querySelectorAll(".va-image img").length<2)return warn("请查看抓拍和整改两张图片");
                $(".va-confirm").innerHTML=`<div class="rp-row">请确认办理「${esc(v)}」${btn("apply","确定",v,"primary")}${btn("cancel","取消")}</div>`;
                return;
            }
            if(a==="cancel")return $(".va-confirm").replaceChildren();
            if(a==="zoom")return b.closest(".va-image").classList.toggle("expanded");
            b.disabled=true;
            try{
                if(a==="detail")await open(v);
                if(a==="apply")await act(v);
                if(a==="photo"){
                    const r=await call("image",{name:selected.id,version:selected.version,kind:v},"POST");
                    if(!b.isConnected||!dialog?.open)return;
                    const image=document.createElement("img");
                    image.src="data:image/jpeg;base64,"+r.content;image.alt=v+"凭证";
                    b.replaceChildren(image);b.dataset.action="zoom";b.title="切换大图";
                }
                if(a==="preview"){
                    const id=serial;
                    const info=await call("preview",{filters:JSON.stringify(data.filters)});
                    if(id!==serial)return;
                    ai=info;
                    show("报警趋势解读",grid(Object.entries(ai.facts))+`<p class="rp-note">确认后将以上匿名汇总发送给 DeepSeek，不含图片、学校、人员或单号。建议仅供人工核实。</p>
                        ${btn("ai","确认发送并解读","","primary")}<p class="va-output"></p>`);
                }
                if(a==="ai")await analyze(b);
            }catch(err){
                if(a==="ai"&&$(".va-output"))$(".va-output").textContent="解读暂不可用，请核对原始数据。";
                throw err;
            }finally{b.disabled=false;}
        };
        frappe.router?.on("change",()=>{if(frappe.get_route()[0]!==route){clear();data=null;schoolQuery="";}});
        document.addEventListener("visibilitychange",()=>{if(document.hidden&&dialog?.open)dialog.close();});
        wrapper.loadAlarms=()=>load();
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.loadAlarms();
})();
