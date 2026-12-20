(()=>{
    "use strict";
    // {% include "tongjianyun/tongjianyun_supervision/finance_ui.js" %}
    const ui=typeof tjyFinanceUI==="function"?tjyFinanceUI():require("../../finance_ui.js")();
    const {esc,small,btn,tag,table,empty,sel,period,share,money,cash,schoolTitle,flags,footer,saveCsv}=ui;
    const route="regional-stock-funds",api="tongjianyun.tongjianyun_supervision.regional_stock_funds.";
    const tabs=["学校库存资金","食材资金分析","库存资金明细","库存资金趋势","库存周转分析","异常资金监管"];
    const cards=[["期初库存金额","opening","期初账面余额"],["本期入库金额","inbound","不含仓间调入"],["本期出库金额","outbound","含耗用、退货和损耗"],
        ["期末库存金额","closing","截至所选日期"],["临期库存金额","expiring","按期末估值分摊"],["库存损耗金额","loss","已包含在出库中"]];
    const ranked=rows=>rows.slice().sort((a,b)=>(a.closing==null)-(b.closing==null)||Number(b.closing)-Number(a.closing)||a.title.localeCompare(b.title,"zh-CN"));
    const canList=tab=>tab===2||tab===5;
    const num=v=>v==null?"—":Number(v).toLocaleString("zh-CN",{maximumFractionDigits:6});
    function trendPoints(rows){
        const values=rows.map(r=>Number(r.closing)),top=Math.max(0,...values),low=Math.min(0,...values);
        return values.map((value,i)=>({x:rows.length===1?440:8+864*i/(rows.length-1),y:10+106*(top-value)/(top-low||1)}));
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={ranked,cards,trendPoints,canList};
    if(typeof frappe==="undefined")return;
    const button=(r,d)=>d.schools.find(s=>s.id===r.id)?.detail?btn("school",r.title,r.id,"link"):esc(r.title);
    const hint="请在「食堂资质与场所档案」核对食堂仓库，并确认采购验收、领用或盘点已过账。";
    function coverage(d){
        return `<div class="rf-message">${esc(hint)}<br>统计当前已启用食堂绑定的原料仓、厨房仓和隔离仓。重复绑定及归属异常的仓库不计入，仓库中的非标准食材单列提醒。</div>`+
            table(["学校","库存账","核对说明"],d.by_school.map(s=>[esc(s.title),s.reported?tag("已有流水","green"):tag("暂无流水","amber"),
                s.issues_text.map(esc).join("<br>")||"仓库可核对"]));
    }
    function metrics(d){
        const s=d.summary,missing=d.by_school.filter(x=>x.issues_text.length),reported=d.by_school.filter(x=>x.reported).length;
        const notes=missing.length===1?missing[0].title+" · "+missing[0].issues_text[0]:`${missing.length} 所学校需核对`;
        return `<div class="rf-cards sf-cards">${cards.map(([title,key,note])=>`<article><span>${title}</span><b title="${money(s[key])}">${money(s[key])}</b>${small(key==="expiring"&&s.unpriced?`${s.unpriced} 项效期或估值待核对`:note)}</article>`).join("")}</div>
            <div class="rf-summary"><span>${reported} / ${d.by_school.length} 所有流水</span><span>调拨净额 ${cash(s.transfer)}</span>
            <span>调整 ${cash(s.adjustment)}</span><span>核对差额 ${cash(s.variance)}</span><span>过期估算 ${cash(s.expired)}</span>
            ${d.detailed&&s.issues?btn("issues",`异常 ${s.issues} 项 ›`,"","rf-warning"):small("异常 "+(reported?s.issues:"—")+" 项")}
            ${missing.length?btn("coverage",notes+" ›","","rf-warning"):""}</div>`;
    }
    function schools(d){
        return table(["排名","学校","食材种类","期初金额","入库","出库","期末金额","资金占比","在册生人均","数据核对"],ranked(d.by_school).map((r,i)=>[
            r.closing==null?"—":i+1,button(r,d),r.reported?r.foods:"—",cash(r.opening),cash(r.inbound),cash(r.outbound),
            `<strong>${money(r.closing)}</strong>`,share(r.closing,d.summary.closing),cash(r.per_student),
            r.issues_text.length?btn("coverage",r.issues_text[0],"","rf-warning"):r.issues?tag(`${r.issues} 项异常`,"amber"):tag("已核对","green")]));
    }
    function categories(d){
        return table(["食材分类","食材种类","期初金额","入库","出库","期末金额","资金占比","临期估算","过期估算","损耗"],
            ranked(d.categories).map(r=>[d.detailed?btn("category",r.title,r.title,"link"):esc(r.title),r.foods,cash(r.opening),cash(r.inbound),
                cash(r.outbound),cash(r.closing),share(r.closing,d.summary.closing),cash(r.expiring),cash(r.expired),cash(r.loss)]));
    }
    function records(d){
        if(!d.total)return empty("没有匹配的库存明细","请调整食堂、仓库或异常类型筛选。");
        return table(["食材 / 编码","学校 / 食堂","仓库","期末数量","估值单价","期末金额","临期估算","库存状态","操作"],
            d.records.map(r=>[btn("detail",r.food,r.key,"link")+small(r.code),esc(schoolTitle(d,r.company))+small(r.canteen),esc(r.warehouse)+small(r.kind),
                `${num(r.qty)} ${esc(r.unit)}`,cash(r.rate),`<strong>${money(r.closing)}</strong>`,cash(r.expiring),flags(r),btn("detail","查流水",r.key,"link")]));
    }
    function trend(d){
        if(!d.timeline.length)return empty("暂无库存趋势",hint);
        const pts=trendPoints(d.timeline),coords=pts.map(p=>p.x+","+p.y).join(" ");
        return `<div class="rf-trend"><div class="rp-row"><b>期末库存资金</b>${tag(d.filters.currency,"green")} ${small("按期末账面余额绘制")}</div>
            <svg viewBox="0 0 880 130" preserveAspectRatio="none" role="img" aria-label="库存资金变动，具体金额见下表">
            <path d="M0 10H880M0 63H880M0 116H880" stroke="#d9e9e2"/>
            <polyline points="${coords}" fill="none" stroke="#168260" stroke-width="2.5" vector-effect="non-scaling-stroke"/>
            ${pts.map((p,i)=>`<circle cx="${p.x}" cy="${p.y}" r="${pts.length>60?1:3.5}" fill="#168260"><title>${esc(d.timeline[i].period)} · ${money(d.timeline[i].closing)}</title></circle>`).join("")}</svg>
            <div>${esc(d.filters.start)}<span>${esc(d.filters.end)}</span></div></div>`+
            table([d.filters.grain==="week"?"周一所在日":"期间","期初","入库","出库","其中损耗","调拨净额","调整","核对差额","期末"],
                d.timeline.map(r=>[esc(r.period),cash(r.opening),cash(r.inbound),cash(r.outbound),cash(r.loss),cash(r.transfer),cash(r.adjustment),cash(r.variance),cash(r.closing)]));
    }
    function turnover(d){
        return table(["学校","期初金额","期末金额","领用 / 耗用成本","周转率（次）","周转天数","长期未动","异常项"],
            ranked(d.by_school).map(r=>[button(r,d),cash(r.opening),cash(r.closing),cash(r.used),cash(r.turnover),cash(r.days),
                r.reported?r.idle:"—",r.reported?r.issues:"—"]));
    }
    function listTools(d,tab){
        const q=d.filters;
        return `<div class="rp-filters sf-tools"><input aria-label="搜索库存" type="search" name="search" value="${esc(q.search)}" placeholder="查找食材、编码或仓库">
            ${sel("site","食堂",q.site,[["","全部食堂"],...d.sites])}${sel("warehouse","仓库",q.warehouse,[["","全部仓库"],...d.warehouses])}
            ${sel("category","食材分类",q.category,[["","全部分类"],...d.categories.map(r=>r.title)])}
            ${sel("exception","异常类型",q.exception,[...(tab===5?[]:[["","全部状态"]]),"全部异常",...d.flags])}
            ${btn("apply","筛选")}${btn("clear","清除","","link")}</div>
            <div class="rp-note">可查 ${d.detailed} / ${d.by_school.length} 所学校明细 · 此处筛选仅影响明细及明细导出</div>`;
    }
    function detail(d,r){
        const fields=[["学校",schoolTitle(d,r.company)],["食堂",r.canteen],["仓库",r.warehouse],["期初金额",money(r.opening)],["本期入库",money(r.inbound)],["本期出库",money(r.outbound)],
            ["调拨净额",money(r.transfer)],["盘点及估值调整",money(r.adjustment)],["核对差额",money(r.variance)],["期末数量",num(r.qty)+" "+r.unit],["期末估值单价",money(r.rate)],["期末余额",money(r.closing)]];
        return `<h3>${esc(r.food)} ${tag(r.code)}</h3><div class="rp-row">${flags(r)} ${small(d.filters.start+" 至 "+d.filters.end+" · "+d.filters.currency)}</div>
            <div class="rp-fields">${fields.map(([key,value])=>`<div>${small(key)}<b>${esc(value)}</b></div>`).join("")}</div>
            <h4>资金变动 <span>共 ${r.total} 条 · 最近出入库 ${esc(r.last||"—")}</span></h4>
            ${r.total?`<div class="rp-box">${table(["日期 / 单号","业务","数量变动","金额变动","结存数量","结存金额"],
                r.history.map(e=>[esc(e.date+" "+e.time)+small(e.number),esc(e.label),num(e.qty),cash(e.delta),num(e.after),cash(e.balance)]))}</div>`:small("期间无库存流水，沿用上期结存")}
            ${r.total>50?`<div class="rp-row">${btn("history","上一页",r.page-1,"",r.page<=1)}${r.page} / ${Math.ceil(r.total/50)}${btn("history","下一页",r.page+1,"",r.page*50>=r.total)}</div>`:""}
            <h4>批次效期 <span>临期阈值 ${r.warning} 天 · 金额为按数量分摊的估算值</span></h4>
            ${r.lots.length?`<div class="rp-box">${table(["批次","数量","到期日","状态","估算金额"],r.lots.map(x=>[esc(x.number),num(x.qty),esc(x.expiry||"—"),esc(x.state),cash(x.estimate)]))}</div>`:small("无可核对的在库批次")}
            <div class="rp-note">损耗 ${money(r.loss)}，计入本期出库。${r.idle==null?"":"距最近出入库 "+r.idle+" 天。"}</div>`;
    }
    function help(){
        return `<h4>金额核对</h4><p>期末金额 = 期初 + 入库 − 出库 + 调拨净额 + 盘点及估值调整 + 核对差额。取各仓各物料最近一笔有效库存账的结存金额。差额非零时核查流水，不自动调账。</p>
            <h4>范围与日期</h4><p>按现有食堂仓库归属查询已过账记录，分本位币汇总。历史数据会随补录和重估更新。无仓库或无流水显示“—”，有流水且结清显示零。人均按截止日在册人数计算。</p>
            <h4>损耗与效期</h4><p>厨房标记的损耗属于出库，盘亏属于调整。批次量与账存一致时按期末账面金额分摊，临期按学校预警天数判断，默认 7 天。缺批次、效期或估值时不推算合计。</p>
            <h4>周转与异常</h4><p>周转率 = 本期领用及耗用成本 ÷ 期初期末平均库存金额，周转天数 = 查询天数 ÷ 周转率。分母无效或存在负库存、金额不平时不计算。连续 30 天没有出入库的正库存标记为长期未动，供人工核对。</p>`;
    }
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"库存资金监管",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-rp tjy-funds tjy-stock-funds";
        page.main.empty().append(root);
        const read=name=>root.querySelector(`[name="${name}"]`)?.value;
        const invoke=async(method,args)=>(await frappe.call({method:api+method,type:method==="download"?"POST":"GET",args})).message;
        let data,tab=0,preset="month",revision=0,live=false,timer,active,dialog;
        const blank={search:"",category:"",site:"",warehouse:"",exception:""};
        function show(title,body){
            if(dialog?.open)dialog.close();
            const el=document.createElement("dialog");
            dialog=el;
            el.setAttribute("aria-label",title);
            el.innerHTML=`<div class="rp-header"><h3>${esc(title)}</h3>${btn("close","关闭")}</div><div class="rp-body">${body}</div>`;
            root.append(el);
            el.onclose=()=>el.remove();
            el.showModal();
        }
        function render(){
            const d=data,list=canList(tab),q=d.filters;
            const panel=[schools,categories,records,trend,turnover,records][tab];
            const dt=ui.filters({...d,terms:d.terms.filter(t=>t.start<=d.today)},preset);
            const content=!d.by_school.length?empty("暂无授权学校","请联系管理员开通学校库存资金汇总。"):
                d.summary.closing==null&&tab!==0?empty("暂无可核对的库存流水",hint):panel(d);
            const nav=tabs.map((title,i)=>canList(i)&&!d.detailed?"":btn("tab",title,i,i===tab?"active":"")).join("");
            root.innerHTML=`<div class="rp-header"><div><h3>${live?"实时库存监管":"库存资金监管"} ${tag(q.currency||"本位币","green")}</h3></div>
                ${btn("help","统计口径","","link")}${btn("coverage","数据核对")}${btn("switch",live?"历史资金":"实时库存")}
                ${d.can_export?btn("export",list?"导出明细":"导出学校汇总","","primary",list&&!d.total):tag("当前范围未获导出权限")}</div>
                ${dt}${metrics(d)}
                <section class="rp-panel"><div class="rp-tabs">${nav}${!d.detailed?tag("仅可查汇总"):""}</div>
                ${list?listTools(d,tab):""}
                ${tab===3?`<div class="rp-filters">${sel("grain","粒度",q.grain,[["day","按日"],["week","按周"],["month","按月"]])}${small("按期间最后账面余额展示")}</div>`:""}
                <div class="rp-scroll">${content}</div>${list?footer(d):""}</section>`;
            if(live){
                root.querySelectorAll('[name="period"],.rf-dates').forEach(el=>el.remove());
                root.querySelector(".rf-filters").insertAdjacentHTML("beforeend",small("本月至今 · 查询于 "+d.checked+" · 每 30 秒刷新"));
            }
        }
        async function load(changes={},pageNo=1,size=data?.size||20,reset=false,auto=false){
            const serial=++revision;
            const filters=reset?{}:{...data?.filters,...changes};
            filters.current=live?"1":"";
            if(!canList(tab))Object.assign(filters,blank);
            if(tab===5&&!filters.exception)filters.exception="全部异常";
            if(!auto)root.setAttribute("aria-busy","true");
            const scroll=auto?root.querySelector(".rp-scroll"):null;
            try{
                const result=await invoke("dashboard",{filters:JSON.stringify(filters),page:pageNo,size});
                if(serial!==revision)return;
                if(auto&&(dialog?.open||root.contains(document.activeElement)&&document.activeElement.matches("input,select")))return;
                data=result;
                if(canList(tab)&&!data.detailed)tab=0;
                if(preset.startsWith("term-")){
                    const i=terms().findIndex(t=>t.start===data.filters.start&&clampEnd(t)===data.filters.end);
                    preset=i<0?"custom":"term-"+i;
                }
                render();
                if(scroll)root.querySelector(".rp-scroll").scrollTo(scroll.scrollLeft,scroll.scrollTop);
            }catch(err){
                if(serial===revision)root.innerHTML=empty("未能读取库存资金","请核对账号授权及日期范围。")+btn("reset","重新加载");
                console.error(err);
            }finally{if(serial===revision)root.removeAttribute("aria-busy");}
        }
        const terms=()=>data.terms.filter(t=>t.start<=data.today);
        const clampEnd=t=>t.end>data.today?data.today:t.end;
        function apply(){
            const start=read("start"),end=read("end");
            if(!live&&(!start||!end||start>end||end>data.today||Date.parse(end)-Date.parse(start)>=366*86400000)){
                frappe.show_alert({message:"请选择截至今天、最多 366 天的日期范围",indicator:"orange"});return;
            }
            load({...(!live?{start,end}:{}),search:read("search")||"",category:read("category")||"",exception:read("exception")||"",
                warehouse:read("warehouse")||"",site:read("site")||""});
        }
        root.onchange=e=>{
            const {name,value}=e.target;
            if(name==="period"){
                preset=value;
                if(value!=="custom"){
                    const picked=period(data.today,value,terms());
                    load({...picked,end:clampEnd(picked)});
                }
            }else if(name==="start"||name==="end"){
                preset="custom";root.querySelector('[name="period"]').value=preset;
            }else if(name==="area")load({...blank,area:value,company:"",currency:""});
            else if(name==="company")load({...blank,company:value,currency:""});
            else if(name==="currency")load({...blank,currency:value});
            else if(name==="size")load({},1,Number(value));
            else if(name==="grain")load({grain:value});
            else if(name==="site"){root.querySelector('[name="warehouse"]').value="";apply();}
            else if(["warehouse","category","exception"].includes(name))apply();
        };
        root.onkeydown=e=>{if(e.key==="Enter"&&e.target.matches("input")){e.preventDefault();apply();}};
        root.onclick=async e=>{
            const b=e.target.closest("[data-action]");
            if(!b||b.disabled)return;
            const {action,value}=b.dataset;
            if(action==="close")return dialog.close();
            if(action==="help")return show("库存资金统计口径",help());
            if(action==="coverage")return show("仓库与数据核对",coverage(data));
            if(action==="switch")return live?frappe.set_route(route):frappe.set_route(route,"current");
            if(action==="reset"){preset="month";return load({},1,20,true);}
            if(action==="tab"){tab=Number(value);return load(blank);}
            if(action==="issues"){tab=5;return load(blank);}
            if(action==="school"){tab=2;return load({...blank,company:value});}
            if(action==="category"){tab=2;return load({...blank,category:value});}
            if(action==="page")return load({},Number(value));
            if(action==="apply")return apply();
            if(action==="clear")return load(blank);
            const serial=revision,filters=JSON.stringify(data.filters);
            b.disabled=true;
            try{
                if(action==="export"){
                    const csv=await invoke("download",{filters,kind:canList(tab)?"records":"summary"});
                    if(serial===revision)saveCsv(csv,"库存资金"+(canList(tab)?"明细":"学校汇总")+"-"+data.filters.end);
                }else if(action==="detail"||action==="history"){
                    if(action==="detail")active=data.records.find(r=>r.key===value);
                    const row=await invoke("detail",{company:active.company,key:active.key,filters,page:action==="history"?Number(value):1});
                    if(serial===revision)show("库存资金详情",detail(data,row));
                }
            }finally{b.disabled=false;}
        };
        wrapper.showStockFunds=()=>{
            clearInterval(timer);
            live=frappe.get_route()[1]==="current";
            page.set_title?.(live?"实时库存监管":"库存资金监管");
            tab=live?2:0;preset="month";
            root.innerHTML=empty("正在核对库存账…","按已授权学校、仓库和食材汇总");
            if(live)timer=setInterval(()=>{
                if(!root.isConnected||frappe.get_route()[0]!==route){clearInterval(timer);return;}
                if(!data||document.hidden||!root.getClientRects().length||dialog?.open||root.hasAttribute("aria-busy")||
                    root.querySelector("input:focus,select:focus,button:disabled[data-action=detail]")||
                    (read("search")||"")!==data.filters.search)return;
                load({},data.page,data.size,false,true);
            },30000);
            return load({},1,20,true);
        };
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.showStockFunds();
})();
