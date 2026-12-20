(()=>{
    "use strict";
    // {% include "tongjianyun/tongjianyun_supervision/finance_ui.js" %}
    const ui=typeof tjyFinanceUI==="function"?tjyFinanceUI():require("../../finance_ui.js")();
    const {money,period,esc,small,tag,btn,sel,table,empty,cash,schoolTitle,flags,filters,footer,saveCsv}=ui;
    const route="regional-settlements", api="tongjianyun.tongjianyun_supervision.regional_settlements.";
    const tabs=["学校结算汇总","结算单明细","供应商结算分析","结算趋势分析","异常结算监管"];
    const kinds=["by_school","details","suppliers","timeline","alerts"];
    const metrics=[["amount","结算总额"],["paid","已结算金额"],["pending","待结算金额"],["reviewing","审核中金额"]];
    const rate=v=>v==null?"—":Number(v).toFixed(1)+"%";
    const rank=rows=>rows.slice().sort((a,b)=>(a.amount==null)-(b.amount==null)||Number(b.amount)-Number(a.amount)||a.title.localeCompare(b.title,"zh-CN"));
    const showTab=(index,detailed)=>!!detailed||index===0||index===3;
    const isList=i=>i===1||i===4;
    if(typeof module!=="undefined"&&module.exports)module.exports={rank,rate,showTab,isList};
    if(typeof frappe==="undefined")return;
    const grid=pairs=>`<div class="rp-fields">${pairs.map(([k,v])=>`<div>${small(k)}<b>${esc(v||"—")}</b></div>`).join("")}</div>`;
    function cards(d){
        const s=d.summary;
        const cells=metrics.map(([key,name],i)=>[name,money(s[key]),["有效申请金额","已分摊付款","审核通过后未付","等待独立复核"][i]]);
        cells.push(["结算完成率",rate(s.rate),"已结算金额 ÷ 结算总额"],["异常结算",s.issues+" 笔","每单只计一次"]);
        return `<div class="rf-cards">${cells.map(([k,v,h])=>`<article><span>${k}</span><b title="${v}">${v}</b>${small(h)}</article>`).join("")}</div>
            <div class="rf-summary"><span>${d.by_school.length} 所学校 · 有效申请 ${s.valid} / ${s.count} 笔</span>
            <span>已结算 ${s.completed} 笔</span><span>撤回或驳回 ${s.closed} 笔</span><span>待核对 ${s.excluded} 笔</span>
            ${d.detailed&&s.issues?btn("tab","查看异常 ›","4","rf-warning"):""}
            ${small("按申请日期统计，进度截至当前。账面已结算不代表银行清算。")}</div>`;
    }
    function groupTable(rows,mode){
        const timeline=mode===3,suppliers=mode===2;
        const headings=[timeline?"申请期间":suppliers?"供应商":"学校","申请笔数",...metrics.map(x=>x[1]),"完成率","异常","操作"];
        if(timeline)headings.pop();
        return table(headings,(timeline?rows:rank(rows)).map(r=>{
            const name=timeline?esc(r.period):suppliers?esc(r.title)+small(r.schools+" 所学校"):btn("school",r.title,r.id,"link");
            const row=[name,r.count?`${r.count} 笔${small("有效 "+r.valid+" 笔")}`:"—",...metrics.map(([key])=>cash(r[key])),
                rate(r.rate),r.issues?tag(r.issues+" 笔","amber"):r.count?tag("未见异常","green"):"—"];
            if(!timeline)row.push(suppliers?btn("supplier","明细 ›",r.title,"link"):btn("school","查看 ›",r.id,"link"));
            return row;
        }));
    }
    function trend(d){
        if(!d.summary.count)return empty("暂无结算趋势","选择有申请记录的日期后重试。");
        const max=Math.max(1,...d.timeline.map(t=>Number(t.amount))),step=900/d.timeline.length;
        const bars=d.timeline.map((t,i)=>["amount","paid"].map((k,j)=>{
            if(t[k]==null)return "";
            const height=105*t[k]/max,w=Math.min(step*.35,23);
            return `<rect x="${(i+.5)*step+(j?0:-w)}" y="${110-height}" width="${w}" height="${height}" fill="${j?"#188361":"#a4c9ee"}"><title>${esc(t.period)} · ${metrics[j][1]} ${money(t[k])}</title></rect>`;
        }).join("")).join("");
        return `<div class="rf-trend"><div class="rp-row">${tag("结算总额","blue")} ${tag("已结算金额","green")} ${small("按申请期归集，周从周一开始")}</div>
            <svg viewBox="0 0 900 112" role="img" aria-label="结算金额趋势，明细见下表" preserveAspectRatio="none">${bars}</svg>
            <div>${esc(d.filters.start)}<span>${esc(d.filters.end)}</span></div></div>`+groupTable(d.timeline,3);
    }
    const stage=r=>tag(r.stage,r.stage==="已结算"?"green":r.stage==="待核对"?"red":r.stage==="待审核"?"amber":"blue");
    function list(d){
        if(!d.records.length)return empty("暂无符合条件的结算单","请核对申请日期、明细权限和筛选条件。");
        return table(["结算单 / 日期","学校 / 食堂","供应商","申请金额","已结算","待结算","进度","核对提示","操作"],
            d.records.map((r,i)=>[btn("detail",r.number,i,"link")+small(r.date),esc(schoolTitle(d,r.company))+small(r.canteen),
                esc(r.supplier)+small(r.invoice),cash(r.requested),cash(r.paid),cash(r.pending),stage(r)+small(r.bank),flags(r),btn("detail","查看 ›",i,"link")]));
    }
    function detail(d,r){
        const link=(k,label)=>`<div class="rf-event">${label}　${esc(r[k]?.join("、")||"暂无可核验记录")}</div>`;
        const chain=r.proof?link("orders","采购订单")+link("checks","到货验收")+link("receipts","采购入库"):"";
        const paid=r.proof&&r.payments?.length?`<h4>发票付款分摊</h4>${small("含申请前分摊 "+money(r.prior)+"，该部分已从本次结算扣除。")}
            <div class="rp-box">${table(["付款单 / 记账日","方式","分摊金额","勾兑日期"],r.payments.map(p=>[
            esc(p.number)+small(p.date),esc(p.method),cash(p.amount),esc(p.cleared||(p.bank?"待勾兑":"—"))]))}</div>`:"";
        return `<h3>${esc(r.number)}　${stage(r)}</h3><p>${esc(schoolTitle(d,r.company))} · ${esc(r.canteen)} · ${esc(r.supplier)}</p>
            ${grid([["申请金额",money(r.requested)],["本次已结算",money(r.paid)],["审核后待付",money(r.pending)],
            ["到期日",r.due],["审核状态",r.state],["银行核对",r.bank]])}
            <h4>办理进度</h4>${chain}
            <div class="rf-event">供应商对账　${esc(r.statement||"待核对")}</div><div class="rf-event">采购发票　${esc(r.invoice||"待核对")}</div>
            <div class="rf-event">发起申请　${esc(r.submitted)}</div><div class="rf-event">${esc(r.state)}　${esc(r.reviewed)}</div>
            ${r.state==="已通过"?`<div class="rf-event">${esc(r.stage)}　${esc(r.bank)}</div>`:""}
            <h4>核对提示</h4>${flags(r)}${paid}
            <div class="rp-note">${r.proof?"银行勾兑日来自已提交付款单，未连接银行实时清算。":"未授权查看采购来源及付款凭证。"}</div>`;
    }
    function school(r){
        return `<h3>${esc(r.title)}</h3>${grid([...metrics.map(([k,t])=>[t,money(r[k])]),["完成率",rate(r.rate)],["异常",r.issues+" 笔"]])}
        <p class="rp-note">有效 ${r.valid} 笔，已结算 ${r.completed} 笔，待核对 ${r.excluded} 笔，撤回或驳回 ${r.closed} 笔。</p>
        ${r.detail?btn("focus","查看结算单",r.id,"primary"):tag("仅有汇总权限")}
        ${r.ai?`<h4>智能解读</h4>${grid(Object.entries(r.ai.facts))}
        <p>确认后仅向 DeepSeek 发送以上匿名指标，不含学校、供应商及单号。</p>
        ${btn("ai","确认发送并解读")}<div class="st-output" role="status"></div>`:""}`;
    }
    const explain=`<h4>统计范围</h4><p>仅纳入由采购发票发起的线上结算。申请日决定统计期间，进度及分摊取当前状态。历史付款不会自动补成申请。不同本位币分别查看。</p>
        <h4>金额与完成率</h4><p>结算总额取有效申请时的应付余额，等于已结算、审核后待付和审核中金额之和。完成率按金额计算。撤回、驳回和依据不全的申请不计入金额。空白表示没有可核算数据。</p>
        <h4>异常核对</h4><p>将已提交付款单的发票分摊额扣除申请前已付部分，与当前未付余额核对。冲销、退货或差额无法核实时列为待核对。同校本次范围内相同银行账户、参考号及金额的多笔付款提示疑似重复。未勾兑仅提醒，不代表付款失败。</p>
        <p>明细和供应商分析仅包含获授权的学校，明细筛选不改变上方汇总。查看凭证、导出与打印需另行授权。</p>`;
    function printRows(title,d,rows){
        const frame=document.createElement("iframe");
        frame.style.cssText="position:fixed;left:-9999px;width:1100px;height:720px";
        document.body.append(frame);
        const doc=frame.contentDocument,win=frame.contentWindow;
        doc.title=title;
        doc.body.innerHTML=`<style>@page{size:landscape;margin:10mm}body{font:12px sans-serif}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{border:1px solid #bbb;padding:5px;overflow-wrap:anywhere}tr{break-inside:avoid}</style>
        <h2>${esc(title)}</h2><p>${esc(d.filters.start)} 至 ${esc(d.filters.end)} · ${esc(d.filters.currency)} · 按申请日统计，进度截至 ${esc(d.today)}</p>
        ${table(rows[0],rows.slice(1).map(row=>row.map(esc))) }`;
        win.onafterprint=()=>frame.remove();
        setTimeout(()=>frame.remove(),120000);
        win.focus();win.print();
    }

    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"线上结算监管",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-rp tjy-funds tjy-settlements";
        page.main.empty().append(root);
        let d,tab=0,preset="month",serial=0,dialog,selected;
        const read=key=>root.querySelector(`[name="${key}"]`)?.value||"";
        const request=async(method,args={},type="GET")=>(await frappe.call({
            method:method.includes(".")?method:api+method,args,type
        })).message;
        const query=()=>JSON.stringify(d.filters);
        const terms=()=>d.terms.filter(t=>t.start<=d.today).map(t=>({...t,end:t.end>d.today?d.today:t.end}));
        function show(title,body){
            if(dialog?.open)dialog.close();
            const el=document.createElement("dialog");
            dialog=el;
            el.setAttribute("aria-label",title);
            el.innerHTML=`<div class="rp-header"><h3>${esc(title)}</h3>${btn("close","关闭")}</div><div class="rp-body">${body}</div>`;
            root.append(el);el.onclose=()=>el.remove();el.showModal();
        }
        function tools(){
            const q=d.filters;
            if(tab===3)return `<div class="rp-filters">${sel("grain","时间粒度",q.grain,[["day","按日"],["week","按周"],["month","按月"]])}</div>`;
            if(!isList(tab))return "";
            return `<form class="rp-filters"><input type="search" aria-label="搜索结算单" placeholder="结算单、供应商、发票或对账单" name="search" value="${esc(q.search)}">
            ${sel("category","结算进度",q.category,[["","全部进度"],...d.stages])}
            ${q.supplier?btn("remove","供应商 · "+q.supplier+" ×"):""}
            ${tab===4?sel("exception","异常类型",q.exception,["全部异常",...d.flags]):""}
            <button type="submit" class="primary">筛选</button>${btn("clear","清除","","link")}</form>`;
        }
        function render(){
            if(!showTab(tab,d.detailed))tab=0;
            const body=()=>[()=>groupTable(d.by_school,0),()=>list(d),()=>d.suppliers.length?groupTable(d.suppliers,2):
                empty("暂无供应商结算","仅统计已授权明细的学校。"),()=>trend(d),()=>list(d)][tab]();
            root.innerHTML=`<div class="rp-header"><div><h3>线上结算监管 ${tag(d.filters.currency||"本位币","green")}</h3></div>
                ${btn("guide","统计口径","","link")}
                ${d.can_export?btn("print","打印")+btn("export","导出报表","","primary"):tag("当前范围未获导出权限")}</div>
                ${filters({...d,terms:terms()},preset)}${cards(d)}
                <section class="rp-panel"><div class="rp-tabs">${tabs.map((t,i)=>showTab(i,d.detailed)?btn("tab",t,i,tab===i?"active":""):"").join("")}
                ${d.detailed<d.by_school.length?small("明细授权 "+d.detailed+" / "+d.by_school.length+" 所"):""}</div>
                ${tools()}<div class="rp-scroll">${d.by_school.length?body():empty("暂无可查看学校","请核对线上结算汇总授权。")}</div>
                ${isList(tab)?footer(d):""}</section>`;
        }
        async function load(changes={},page=1,size=d?.size||20,reset=false){
            const id=++serial;
            if(dialog?.open)dialog.close();
            root.setAttribute("aria-busy","true");
            try{
                const result=await request("dashboard",{filters:JSON.stringify(reset?{}:{...d?.filters,...changes}),page,size});
                if(id!==serial)return;
                d=result;
                if(preset.startsWith("term-")){
                    const i=terms().findIndex(t=>t.start===d.filters.start&&t.end===d.filters.end);
                    preset=i<0?"custom":"term-"+i;
                }
                render();
            }catch(e){
                if(id===serial)root.innerHTML=empty("读取失败","请核对日期和学校授权。")+btn("reset","重新加载");
                throw e;
            }finally{if(id===serial)root.removeAttribute("aria-busy");}
        }
        const clear=()=>({category:"",search:"",supplier:"",exception:tab===4?"全部异常":""});
        root.onsubmit=e=>{e.preventDefault();return load({search:read("search"),category:read("category"),exception:read("exception")});};
        root.onchange=e=>{
            const {name,value}=e.target;
            if(name==="area")return load({...clear(),area:value,company:"",currency:""});
            if(name==="company")return load({...clear(),company:value,currency:""});
            if(name==="currency")return load({...clear(),currency:value});
            if(name==="size")return load({},1,Number(value));
            if(name==="grain")return load({grain:value});
            if(["category","exception"].includes(name))return load({[name]:value,search:read("search")});
            if(name==="period"){
                preset=value;
                if(value!=="custom")return load(period(d.today,value,terms()));
            }
            if(name==="start"||name==="end"){preset="custom";root.querySelector('[name="period"]').value=preset;}
        };
        async function analyze(b){
            const output=dialog.querySelector(".st-output");
            output.textContent="正在生成，仅供人工核对…";
            try{
                let result=await request("analyze",{company:selected.id,filters:query(),fingerprint:selected.ai.fingerprint,consent:"DeepSeek"},"POST");
                for(let i=0;i<45&&dialog?.open&&b.isConnected;i++){
                    await new Promise(resolve=>setTimeout(resolve,2000));
                    if(!b.isConnected)return;
                    result=await request("tongjianyun.canteen_ops.flow_assistant.result",{run:result.run},"POST");
                    if(result.status!=="Running"){
                        output.textContent=result.text||result.message||"本次未生成建议。";return;
                    }
                }
                output.textContent="已停止等待，可继续核对原始数据。";
            }catch(e){output.textContent="智能解读未完成，可继续核对原始数据。";throw e;}
        }
        root.onclick=async e=>{
            const b=e.target.closest("[data-action]");
            if(!b||b.disabled)return;
            const {action,value}=b.dataset;
            if(action==="close")return dialog.close();
            if(action==="guide")return show("统计口径",explain);
            if(action==="reset"){preset="month";tab=0;return load({},1,20,true);}
            if(action==="apply"){
                const start=read("start"),end=read("end");
                if(!start||!end||end>d.today||start>end||Date.parse(end)-Date.parse(start)>=366*86400000)
                    return frappe.show_alert({message:"请选择截至今天、最多 366 天的日期范围",indicator:"orange"});
                return load({start,end});
            }
            if(action==="tab"){tab=Number(value);return load(clear());}
            if(action==="clear")return load(clear());
            if(action==="remove")return load({supplier:""});
            if(action==="page")return load({},Number(value));
            if(action==="focus"||action==="supplier"){tab=1;return load({...clear(),[action==="focus"?"company":"supplier"]:value});}
            b.disabled=true;
            const id=serial;
            try{
                if(action==="school"){
                    const r=await request("preview",{filters:query(),company:value});
                    if(id===serial){selected=r;show("学校结算详情",school(r));}
                }
                if(action==="detail"){
                    const {number,company}=d.records[Number(value)];
                    const r=await request("detail",{number,company,filters:query()});
                    if(id===serial)show("结算单详情",detail(d,r));
                }
                if(action==="ai")await analyze(b);
                if(action==="print"||action==="export"){
                    const output=action==="print"?"print":"csv",name=tabs[tab];
                    const result=await request("download",{kind:kinds[tab],output,filters:query()},"POST");
                    if(id!==serial)return;
                    if(action==="print")printRows(name,d,result);
                    else saveCsv(result,name+"-"+d.filters.start+"-"+d.filters.end+"-"+d.filters.currency);
                }
            }finally{b.disabled=false;}
        };
        wrapper.loadSettlements=()=>load();
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.loadSettlements();
})();
