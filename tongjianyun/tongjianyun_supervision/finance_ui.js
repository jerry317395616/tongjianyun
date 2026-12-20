// Finance view controls shared by both Desk pages via Frappe render_include.
function tjyFinanceUI(){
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
    function coverage(d,id){
        const rows=d.by_school.filter(s=>!id||s.id===id);
        return `<div class="rf-message">${esc(blankHint)}<br>同一成本中心按有效日期去重。缺少配置或仅覆盖部分日期时，汇总仅包含可核实的记录。</div>`+
            table(["学校","统计情况","数据说明"],rows.map(s=>[esc(s.title),tag(s.reported?"有数据":"无可统计数据",s.reported?"green":"amber"),s.issues_text.map(esc).join("<br>")||"已覆盖查询日期"]));
    }
    function footer(d){
        return `<div class="rp-foot"><span>共 ${d.total} 条</span>${sel("size","每页条数",String(d.size),[20,50,100].map(i=>[String(i),`每页 ${i} 条`]))}
            ${btn("page","上一页",d.page-1,"",d.page<=1)}<b>${d.page} / ${Math.max(1,Math.ceil(d.total/d.size))}</b>${btn("page","下一页",d.page+1,"",d.page*d.size>=d.total)}</div>`;
    }
    function saveCsv(content,name){
        const url=URL.createObjectURL(new Blob(["\ufeff",content],{type:"text/csv;charset=utf-8"}));
        const a=document.createElement("a");
        a.href=url;a.download=name+".csv";a.click();
        setTimeout(()=>URL.revokeObjectURL(url),30000);
    }
    function chart(d,primary,other,title,label){
        const t=d.summary;
        const compare=[["环比",t.previous,t.previous_rate],["同比",t.year_ago,t.year_ago_rate]].map(([kind,base,rate],i)=>
            `<span>${title}${kind} <b>${percent(rate)}</b>${small(d.comparison_dates[i].join(" 至 ")+" · "+money(base))}</span>`).join("");
        const timeline=d.timeline;
        const data=timeline.flatMap(x=>[x[primary],x[other]]).filter(x=>x!=null).map(Number);
        if(!data.length)return empty("所选期间暂无趋势数据","没有符合统计条件的分录，空缺日期不补零。");
        const max=Math.max(0,...data),min=Math.min(0,...data),range=(max-min)||1;
        const step=880/timeline.length,y=v=>12+110*(max-v)/range;
        const marks=timeline.map((row,i)=>[primary,other].map((key,j)=>{
            if(row[key]==null)return "";
            const x=step*(i+0.5)+(j?1:-1)*Math.min(14,step*.21);
            const v=y(Number(row[key]));
            return `<rect x="${x-Math.min(12,step*.17)}" y="${Math.min(y(0),v)}" rx="1.5" width="${Math.min(24,step*.34)}" height="${Math.max(1,Math.abs(y(0)-v))}" fill="${j?"#7399c5":"#15835e"}"><title>${esc(row.period)} ${j?label:title} ${money(row[key])}</title></rect>`;
        }).join("")).join("");
        return `<div class="rf-trend"><div class="rp-row"><b>${title}趋势</b>${tag(title,"green")} ${tag(label,"blue")}${compare}</div>
            <svg role="img" aria-label="${title}与${label}趋势，具体数值见下表" viewBox="0 0 880 137" preserveAspectRatio="none">
            <path stroke="#dfebe6" d="M0 ${y(0)}h880 M0 12h880 M0 67h880 M0 122h880"/>${marks}</svg>
            <div>${esc(d.filters.start)}<span>${esc(d.filters.end)}</span></div></div>`;
    }
    function mount({route,api,tabs,overview,spending=false,records,schoolsTable,categories,trends,listTools,kpis,detail,explain}){
        const label=spending?"支出":"收入";
        frappe.pages[route].on_page_load=wrapper=>{
            const page=frappe.ui.make_app_page({parent:wrapper,title:"资金监管",single_column:true});
            const root=document.createElement("section");
            root.className="tjy-rp tjy-funds";
            page.main.empty().append(root);
            let analysis,tab=0,preset="month",d,serial=0;
            const invoke=async(method,args)=> (await frappe.call({method:api+method,type:method==="download"?"POST":"GET",args})).message;
            const isList=()=>analysis&&(tab===0||tab===4);
            const isTrend=()=>tab===(analysis?3:1);
            const read=name=>root.querySelector(`[name="${name}"]`)?.value;
            function draw(){
                const t=analysis?tabs:overview,list=isList();
                const content=analysis?[records,d=>schoolsTable(d,true),categories,trends,records]:[d=>schoolsTable(d,false),trends,d=>coverage(d)];
                const title=analysis?"资金"+label+"监管":"资金收支总览";
                const canExport=d.can_export&&(list?d.total>0:true);
                root.innerHTML=`<div class="rp-header"><div><h3>${title} ${tag(d.filters.currency||"本位币","green")}</h3></div>
                    ${btn("help","统计口径","","link")}
                    ${spending?btn("coverage","数据核对"):btn("view",analysis?"收支总览":"收入监管 →","","primary")}
                    ${d.can_export?btn("export",list?"导出明细":"导出学校汇总","","",!canExport):tag("当前范围未获导出权限")}</div>
                    ${filters(d,preset)}${kpis(d,analysis)}
                    <section class="rp-panel"><div class="rp-tabs">${t.map((label,i)=>analysis&&!d.detailed&&(i===0||i===4)?"":btn("tab",label,i,i===tab?"active":"")).join("")}${analysis&&!d.detailed?tag("仅可查汇总"):""}</div>
                    ${list&&d.detailed?listTools(d,tab):""}
                    ${isTrend()?`<div class="rp-filters">${sel("grain","统计粒度",d.filters.grain,[["day","按日"],["week","按周"],["month","按月"]])}${small("按记账日期统计，金额空缺不补零")}</div>`:""}
                    <div class="rp-scroll">${content[tab](d,analysis)}</div>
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
                if(analysis&&tab===4&&!filters.exception)filters.exception="全部异常";
                root.setAttribute("aria-busy","true");
                try{
                    const data=await invoke("dashboard",{filters:JSON.stringify(filters),page:pageNo,size});
                    if(revision!==serial)return;
                    d=data;
                    if(analysis&&!d.detailed&&isList())tab=1;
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
                if(action==="view"&&!spending)return analysis?frappe.set_route(route):frappe.set_route(route,"income");
                if(action==="reset"){preset="month";return refresh({},1,20,true);}
                if(action==="apply")return apply();
                if(action==="tab"){
                    tab=Number(value);
                    return refresh({category:"",search:"",exception:""});
                }
                if(action==="school"){
                    if(analysis&&d.schools.find(s=>s.id===value)?.detail)tab=0;
                    return refresh({company:value});
                }
                if(action==="issues"){tab=4;return refresh({category:"",search:"",exception:"全部异常"});}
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
                        if(revision===serial)saveCsv(data,(isList()?label+"明细":"学校"+label)+"-"+d.filters.start+"-"+d.filters.end);
                    }else if(action==="detail"){
                        const row=d.records.find(r=>r.key===value);
                        const data=await invoke("detail",{filters,key:row.key,company:row.company});
                        if(revision===serial)drawer(label+"核对详情",detail(d,data));
                    }
                }finally{b.disabled=false;}
            };
            wrapper.loadFunds=()=>{
                const next=spending||frappe.get_route()[1]==="income";
                if(next!==analysis){analysis=next;tab=0;}
                page.set_title?.(analysis?"资金"+label+"监管":"资金收支总览");
                root.innerHTML=empty("正在核对资金数据…","按学校及食堂成本中心汇总");
                return refresh();
            };
        };
        frappe.pages[route].on_page_show=wrapper=>wrapper.loadFunds();
    }
    return {money,percent,share,period,esc,small,tag,btn,sel,table,empty,cash,schoolTitle,schoolLink,flags,coverageText,blankHint,chart,mount,filters,footer,saveCsv};
}
if(typeof module!=="undefined"&&module.exports)module.exports=tjyFinanceUI;
