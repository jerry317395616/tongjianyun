(()=>{
    "use strict";
    const route="regional-inventory";
    const dates=(now,key)=>{
        const d=new Date(now+"T00:00:00Z"),iso=()=>d.toISOString().slice(0,10);
        if(key==="year") d.setUTCMonth(0,1);
        if(key==="month") d.setUTCDate(1);
        if(["week","previous"].includes(key))d.setUTCDate(d.getUTCDate()-(d.getUTCDay()+6)%7);
        if(key==="previous"){
            d.setUTCDate(d.getUTCDate()-1);
            const end=iso();
            d.setUTCDate(d.getUTCDate()-6);
            return {start:iso(),end};
        }
        return {start:iso(),end:now};
    };

    const hasFlows=view=>!["","balance","analysis"].includes(view);
    const target=(v,q)=>hasFlows(v)&&v.split("_")[0]===q.view?.split("_")[0]?{...q,view:v}:{...q,view:v,group:q.group==="compare"?"food":q.group,supplier:"",number:"",label:""};
    if(typeof frappe==="undefined"){module.exports={dates,hasFlows,target};return}
    const esc=x=>frappe.utils.escape_html(String(x??"")).replaceAll('"',"&quot;").replaceAll("'","&#39;");
    const call=async(name,args,type="GET")=>(await frappe.call({method:name.includes(".")?name:"tongjianyun.tongjianyun_supervision.regional_inventory."+name,args,type})).message;
    const btn=(act,label,v="",cls="",off=false)=>`<button type="button" class="${cls}" data-act="${act}" data-value="${esc(v)}" ${off?"disabled":""}>${esc(label)}</button>`;
    const sel=(key,label,opts,v)=>`<select name="${key}" aria-label="${label}">${opts.map(([k,t])=>`<option value="${esc(k)}" ${k===v?"selected":""}>${esc(t)}</option>`).join("")}</select>`;
    const pager=(d,key)=>`<div class="rp-foot"><span>共 ${d.total} 行</span>${btn(key,"上一页",d.page-1,"",d.page===1)}${d.page} / ${Math.ceil(d.total/d.size)||1}${btn(key,"下一页",d.page+1,"",d.page*d.size>=d.total)}</div>`;
    const views={"":"总览",inbound:"入库明细",inbound_summary:"入库汇总",outbound:"出库明细",outbound_summary:"出库汇总",returned:"退库明细",returned_summary:"退库汇总",balance:"进销存",analysis:"综合分析"};
    const guide=`<h4>统计范围</h4><p>使用所选学校已绑定、启用且归属唯一的食堂仓库，按库存过账日查询。草稿、取消记录和未入库的拒收不计入。缺少库存流水显示横线。</p>
    <h4>进销存核对</h4><p>期末 = 期初 + 入库 − 出库 − 采购退货 + 领料退回 + 调拨净额 + 调整 + 核对差额。校内领用和退料按双边调拨计算，原料仓与厨房仓两边可查。调拨退料在退库表列示，在进销存中只计入调拨净额。</p>
    <h4>单据和流水</h4><p>明细和单据按仓库方向显示增减，负值为出库，正值为入库。数量按库存单位、金额按学校本位币统计。采购退货与领料退库分开，不把金额作为实退资金。单据按学校、单据类型和单号去重。单据数包括定向调拨，进销存出库金额仅计算对外出库、损耗和实际耗用。</p>
    <h4>筛选和核对提醒</h4><p>上方指标反映日期、学校、仓库和食材筛选范围。单号、供应商、业务仅筛选当前明细或汇总。多供应商批次不强行拆分估值。同仓同食材至少三单退库或有结存且 30 天未动会提示核对。</p>
    <h4>跨校耗用对比</h4><p>综合分析中选择全部授权学校和跨校耗用对比。只计算实际耗用，排除领用、损耗和调拨。未按就餐人数折算，学校规模不同会影响总量。</p><h4>权限和归档</h4><p>所选学校均有金额权限才展示金额。筛选单校后可手工保存当前表格版本，历史查询按报表期间交集查找。归档不修改原单。</p>`;
    const fmt=v=>typeof v==="number"?v.toLocaleString("zh-CN",{maximumFractionDigits:6}):esc(v)||"—";
    const outputs=id=>btn("xlsx","Excel",id)+btn("pdf","PDF",id)+btn("print","打印",id);
    const fields=pairs=>`<dl class="br-fields">${pairs.map(([k,v])=>`<dt>${esc(k)}</dt><dd>${fmt(v)}</dd>`).join("")}</dl>`;
    const textField=(k,t,v)=>`<input name="${k}" type="search" aria-label="${t}" placeholder="${t}" value="${esc(v)}">`;
    function grid(d,act=""){
        if(!d.total)return '<div class="rp-empty">当前范围没有匹配的库存流水</div>';
        const heads=d.headers;
        return `<table class="ir-table"><thead><tr>${heads.map(h=>`<th>${esc(h)}</th>`).join("")}${act?"<th>操作</th>":""}</tr></thead>
            <tbody>${d.rows.map(r=>`<tr>${r.values.map((v,i)=>{
                const cls=typeof v==="number"?"ir-num":heads[i]==="核对提示"&&v?"ir-alert":"";
                const clickable=act&&((["学校","食材","单号","原单类型","学校分组","食材分组","期间"].includes(heads[i])&&v)||typeof v==="number");
                return `<td class="${cls}">${clickable?btn(act,typeof v==="number"?fmt(v):v,r.id,"link"):fmt(v)}</td>`;
            }).join("")}${act?`<td>${btn(act,act==="line"?"查原单":"查看",r.id,"link")}</td>`:""}</tr>`).join("")}</tbody></table>`;
    }
    frappe.pages[route].on_page_load=w=>{
        const page=frappe.ui.make_app_page({parent:w,title:"库存报表",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-rp tjy-br tjy-ir";page.main.empty().append(root);
        let q={},d,seq=0,dialog,chosen,archiveId,ai,detailPage=1;
        const filters=()=>JSON.stringify(q);
        const show=(title,html,wide=false)=>{
            dialog?.close();
            const el=document.createElement("dialog");dialog=el;
            if(wide)el.className="br-wide";
            el.innerHTML=`<div class="rp-header"><h3>${esc(title)}</h3>${btn("close","关闭")}</div><div class="rp-body">${html}</div>`;
            el.onclose=()=>el.remove();root.append(el);el.showModal();
        };
        const cards=()=>{
            const a=d.stats;
            const close=!d.priced?"金额未授权":!d.currency?"多币种分列":a.closing==null?"暂无余额":fmt(a.closing);
            return `<div class="rp-kpis">${[["入库单",a.inbound,"inbound"],["出库单",a.outbound,"issues"],["退库单",a.returned,"returns"],["食材种数",a.foods,"balance"],["分仓食材待核对",a.alerts,"balance"],["期末金额 · "+(d.currency||"本位币"),close,""]].map(([title,n,key])=>`<button data-act="view" data-value="${key}"><span>${esc(title)}</span><b>${n}</b></button>`).join("")}</div>`;
        };
        function draw(){
            const schools=d.schools.filter(s=>!q.area||s.areas.includes(q.area));
            const terms=d.terms.map((t,i)=>[String(i),t.title]).filter(([i])=>d.terms[i].start<=d.today);
            const summary=q.view.endsWith("_summary");
            const links=Object.entries(views);
            if(!Object.hasOwn(views,q.view))links.push([q.view,d.titles[q.view]]);
            root.innerHTML=`<div class="rp-header"><h3>${esc(d.titles[q.view])}</h3>${btn("help","统计口径","","link")}${btn("history","归档查询")}${btn("refresh","刷新")}
                ${d.can_export?outputs(""):""}${d.ai?btn("preview","智能分析"):""}${d.fingerprint?btn("save","归档当前报表","","primary"):""}</div>
                <div class="rp-row br-range">${[["day","今天"],["week","本周"],["previous","上周"],["month","本月"],["year","本年"]].map(([k,t])=>btn("dates",t,k)).join("")}
                ${terms.length?sel("term","学期",[["","按学期"],...terms],""):""}
                <input type="date" aria-label="开始日期" name="start" value="${q.start}" max="${d.today}">至<input name="end" aria-label="截止日期" type="date" value="${q.end}" max="${d.today}">${btn("range","查询","","primary")}</div>
                ${cards()}
                <div class="rp-panel"><div class="rp-tabs">${links.map(([v,t])=>btn("view",t,v,q.view===v?"active":"")).join("")}</div>
                <div class="rp-filters">
                ${sel("area","行政区域",[["","全部区域"],...d.areas.map(a=>[a.id,a.title])],q.area)}
                ${sel("company","学校",[["","全部授权学校"],...schools.map(s=>[s.id,s.title])],q.company)}
                ${q.company?sel("site","食堂",[["","全部食堂"],...Object.entries(d.sites)],q.site)+sel("warehouse","仓库",[["","全部仓库"],...d.warehouses.map(w=>[w,w])],q.warehouse):""}
                ${sel("category","分类",[["","全部分类"],...d.categories.map(t=>[t,t])],q.category)}
                ${textField("search","食材名称或编码",q.search)}
                ${hasFlows(q.view)?sel("supplier","供应商",[["","全部供应商"],...d.suppliers],q.supplier)+sel("label","业务",[["","全部业务"],...d.labels.map(t=>[t,t])],q.label)+textField("number","单据编号",q.number):""}
                ${summary?sel("group","汇总方式",Object.entries(d.groups).map(([k,t])=>[k,"按"+t+"汇总"]),q.group):""}
                ${q.view==="analysis"?sel("group","对比方式",[["food","按学校和期间"],["compare","跨校耗用对比"]],q.group):""}
                ${(q.view==="analysis"&&q.group!=="compare")||summary&&q.group==="period"?sel("grain","时间粒度",[["day","按日"],["week","按周"],["month","按月"],["year","按年"]],q.grain):""}
                ${["","balance"].includes(q.view)&&d.priced?sel("measure","核算方式",[["amount","金额视图"],["qty","数量视图"]],q.measure):""}
                ${btn("range","筛选")}${btn("reset","重置","","link")}</div>
                <div class="rp-note">${q.group==="compare"?"仅比较至少两校有记录的同种食材、同一单位的实际耗用量。未按就餐人次折算。":hasFlows(q.view)?"数量和金额按仓库增减显示。单号、供应商、业务仅筛选下表。":"内部领用和退料按调拨净额计算，损耗计入出库。点击学校或食材可追溯流水。"}
                ${!d.priced?" 当前范围仅展示数量。":""}
                ${d.notes.length?`<details><summary>数据范围提示（${d.notes.length}）</summary>${d.notes.map(t=>`<div>${esc(t)}</div>`).join("")}</details>`:""}</div>
                <div class="rp-scroll">${grid(d,"detail")}</div>${pager(d,"page")}</div>`;
        }
        async function output(mode,uid){
            const r=await call("download",{filters:filters(),mode,uid},"POST");
            if(mode==="print"){
                const f=document.createElement("iframe");f.className="br-print";f.setAttribute("title","打印预览");
                f.onload=()=>{f.contentWindow.onafterprint=()=>f.remove();f.contentWindow.print()};
                f.srcdoc=r.html;document.body.append(f);setTimeout(()=>f.remove(),180000);
                return;
            }
            const a=document.createElement("a");
            a.href=URL.createObjectURL(new Blob([Uint8Array.from(atob(r.content),x=>x.charCodeAt(0))]));
            a.download=r.filename;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),15000);
        }
        async function load(delta={},page=1,reset=false){
            const id=++seq;
            dialog?.close();root.setAttribute("aria-busy","true");
            try{
                const next={...reset?{}:q,...delta};
                const r=await call("dashboard",{filters:JSON.stringify(next),page});
                if(seq!==id)return;
                d=r;q=r.filters;draw();
            }catch{
                if(id===seq)root.innerHTML=`<div class="rp-feedback">库存查询未完成，请检查日期和学校授权。${btn("home","返回总览")}</div>`;
            }finally{if(seq===id)root.removeAttribute("aria-busy")}
        }
        async function inspect(uid,page=1,line=""){
            const id=seq;
            const item=await call("detail",{filters:filters(),uid,page,line});
            if(id!==seq)return;
            chosen=uid;detailPage=page;
            show(item.fields.length?"库存流水与原单":"报表明细",
                item.fields.length?(line?btn("back","返回流水"):"")+fields(item.fields):
                `<details ${!item.total?"open":""}><summary>查看汇总依据</summary>${fields(item.summary)}</details>
                <h4>关联流水 <span>按已选范围显示</span></h4><div class="rp-box">${grid(item,"line")}</div>${pager(item,"more")}`,!item.fields.length);
        }
        async function archive(uid="",page=1){
            const id=seq;
            const r=await call("history",{filters:filters(),uid,page});
            if(id!==seq)return;
            archiveId=uid;
            if(uid){
                show(r.title,`<div class="rp-row">${btn("history","返回归档")}${r.export?outputs(uid):""}</div>
                    <p>${esc(r.caption)}</p><div class="rp-box">${grid(r)}</div>${pager(r,"snapshotPage")}`,true);
                return;
            }
            show("库存报表归档",`<p class="rp-note">按所选区域、学校、食堂与日期范围查询历史版本。单号和食材筛选仅作用于实时查询。</p>
            ${r.rows.length?r.rows.map(a=>`<div class="ir-history"><div><b>${esc(a.title)} · 第 ${a.revision} 版</b><small>${esc(a.school)}　${esc(a.period)}</small>
                <small>${a.priced?"含金额":"仅数量"}　归档于 ${esc(a.created)}</small></div>${btn("snapshot","查看",a.id)}</div>`).join(""):'<div class="rp-empty">当前范围暂无归档版本</div>'}${pager(r,"historyPage")}`);
        }
        const inputs=()=>Object.fromEntries([...root.querySelectorAll("input[name]")].map(n=>[n.name,n.value]));
        root.onchange=e=>{
            const {name,value}=e.target;
            if(e.target.tagName!=="SELECT")return;
            if(name==="term"){
                if(value==="")return;
                const t=d.terms[value];return load({start:t.start,end:t.end>d.today?d.today:t.end});
            }
            const changes={...inputs(),[name]:value};
            if(name==="area")changes.company="";
            if(["area","company"].includes(name))Object.assign(changes,{site:"",supplier:"",category:"",label:"",warehouse:"",measure:""});
            if(name==="site")changes.warehouse="";
            load(changes);
        };
        root.onkeydown=e=>{
            if(e.key==="Enter"&&e.target.tagName==="INPUT"&&!e.isComposing)load(inputs());
        };
        root.onclick=async e=>{
            const el=e.target.closest("button[data-act]");if(!el)return;
            const {act:a,value:v}=el.dataset;
            if(a==="close")return dialog.close();
            if(root.hasAttribute("aria-busy"))return;
            if(a==="home")return load({view:""},1,true);
            if(a==="refresh")return load({},d.page);
            if(a==="reset")return load({view:q.view},1,true);
            if(a==="page")return load({},Number(v));
            if(a==="view")return load(target(v,q));
            if(a==="dates")return load(dates(d.today,v));
            if(a==="range")return load(inputs());
            if(a==="help")return show("库存报表口径",guide);
            if(a==="save")return show("确认归档",`<h3>${esc(d.titles[q.view])}</h3><p>${esc(d.caption)}</p>
                <div class="rp-note">将保存当前筛选的全部 ${d.total} 行。后续修订只追加新版本，不修改库存。</div>${btn("archive","确认归档","","primary")}`);
            el.disabled=true;
            const id=seq;
            try{
                if(a==="detail")await inspect(v);
                if(a==="line")await inspect(chosen,detailPage,v);
                if(a==="more"||a==="back")await inspect(chosen,a==="more"?Number(v):detailPage);
                if(a==="archive"){
                    const r=await call("archive",{filters:filters(),fingerprint:d.fingerprint},"POST");
                    frappe.show_alert("已归档第 "+r.revision+" 版");
                    if(seq===id)await archive(r.id);
                }
                if(a==="history"||a==="historyPage")await archive("",a==="history"?1:Number(v));
                if(a==="snapshot"||a==="snapshotPage")await archive(a==="snapshot"?v:archiveId,a==="snapshot"?1:Number(v));
                if(["xlsx","pdf","print"].includes(a))await output(a,v);
                if(a==="preview"){
                    ai=await call("preview",{filters:filters()});
                    if(seq===id)show("库存数据解读",fields(Object.entries(ai.facts))+`<p>确认后通过 Frappe Flow 将上述匿名计数发送给 DeepSeek，仅供人工复核。</p>
                    ${btn("analyze","确认并分析","","primary")}<div class="br-ai" role="status"></div>`);
                }
                if(a==="analyze"){
                    const node=dialog.querySelector(".br-ai");node.textContent="正在分析…";
                    let r=await call("analyze",{filters:filters(),fingerprint:ai.fingerprint,consent:"DeepSeek"},"POST");
                    for(let i=0;i<45&&node.isConnected;i++){
                        await new Promise(resolve=>setTimeout(resolve,2000));
                        if(!node.isConnected)return;
                        r=await call("tongjianyun.canteen_ops.flow_assistant.result",{run:r.run},"POST");
                        if(r.status!=="Running"){node.textContent=r.text||r.message||"分析未完成";return}
                    }
                    node.textContent="已停止等待，请核对原始记录。";
                }
            }catch{
                if(dialog?.open)dialog.close();
                frappe.show_alert({message:"操作未完成，请核对查询范围、版本和权限。",indicator:"orange"});
            }finally{el.disabled=false}
        };
        w.showInventory=()=>load({view:frappe.get_route()[1]||""},1,true);
    };
    frappe.pages[route].on_page_show=w=>w.showInventory();
})();
