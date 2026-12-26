(()=>{
    "use strict";
    const route="regional-ledgers",api="tongjianyun.tongjianyun_supervision.regional_ledgers.";
    const titles={"":"台账监管总览",schools:"学校综合台账",safety:"食品安全台账",inventory:"采购与库存台账",meals:"营养与供餐台账",workers:"人员健康台账",finance:"财务收支台账",completeness:"台账完整性检查",issues:"台账异常与整改"};
    const view=path=>path[0]===route&&Object.hasOwn(titles,path[1])?path[1]:"";
    const rate=n=>n==null?"—":n+"%";
    const tone=t=>["缺报","整改逾期"].includes(t)?"red":["已填","已销项"].includes(t)?"green":t==="已登记"?"blue":"amber";
    if(typeof module!=="undefined"&&module.exports)module.exports={view,rate,tone,titles};
    if(typeof frappe==="undefined")return;
    const call=async(name,args={},type="GET")=>(await frappe.call({method:name.includes(".")?name:api+name,args,type})).message;
    const esc=v=>frappe.utils.escape_html(String(v??"")).replaceAll('"',"&quot;").replaceAll("'","&#39;");
    const btn=(act,label,val="",cls="",off=false)=>`<button type="button" class="${cls}" data-act="${act}" data-val="${esc(val)}" ${off?"disabled":""}>${esc(label)}</button>`;
    const select=(key,all,opts,value)=>`<select aria-label="${all}" name="${key}"><option value="">${all}</option>${opts.map(o=>{
        const [id,title]=Array.isArray(o)?o:[o,o];
        return `<option value="${esc(id)}" ${id===value?"selected":""}>${esc(title)}</option>`;
    }).join("")}</select>`;
    const tag=t=>`<span class="rp-tag ${tone(t)}">${esc(t)}</span>`;
    const table=(heads,rows)=>`<table><thead><tr>${heads.map(h=>`<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map(r=>`<tr>${r.map(v=>`<td>${v}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    const grid=pairs=>`<div class="lg-grid">${pairs.map(([k,v])=>`<div><small>${esc(k)}</small>${esc(v)}</div>`).join("")}</div>`;
    function cards(d){
        const s=d.stats;
        return `<div class="rp-kpis">${[["监管学校",d.filters.company?1:d.schools.filter(r=>!d.filters.area||r.area===d.filters.area).length,"所","schools"],
            ["应填台账",s.due,"项","应填"],["已填台账",s.done,"项","已填"],["缺报台账",s.missing,"项","缺报"],
            ["异常台账",s.issues,"项","异常"],["完整率",rate(s.rate),"","rate"]].map(([k,v,u,id])=>`<button data-act="metric" data-val="${id}"><span>${k}</span><b>${v}</b>${u}</button>`).join("")}</div>`;
    }
    function orgs(d){
        const q=d.filters,groups=new Map();
        for(const r of d.schools){if(!groups.has(r.area))groups.set(r.area,[]);groups.get(r.area).push(r);}
        return `<aside class="rp-panel lg-tree">${btn("school","全部学校","","lg-org"+(!q.company&&!q.area?" active":""))}
          <div class="rp-scroll">${[...groups].map(([area,rows])=>`<details open><summary>${esc(area)} · ${rows.length}</summary>
          ${btn("area","本区全部",area,"lg-org"+(q.area===area?" active":""))}${rows.map(s=>btn("school",s.title,s.id,"lg-org"+(s.id===q.company?" active":""))).join("")}</details>`).join("")}</div></aside>`;
    }
    function listing(d){
        const q=d.filters;
        const summary=d.by_school.length?table(["学校","应填","已填","今日待填","缺报","异常","完整率"],d.by_school.map(s=>[btn("school",s.title,s.id,"link"),s.due,s.done,s.pending,s.missing,s.issues,rate(s.rate)])):"";
        const records=d.rows.length?table(["业务日期","学校 / 食堂","台账类型","记录摘要","填报状态","异常与整改","操作"],d.rows.map(r=>[
            esc(r.date),`<b>${esc(r.school)}</b><small>${esc(r.canteen)}</small>`,`${esc(r.kind)}<small>${esc(r.slot||d.groups[r.group])}</small>`,
            `<div class="lg-clip">${esc(r.summary)}<small>${esc(r.number)}</small></div>`,tag(r.status),
            [...r.flags,r.progress].filter(Boolean).map(tag).join(" ")||"—",btn("detail","查看 ›",r.id,"link")
        ])):`<div class="rp-empty">暂无匹配的台账记录<small>可调整日期、学校或台账类型。未授权的专项数据不会显示。</small></div>`;
        return `<section class="rp-panel"><div class="rp-tabs">${Object.entries({"":"全部台账",...d.groups,completeness:"完整性",issues:"异常与整改"}).map(([v,t])=>btn("tab",t,v,v===q.view?"active":"")).join("")}</div>
          <div class="rp-filters">${q.company?select("site","全部食堂",Object.entries(d.sites),q.site):""}
          ${select("kind","全部类型",d.kinds,q.kind)}${select("status","全部状态",d.states,q.status)}
          <input type="search" name="search" value="${esc(q.search)}" placeholder="查台账、学校、单号…" maxlength="160">
          ${btn("search","查询","","primary")}${btn("reset","重置","","link")}</div>
          <div class="rp-note">今日待填 ${d.stats.pending} 项 · 按供餐计划核对，按发生登记的记录不计入完整率。${d.notes.length?btn("notes","查看数据提示","","link"):""}</div>
          <div class="rp-scroll">${summary}${records}</div>
          <div class="rp-foot"><span>共 ${d.total} 条 · 每页 20 条</span>${btn("page","上一页",d.page-1,"",d.page===1)} ${d.page} / ${Math.max(1,Math.ceil(d.total/20))} ${btn("page","下一页",d.page+1,"",d.page*20>=d.total)}</div></section>`;
    }
    function details(r){
        return `<h3>${esc(r.kind)} ${tag(r.status)}</h3>
            <p class="rp-note">${esc(r.school)} · ${esc(r.canteen)} · ${esc(r.date)} ${esc(r.slot)}</p>
            ${grid([["记录摘要",r.summary],["原单编号",r.number||"—"],["关联单据",r.relation||"—"],["异常提示",r.flags.join("、")||"—"],...r.fields])}
            <div class="rp-row">${r.photo?btn("photo","查看台账照片","台账"):""}${r.evidence?btn("photo","查看整改照片","整改"):""}</div><div class="lg-image"></div>
            ${r.progress?`<h4>整改进度 · ${tag(r.progress)}</h4><p>${esc(r.task)}</p>`:""}
            ${r.actions.length?`<h4>整改办理</h4>${r.candidates.length?select("assignee","请选择责任人",r.candidates.map(v=>[v.value,v.label]))+` <input name="due" type="date" aria-label="整改期限">`:r.actions.includes("下发整改")?"<p>本校暂无可办理整改的责任人</p>":""}
            <textarea name="note" maxlength="250" rows="3" placeholder="填写整改要求或复核意见"></textarea>
            <div class="rp-row">${r.actions.map(a=>btn("process",a,a,a==="退回"?"":"primary",a==="下发整改"&&!r.candidates.length)).join("")}</div>`:""}`;
    }
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"台账监管",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-rp tjy-lg";
        page.main.empty().append(root);
        const $=sel=>root.querySelector(sel),read=k=>$(`[name="${k}"]`)?.value||"";
        let data,serial=0,selected,dialog,ai;
        function show(title,html){
            dialog?.close();
            const el=document.createElement("dialog");dialog=el;
            el.setAttribute("aria-label",title);
            el.innerHTML=`<div class="rp-header"><h3>${esc(title)}</h3>${btn("close","关闭")}</div><div class="rp-body">${html}</div>`;
            el.onclose=()=>el.remove();root.append(el);el.showModal();
        }
        async function load(extra={},page=1){
            const n=++serial;
            dialog?.close();
            const filters={...data?.filters,...extra};
            root.setAttribute("aria-busy","true");
            try{
                const d=await call("dashboard",{filters:JSON.stringify(filters),page});
                if(n!==serial)return;
                data=d;
                const q=d.filters;
                root.innerHTML=`<div class="rp-header"><h3>${titles[q.view]}</h3>${btn("help","统计口径","","link")}
                <input name="start" type="date" value="${q.start}" max="${d.today}" aria-label="开始日期"> 至
                <input name="end" type="date" value="${q.end}" max="${d.today}" aria-label="截止日期">
                ${btn("reload","刷新")}${btn("print","打印","","",!d.can_export)}${btn("csv","导出","","",!d.can_export)}
                ${d.ai&&!q.search?btn("preview","风险解读","","primary"):""}</div>
                ${cards(d)}<div class="rp-note">${esc(q.start)} 至 ${esc(q.end)} · 已填 ${esc(d.stats.done)} / 应填 ${esc(d.stats.due)} 项（含供餐日结） · 更新于 ${esc(d.refreshed_at)}<br>${q.status||q.search?`筛选后 ${esc(d.total)} 行，状态和关键词只筛明细。`:`台账明细 ${esc(d.total)} 行。`}留样按餐次计，待日结的留样不抵扣日结缺报。</div><div class="lg-layout">${orgs(d)}${listing(d)}</div>`;
            }catch(e){if(n===serial)root.innerHTML=`<div class="rp-empty">请核对授权与查询日期。${btn("reset","重新加载")}</div>`;}
            finally{if(n===serial)root.removeAttribute("aria-busy");}
        }
        function query(){return load({start:read("start"),end:read("end"),search:read("search"),kind:read("kind"),status:read("status"),site:read("site")});}
        root.onchange=e=>{if(!e.target.closest("dialog")&&e.target.matches("select"))query();};
        root.onkeydown=e=>{if(e.key==="Enter"&&e.target.name==="search")query();};
        root.onclick=async e=>{
            const b=e.target.closest("[data-act]");if(!b||b.disabled)return;
            const {act:a,val:v}=b.dataset;
            const filters=JSON.stringify(data?.filters||{}),n=serial;
            const args={filters,uid:selected?.id,version:selected?.version};
            b.disabled=true;
            try{
                if(a==="close")return dialog.close();
                if(a==="tab")return load({view:v,kind:"",status:"",search:""});
                if(a==="reset"){data=null;return load({view:view(frappe.get_route())});}
                if(a==="page")return load({},Number(v));
                if(a==="reload"||a==="search")return query();
                if(a==="area"||a==="school")return load({company:a==="school"?v:"",area:a==="area"?v:"",site:"",kind:"",status:"",search:""});
                if(a==="metric")return load(v==="schools"?{view:v,status:"",kind:""}:v==="rate"?{view:"completeness",status:"",kind:""}:{status:v,search:""});
                if(a==="notes")return show("数据提示",data.notes.map(t=>`<p>${esc(t)}</p>`).join(""));
                if(a==="help")return show("统计口径",`<h4>哪些台账应填</h4><p>已提交周食谱按调整后的供餐日核对日管控、供餐日结和每餐留样覆盖。停餐不计，留样覆盖不能替代逐菜核查。园外供餐按已接收并供餐的交接记录核对日管控和留样。</p>
                  <h4>完整率如何计算</h4><p>已填项 ÷ 应填项。今天未填列为待填，次日仍未填列为缺报。四类专项台账从启用日起按自营供餐日核对。未发生须由学校说明。迟填按首次登记日期判断。</p>
                  <h4>异常与权限</h4><p>同一项可同时存在多种提示，缺报也计入异常。照片缺失仅作核查提示。已销项仍保留原记录。收支、人员、陪餐、采购等按专项权限显示，导出和打印仅支持全部记录均有导出权限的筛选结果。</p>`);
                if(a==="detail"){
                    const r=await call("detail",{filters,uid:v});if(n!==serial)return;
                    selected=r;return show("台账详情",details(r));
                }
                if(a==="photo"){
                    const target=$(".lg-image"),code=await call("image",{...args,kind:v},"POST");
                    if(target.isConnected)target.innerHTML=`<img alt="留存照片" src="data:image/jpeg;base64,${esc(code)}">`;
                }
                if(a==="process"){
                    if(!read("note").trim()||(v==="下发整改"&&(!read("assignee")||!read("due"))))return frappe.msgprint("请先补全办理信息和说明。");
                    await call("act",{...args,action:v,note:read("note"),assignee:read("assignee"),due:read("due")},"POST");
                    if(n===serial)await load({},data.page);
                }
                if(a==="csv"||a==="print"){
                    const result=await call("download",{filters,mode:a},"POST");
                    if(n!==serial)return;
                    if(a==="print"){
                        const frame=document.createElement("iframe");frame.hidden=true;
                        frame.onload=()=>{frame.contentWindow.print();setTimeout(()=>frame.remove(),60000);};
                        frame.srcdoc=`<style>table{border-collapse:collapse;font:11px sans-serif}td,th{border:1px solid #999;padding:4px;overflow-wrap:anywhere}@page{size:landscape}</style><h2>区域台账 · ${data.filters.start} 至 ${data.filters.end}</h2>${table(result[0],result.slice(1).map(row=>row.map(esc))) }`;
                        document.body.append(frame);return;
                    }
                    const link=document.createElement("a");
                    link.href=URL.createObjectURL(new Blob(["\uFEFF",result],{type:"text/csv;charset=utf-8"}));
                    link.download="区域台账-"+data.filters.end+".csv";link.click();setTimeout(()=>URL.revokeObjectURL(link.href),2000);
                }
                if(a==="preview"){
                    ai=await call("preview",{filters});if(n!==serial)return;
                    show("风险解读",`<p>确认后由 Frappe Flow 将以下匿名计数发送至 DeepSeek，仅供人工核查。</p>${grid(Object.entries(ai.facts))}<div class="rp-row">${btn("analyze","确认并解读","","primary")}</div><p class="lg-output"></p>`);
                }
                if(a==="analyze"){
                    const out=$(".lg-output");out.textContent="正在解读…";
                    let res=await call("analyze",{filters,fingerprint:ai.fingerprint,consent:"DeepSeek"},"POST");
                    for(let i=0;i<45&&out.isConnected;i++){
                        await new Promise(resolve=>setTimeout(resolve,2000));
                        if(!out.isConnected)return;
                        res=await call("tongjianyun.canteen_ops.flow_assistant.result",{run:res.run},"POST");
                        if(res.status!=="Running"){out.textContent=res.text||res.message||"解读未完成";return;}
                    }
                    out.textContent="已停止等待，请查看原始数据。";
                }
            }catch(e){frappe.show_alert({message:"操作未完成，请核对权限和当前数据。",indicator:"orange"});}
            finally{if(b.isConnected)b.disabled=false;}
        };
        wrapper.loadLedgers=()=>load({view:view(frappe.get_route()),kind:"",status:"",search:""});
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.loadLedgers();
})();
