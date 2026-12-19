(()=>{
    "use strict";
    const route="regional-funds", api="tongjianyun.tongjianyun_supervision.regional_funds.";
    const tabs=["收入明细","学校收入分析","收入分类分析","收入趋势分析","异常收入监管"];
    const overview=["学校收支","收支趋势","数据核对"];
    const money=v=>v==null?"—":Number(v).toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:4});
    const percent=v=>v==null?"—":`${Number(v)>0?"+":""}${Number(v).toFixed(1)}%`;
    const share=(v,total)=>total>0&&v!=null?(100*v/total).toFixed(1)+"%":"—";
    const move=(v,n)=>new Date(Date.parse(v)+86400000*n).toISOString().slice(0,10);
    function period(today,kind,terms){
        let start=today,end=today,grain="day";
        if(kind==="week")start=move(today,-((new Date(today).getUTCDay()+6)%7));
        if(kind==="month")start=today.slice(0,7)+"-01";
        if(kind==="year"){start=today.slice(0,4)+"-01-01";grain="month";}
        if(kind.startsWith("term-")){
            const term=terms[Number(kind.slice(5))];
            if(!term)return null;
            ({start,end}=term);
            grain="week";
        }
        return {start,end,grain};
    }
    function rankings(schools){
        return schools.slice().sort((a,b)=>(a.income==null)-(b.income==null)||Number(b.income)-Number(a.income)||a.title.localeCompare(b.title,"zh-CN"));
    }
    function indicators(d,income){
        const t=d.summary,lookup=label=>d.categories.find(c=>c.title===label)?.income;
        return income?[["收入总额",t.income,"总账确认"],["实际到账",t.received,"账面收款，未扣退款"],
            ["学生伙食费",lookup("学生伙食费"),"按收入类别"],["财政补助",lookup("财政补助"),"按收入类别"],
            ["其他收入",lookup("其他收入"),"教职工餐费等另列"],["当前待收",t.open,"本期单据未收余额"]]:
            [["收入总额",t.income,"总账确认"],["费用总额",t.expense,"费用类科目"],["收支差额",t.balance,"收入减费用"],
            ["实际到账",t.received,"账面收款，未扣退款"],["实际退款",t.refund,"账面已付"],["净到账",t.net,"到账减退款"]];
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={money,percent,share,period,indicators,rankings};
    if(typeof frappe==="undefined")return;
    const esc=value=>frappe.utils.escape_html(String(value??"")).replaceAll('"',"&quot;").replaceAll("'","&#39;");
    const small=text=>`<small>${esc(text)}</small>`;
    const tag=(text,color="")=>`<span class="rp-tag ${color}">${esc(text)}</span>`;
    const btn=(action,title,value="",cls="",disabled=false)=>`<button type="button" class="${cls}" data-action="${action}" data-value="${esc(value)}" ${disabled?"disabled":""}>${esc(title)}</button>`;
    const sel=(key,title,value,options)=>`<select name="${key}" aria-label="${esc(title)}">${options.map(o=>{
        const [id,text]=Array.isArray(o)?o:[o,o];
        return `<option value="${esc(id)}" ${id===value?"selected":""}>${esc(text)}</option>`;
    }).join("")}</select>`;
    const table=(headers,rows)=>`<table><thead><tr>${headers.map(h=>`<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map(r=>`<tr>${r.map(c=>`<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    const empty=(title,hint)=>`<div class="rf-empty"><b>${esc(title)}</b>${small(hint)}</div>`;
    const cash=v=>`<span class="rf-num ${v<0?"rf-negative":""}">${money(v)}</span>`;
    const schoolTitle=(d,id)=>d.schools.find(s=>s.id===id)?.title||id;
    const schoolLink=s=>btn("school",s.title,s.id,"link");
    const flags=r=>r.flags.length?r.flags.map(v=>tag(v,"amber")).join(" "):tag("未见异常","green");
    const coverageText=d=>`${d.by_school.length} 所学校 · ${d.by_school.filter(s=>s.reported).length} 所有数据`;
    const blankHint="请在「膳食与食堂 → 基础设置 → 地方采购与财务流程」核对食堂成本中心及政策有效期。";
    function filters(d,preset){
        const q=d.filters,schools=d.schools.filter(s=>!q.area||s.areas.includes(q.area));
        const currencies=[...new Set(schools.map(s=>s.currency))].sort();
        const terms=d.terms.map((term,i)=>["term-"+i,`${term.title} · ${term.start} 至 ${term.end}`]);
        return `<div class="rf-filters">${d.areas.length?sel("area","行政区划",q.area,[["","全部辖区"],...d.areas.map(a=>[a.id,a.title])]):""}
            ${sel("company","学校",q.company,[["","全部学校"],...schools.map(s=>[s.id,s.title])])}
            ${currencies.length>1&&!q.company?sel("currency","本位币",q.currency,currencies):""}
            ${sel("period","时间范围",preset,[["today","今天"],["week","本周至今"],["month","本月至今"],["year","本年至今"],["custom","自定义日期"],...terms])}
            <div class="rf-dates"><input type="date" aria-label="开始日期" name="start" value="${esc(q.start)}"><span>至</span><input type="date" aria-label="结束日期" name="end" value="${esc(q.end)}"></div>
            ${btn("apply","查询","","primary")}${btn("reset","重置","","link")}</div>`;
    }
    function kpis(d,income){
        const issues=d.by_school.filter(r=>r.issues_text.length);
        const cards=indicators(d,income).map(([label,value,hint])=>`<article><span>${label}</span><b title="${money(value)}">${money(value)}</b>${small(hint)}</article>`).join("");
        const tip=issues.length===1?(d.by_school.length>1?issues[0].title+" · ":"")+issues[0].issues_text[0]:`${issues.length} 所学校需核对数据`;
        return `<div class="rf-cards">${cards}</div><div class="rf-summary">
            <span>${esc(coverageText(d))}</span>${income?`<span>应收 ${cash(d.summary.billed)}</span><span>退款 ${cash(d.summary.refund)}</span><span>净到账 ${cash(d.summary.net)}</span>`:""}
            <span>收入环比 ${percent(d.summary.previous_rate)}</span><span>同比 ${percent(d.summary.year_ago_rate)}</span>
            ${issues.length?btn("coverage",tip+" ›","","rf-warning"):""}</div>`;
    }
    function schoolsTable(d,income){
        const ranked=rankings(d.by_school);
        if(!ranked.length)return empty("暂无可查看的学校","请核对学校档案及区域资金授权。");
        const state=s=>s.issues_text.length?btn("coverage",s.issues_text[0],s.id,"rf-warning"):tag("有数据","green");
        if(!income)return table(["学校","收入总额","费用总额","收支差额","实际到账","退款","净到账","数据说明"],
            ranked.map(s=>[schoolLink(s),cash(s.income),cash(s.expense),cash(s.balance),cash(s.received),cash(s.refund),cash(s.net),state(s)]));
        return table(["排名","学校","收入总额","收入占比","实际到账","退款","应收","当前待收","异常记录","数据说明"],
            ranked.map((s,i)=>[s.income==null?"—":i+1,schoolLink(s),cash(s.income),share(s.income,d.summary.income),
                cash(s.received),cash(s.refund),cash(s.billed),cash(s.open),s.reported?s.issues:"—",state(s)]));
    }
    function categories(d){
        return table(["收入分类","收入总额","占总收入","实际到账","退款","应收","当前待收","异常记录"],d.categories.map(c=>[
            d.detailed?btn("category",c.title,c.title,"link"):esc(c.title),cash(c.income),share(c.income,d.summary.income),cash(c.received),
            cash(c.refund),cash(c.billed),cash(c.open),c.issues||"—"]));
    }
    function coverage(d,id){
        const rows=d.by_school.filter(s=>!id||s.id===id);
        return `<div class="rf-message">${esc(blankHint)}<br>同一成本中心按有效日期去重。缺少配置或仅覆盖部分日期时，汇总仅包含可核实的记录。</div>`+
            table(["学校","统计情况","数据说明"],rows.map(s=>[esc(s.title),tag(s.reported?"有数据":"无可统计数据",s.reported?"green":"amber"),s.issues_text.map(esc).join("<br>")||"已覆盖查询日期"]));
    }
    function trends(d,income){
        const other=income?"received":"expense",label=income?"实际到账":"费用总额";
        const t=d.summary;
        const compare=[["环比",t.previous,t.previous_rate],["同比",t.year_ago,t.year_ago_rate]].map(([title,base,rate],i)=>
            `<span>收入${title} <b>${percent(rate)}</b>${small(d.comparison_dates[i].join(" 至 ")+" · "+money(base))}</span>`).join("");
        const timeline=d.timeline;
        const data=timeline.flatMap(x=>[x.income,x[other]]).filter(x=>x!=null).map(Number);
        if(!data.length)return empty("所选期间暂无趋势数据","没有符合统计条件的分录，空缺日期不补零。");
        const max=Math.max(0,...data),min=Math.min(0,...data),range=(max-min)||1;
        const step=880/timeline.length,y=v=>12+110*(max-v)/range;
        const marks=timeline.map((row,i)=>["income",other].map((key,j)=>{
            if(row[key]==null)return "";
            const x=step*(i+0.5)+(j?1:-1)*Math.min(14,step*.21);
            const v=y(Number(row[key]));
            return `<rect x="${x-Math.min(12,step*.17)}" y="${Math.min(y(0),v)}" rx="1.5" width="${Math.min(24,step*.34)}" height="${Math.max(1,Math.abs(y(0)-v))}" fill="${j?"#7399c5":"#15835e"}"><title>${esc(row.period)} ${j?label:"收入"} ${money(row[key])}</title></rect>`;
        }).join("")).join("");
        return `<div class="rf-trend"><div class="rp-row"><b>收入趋势</b>${tag("收入","green")} ${tag(label,"blue")}${compare}</div>
            <svg role="img" aria-label="收入与${label}趋势，具体数值见下表" viewBox="0 0 880 137" preserveAspectRatio="none">
            <path stroke="#dfebe6" d="M0 ${y(0)}h880 M0 12h880 M0 67h880 M0 122h880"/>${marks}</svg>
            <div>${esc(d.filters.start)}<span>${esc(d.filters.end)}</span></div></div>`+
            table([d.filters.grain==="week"?"周一所在日（仅计筛选期）":"期间","收入总额",label,income?"退款":"收支差额","净到账"],
                timeline.map(r=>[esc(r.period),cash(r.income),cash(r[other]),cash(income?r.refund:r.balance),cash(r.net)]));
    }
    function listTools(d,tab){
        const q=d.filters;
        return `<div class="rp-filters">
            <input aria-label="搜索单据" type="search" name="search" value="${esc(q.search)}" placeholder="查找单号、食堂、成本中心或收款方式">
            ${sel("category","收入分类",q.category,[["","全部分类"],...d.categories.map(c=>c.title)])}
            ${sel("exception","核对状态",q.exception,[...(tab===0?[["","全部状态"]]:[]),"全部异常",...d.flags])}
            ${btn("apply","筛选")}${btn("clear","清除","","link")}
            <small>可查 ${d.detailed} / ${d.by_school.length} 所明细 · 筛选仅影响列表和明细导出</small></div>`;
    }
    function records(d){
        if(!d.detailed)return empty("仅有汇总权限","请在「学校维护授权」中逐校开通收入明细权限。");
        if(!d.records.length){
            const missing=d.by_school.every(s=>!s.reported)&&d.by_school.some(s=>s.issues_text.some(t=>t.includes("成本中心")||t.includes("财务政策")));
            return missing?empty("暂缺可核算的食堂成本中心",blankHint):empty("未找到匹配的收入记录","请核对日期、筛选条件或数据覆盖情况。");
        }
        return table(["记账日 / 学校","单据 / 食堂","分类 / 收款方式","会计收入","实际到账","退款","当前待收","核对结果"],
            d.records.map(r=>[esc(r.date)+small(schoolTitle(d,r.company)),btn("detail",r.number,r.key,"link")+small(r.document+" · "+r.canteen),
                esc(r.category)+small(r.mode||"—"),cash(r.income),cash(r.received),cash(r.refund),cash(r.open),flags(r)]));
    }
    function footer(d){
        return `<div class="rp-foot"><span>共 ${d.total} 条</span>${sel("size","每页条数",String(d.size),[20,50,100].map(i=>[String(i),`每页 ${i} 条`]))}
            ${btn("page","上一页",d.page-1,"",d.page<=1)}<b>${d.page} / ${Math.max(1,Math.ceil(d.total/d.size))}</b>${btn("page","下一页",d.page+1,"",d.page*d.size>=d.total)}</div>`;
    }
    function detail(d,r){
        const fields=[["学校",schoolTitle(d,r.company)],["食堂",r.canteen],["成本中心",r.center],["记账日",r.date],["收入分类",r.category],
            ["收款方式",r.mode],["应收",money(r.billed)],["当前待收",money(r.open)],["到期日",r.due],["会计收入",money(r.income)],
            ["实际到账",money(r.received)],["退款",money(r.refund)],["银行勾兑日",r.cleared]];
        return `<h3>${esc(r.number)}</h3><div class="rp-row">${tag(r.document,"blue")}${flags(r)}</div>
            <div class="rp-fields">${fields.map(([key,value])=>`<div>${small(key)}<b>${esc(value||"—")}</b></div>`).join("")}</div>
            <h4>关联收费、收款与退款</h4>${r.links.length?r.links.map(i=>`<div class="rp-row">${tag(i.type)} ${esc(i.number)} ${small(i.date||"")}</div>`).join(""):small("未见可关联的单据")}
            <h4>凭证分录 <span>仅列可归属部分 · ${esc(d.filters.currency)}</span></h4>
            ${r.gl.length?`<div class="rp-box">${table(["科目","类别","借方","贷方"],r.gl.map(l=>[esc(l.account),esc(({Income:"收入",Expense:"费用",Asset:"资产",Liability:"负债",Equity:"权益"})[l.kind]||"其他"),cash(l.debit),cash(l.credit)]))}</div>`:small("未见可核对的分录")}
            <h4>操作记录</h4>${r.events.length?r.events.slice().sort((a,b)=>b.at.localeCompare(a.at)).map(e=>`<div class="rf-event">${esc(e.label)} ${small(e.at.slice(0,19))}</div>`).join(""):small("记账日期 "+r.date)}
            <div class="rp-note">关联信息限可核实的本校单据。未提供付款人身份、银行账号、备注或凭证原件。</div>`;
    }
    function explain(d){
        return `<h4>会计收支</h4><p>收入取收入科目的贷方减借方，费用取费用科目的借方减贷方。只统计有效食堂成本中心在政策期间的未撤销分录，按学校本位币分别汇总。</p>
        <h4>应收与待收</h4><p>应收取本期已提交收费单、销售发票的票面金额。当前待收取这些单据当前尚未收到的余额，不能还原往日余额。退回单单独核对。</p>
        <h4>到账与退款</h4><p>按可归属的现金和银行分录统计，未勾兑的银行收款仍计入账面到账。退款须有付款分录，销售退回不会直接当作退款。跨成本中心且无法明确归属的收付不计入。</p>
        <h4>分类与异常</h4><p>按收费类别和科目名称识别，无法识别或混合收费单独列出。相同学校、收款账户、流水号及金额的多笔收款列为疑似重复，保留账面金额。</p>
        <h4>数据范围</h4><p>“—”表示没有可核实的数据或不适用，0 表示有记录且合计为零。环比比较 ${esc(d.comparison_dates[0].join(" 至 "))}，同比比较 ${esc(d.comparison_dates[1].join(" 至 "))}。学校数据不完整或比较基数非正时不显示增幅。</p>`;
    }
    function saveCsv(content,name){
        const url=URL.createObjectURL(new Blob(["\ufeff",content],{type:"text/csv;charset=utf-8"}));
        const a=document.createElement("a");
        a.href=url;a.download=name+".csv";a.click();
        setTimeout(()=>URL.revokeObjectURL(url),30000);
    }
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"资金监管",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-rp tjy-funds";
        page.main.empty().append(root);
        let income,tab=0,preset="month",d,serial=0;
        const invoke=async(method,args)=> (await frappe.call({method:api+method,type:method==="download"?"POST":"GET",args})).message;
        const isList=()=>income&&(tab===0||tab===4);
        const isTrend=()=>tab===(income?3:1);
        const read=name=>root.querySelector(`[name="${name}"]`)?.value;
        function draw(){
            const t=income?tabs:overview,list=isList();
            const content=income?[records,d=>schoolsTable(d,true),categories,trends,records]:[d=>schoolsTable(d,false),trends,d=>coverage(d)];
            const title=income?"资金收入监管":"资金收支总览";
            const canExport=d.can_export&&(list?d.total>0:true);
            root.innerHTML=`<div class="rp-header"><div><h3>${title} ${tag(d.filters.currency||"本位币","green")}</h3></div>
                ${btn("help","统计口径","","link")}
                ${btn("view",income?"收支总览":"收入监管 →","","primary")}
                ${d.can_export?btn("export",list?"导出明细":"导出学校汇总","","",!canExport):tag("当前范围未获导出权限")}</div>
                ${filters(d,preset)}${kpis(d,income)}
                <section class="rp-panel"><div class="rp-tabs">${t.map((label,i)=>income&&!d.detailed&&(i===0||i===4)?"":btn("tab",label,i,i===tab?"active":"")).join("")}${income&&!d.detailed?tag("仅可查汇总"):""}</div>
                ${list&&d.detailed?listTools(d,tab):""}
                ${isTrend()?`<div class="rp-filters">${sel("grain","统计粒度",d.filters.grain,[["day","按日"],["week","按周"],["month","按月"]])}${small("按记账日期统计，金额空缺不补零")}</div>`:""}
                <div class="rp-scroll">${content[tab](d,income)}</div>
                ${list&&d.detailed?footer(d):""}</section>`;
        }
        function drawer(title,body){
            const dialog=document.createElement("dialog");
            dialog.setAttribute("aria-label",title);
            dialog.innerHTML=`<div class="rp-header"><h3>${esc(title)}</h3>${btn("close","关闭")}</div><div class="rp-body">${body}</div>`;
            root.append(dialog);
            dialog.onclose=()=>dialog.remove();
            dialog.showModal();
        }
        async function refresh(changes={},pageNo=1,size=d?.size||20,reset=false){
            const revision=++serial;
            const filters=reset?{}:{...d?.filters,...changes};
            if(!isList()){filters.category="";filters.exception="";filters.search="";}
            if(income&&tab===4&&!filters.exception)filters.exception="全部异常";
            root.setAttribute("aria-busy","true");
            try{
                const data=await invoke("dashboard",{filters:JSON.stringify(filters),page:pageNo,size});
                if(revision!==serial)return;
                d=data;
                if(income&&!d.detailed&&isList())tab=1;
                if(preset.startsWith("term-")){
                    const idx=d.terms.findIndex(t=>t.start===d.filters.start&&t.end===d.filters.end);
                    preset=idx<0?"custom":"term-"+idx;
                }
                draw();
            }catch(error){
                if(revision===serial)root.innerHTML=empty("未能读取资金数据","请核对查询条件和资金授权后重试。")+btn("reset","重新加载");
                console.error(error);
            }finally{
                if(revision===serial)root.removeAttribute("aria-busy");
            }
        }
        function apply(){
            const start=read("start"),end=read("end");
            if(!start||!end||start>end||Date.parse(end)-Date.parse(start)>=366*86400000){
                frappe.show_alert({message:"请选择不超过 366 天的有效日期范围",indicator:"orange"});
                return;
            }
            refresh({start,end,search:read("search")||"",category:read("category")||"",exception:read("exception")||""});
        }
        root.onchange=e=>{
            const {name,value}=e.target;
            if(name==="period"){
                preset=value;
                if(value!=="custom")refresh(period(d.today,value,d.terms));
            }else if(name==="start"||name==="end"){
                preset="custom";root.querySelector('[name="period"]').value=preset;
            }else if(name==="area")refresh({area:value,company:"",currency:""});
            else if(name==="company")refresh({company:value,currency:""});
            else if(name==="size")refresh({},1,Number(value));
            else if(name==="category"||name==="exception")apply();
            else if(name==="currency"||name==="grain")refresh({[name]:value});
        };
        root.onkeydown=e=>{if(e.key==="Enter"&&e.target.matches("input")){e.preventDefault();apply();}};
        root.onclick=async e=>{
            const b=e.target.closest("[data-action]");
            if(!b||b.disabled)return;
            const {action,value}=b.dataset;
            if(action==="close")return b.closest("dialog").close();
            if(action==="view")return income?frappe.set_route(route):frappe.set_route(route,"income");
            if(action==="reset"){preset="month";return refresh({},1,20,true);}
            if(action==="apply")return apply();
            if(action==="tab"){
                tab=Number(value);
                return refresh({category:"",search:"",exception:""});
            }
            if(action==="school"){
                if(income&&d.schools.find(s=>s.id===value)?.detail)tab=0;
                return refresh({company:value});
            }
            if(action==="category"){tab=0;return refresh({category:value});}
            if(action==="page")return refresh({},Number(value));
            if(action==="clear")return refresh({category:"",search:"",exception:""});
            if(action==="coverage")return drawer("数据核对",coverage(d,value));
            if(action==="help")return drawer("统计口径",explain(d));
            const revision=serial,filters=JSON.stringify(d.filters);
            b.disabled=true;
            try{
                if(action==="export"){
                    const data=await invoke("download",{filters,kind:isList()?"records":"summary"});
                    if(revision===serial)saveCsv(data,(isList()?"收入明细":"学校收支")+"-"+d.filters.start+"-"+d.filters.end);
                }else if(action==="detail"){
                    const row=d.records.find(r=>r.key===value);
                    const data=await invoke("detail",{filters,key:row.key,company:row.company});
                    if(revision===serial)drawer("收入核对详情",detail(d,data));
                }
            }finally{b.disabled=false;}
        };
        wrapper.loadFunds=()=>{
            const next=frappe.get_route()[1]==="income";
            if(next!==income){income=next;tab=0;}
            page.set_title?.(income?"资金收入监管":"资金收支总览");
            root.innerHTML=empty("正在核对资金数据…","按学校及食堂成本中心汇总");
            return refresh();
        };
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.loadFunds();
})();
