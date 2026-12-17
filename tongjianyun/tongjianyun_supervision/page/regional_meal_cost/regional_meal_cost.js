(()=>{
    "use strict";
    const route="regional-meal-cost";
    const tabs={menus:"学校食谱监管","":"食谱成本分析",nutrition:"营养分析",prices:"价格指导管理"};
    const keys={energy:"能量 kcal",protein:"蛋白质 g",fat:"脂肪 g",carbohydrate:"碳水 g",
        calcium:"钙 mg",iron:"铁 mg",zinc:"锌 mg",sodium:"钠 mg"};
    const iso=d=>d.toISOString().slice(0,10);
    function range(date,mode,step=0){
        const d=new Date(date+"T00:00:00Z");
        if(mode==="month"){
            d.setUTCDate(1);d.setUTCMonth(d.getUTCMonth()+step);
            const start=iso(d);
            d.setUTCMonth(d.getUTCMonth()+1,0);
            return [start,iso(d)];
        }
        d.setUTCDate(d.getUTCDate()+(mode==="week"?step*7-(d.getUTCDay()+6)%7:step));
        const start=iso(d);
        if(mode==="week")d.setUTCDate(d.getUTCDate()+6);
        return [start,iso(d)];
    }
    const sum=(rows,key)=>rows.reduce((n,r)=>n+Number(r[key]??0),0);
    const total=(rows,key)=>rows.length&&rows.every(r=>r[key]!=null)?sum(rows,key):null;
    const avg=(n,d)=>n==null||!d?null:n/d;
    const delta=(base,current)=>base>0&&current!=null?100*(current-base)/base:null;
    function group(rows,key){
        const map=new Map();
        for(const r of rows){
            const id=key(r);
            if(!map.has(id))map.set(id,[]);
            map.get(id).push(r);
        }
        return [...map.values()];
    }
    function stats(rows){
        const planned=total(rows,"planned"),used=total(rows,"used"),people=sum(rows,"people"),actual=total(rows,"actual");
        const covered=rows.filter(r=>r.used!=null).length;
        const purchases=rows.filter(r=>r.orders);
        return {planned,used,people,actual,covered,purchased:rows.some(r=>r.unlinked)?null:total(purchases,"purchased"),
            forecast:avg(planned,people),average:avg(used,actual),delta:delta(planned,used),
            missing:sum(rows,"missing"),invalid:rows.filter(r=>r.invalid).length};
    }
    function rollup(rows,mode){
        return group(rows,r=>JSON.stringify([r.company,r.site,range(r.day,mode)[0],r.currency])).map(days=>{
            const [first,last]=range(days[0].day,mode);
            return {first,last,days,...stats(days),company:days[0].company,site:days[0].site,currency:days[0].currency};
        }).sort((a,b)=>b.first.localeCompare(a.first)||a.company.localeCompare(b.company,"zh-CN"));
    }
    const anomaly=(row,limit)=>row.delta!=null&&Math.abs(row.delta)+1e-8>=limit;
    function csvCell(v){
        let text=String(v??"");
        if(typeof v==="string"&&/^[\s\uFEFF]*[=+\-@]/.test(text))text="'"+text;
        return '"'+text.replaceAll('"','""')+'"';
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={range,stats,rollup,anomaly,csvCell};
    if(typeof frappe==="undefined")return;
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"营养膳食监管",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-mc";page.main.empty().append(root);
        const $=q=>root.querySelector(q);
        const esc=v=>frappe.utils.escape_html(String(v??"—"));
        const fmt=(v,d=2)=>v==null?"—":Number(v).toLocaleString("zh-CN",{maximumFractionDigits:d});
        const cost=(v,d=2)=>v==null?"—":v>0&&v<10**(-d)?("&lt;"+(10**(-d)).toFixed(d)):Number(v).toLocaleString("zh-CN",{minimumFractionDigits:d,maximumFractionDigits:d});
        const pill=(s,t="")=>`<span class="mc-tag ${t}">${esc(s)}</span>`;
        const btn=(a,label,id="",cls="")=>`<button type="button" class="${cls}" data-do="${a}" data-id="${esc(id)}">${esc(label)}</button>`;
        const select=(name,title,pairs,v,required=false)=>`<select aria-label="${title}" name="${name}">${required?"":`<option value="">${title}</option>`}
            ${pairs.map(([id,label])=>`<option value="${esc(id)}" ${id===v?"selected":""}>${esc(label)}</option>`).join("")}</select>`;
        const table=(head,rows,click=false)=>`<table><thead><tr>${head.map(t=>`<th>${esc(t)}</th>`).join("")}</tr></thead><tbody>
            ${rows.map((cells,i)=>`<tr ${click?`data-row="${i}"`:""}>${cells.map(c=>`<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
        const empty=s=>`<div class="mc-empty">${esc(s)}</div>`;
        const rpc=async(method,args,type="GET")=>{
            const response=await frappe.call({method:"tongjianyun.tongjianyun_supervision.meal_cost."+method,args,type});
            if(response.exc||response.message==null)throw response;
            return response.message;
        };
        let data,guides,schools,sites,tab,rows=[],visible=[],bySchool=[],seq=0,detailSeq=0,chosen,busy=false;
        const state={mode:"week",stage:"approved",date:"",company:"",site:"",currency:"",limit:10,status:""};
        const school=co=>schools.get(co)?.title||co;
        const site=id=>sites.get(id)?.title||id;
        const title=r=>`<strong>${esc(school(r.company))}</strong><small>${esc(site(r.site))}</small>`;
        const basis=days=>[...new Set(days.flatMap(d=>d.meals.map(m=>m.basis)))].join(" / ")||"无有效配方";
            const issue=r=>r.invalid?"配方待核对":r.missing?"缺价 "+r.missing+" 行":anomaly(r,state.limit)?"偏差预警":
            r.days.some(d=>d.unlinked)?"采购待核对":r.used==null?(state.stage==="draft"?"草稿预估":"待核实日结"):"已核算";
        function close(){
            detailSeq++;chosen=null;
            const dialog=$("dialog");if(dialog){dialog.close();dialog.replaceChildren();}
        }
        function clear(){
            seq++;close();data=guides=schools=sites=null;rows=visible=bySchool=[];root.replaceChildren();
        }
        function render(){
            const options=data.schools.filter(s=>!state.company||s.id===state.company);
            const currencies=[...new Set(options.map(s=>s.currency))];
            if(!currencies.includes(state.currency))state.currency=currencies[0]||"";
            const places=data.sites.filter(r=>!state.company||r.company===state.company);
            if(!places.some(r=>r.id===state.site))state.site="";
            const modes={day:"日",week:"周",month:"月"};
            const guide=tab==="prices";
            root.innerHTML=`<header><nav>${Object.entries(tabs).map(([k,v])=>btn("tab",v,k,k===tab?"on":"")).join("")}</nav>
                <div>${btn("help","统计口径")}${btn("reload","刷新")}
                ${!tab?btn("export","导出成本表","","primary"):guide&&data.admin?btn("new","＋ 发布指导价","","primary"):""}</div></header>
                <section class="mc-tools">
                <div>${Object.entries(modes).map(([k,v])=>btn("mode",v,k,state.mode===k?"on":"")).join("")}</div>
                <div>${btn("step","‹",-1)}<input type="date" name="date" value="${esc(state.date)}" aria-label="查询日期">
                ${btn("step","›",1)}${btn("today","今天")}</div>
                ${select("company","全部授权学校",data.schools.map(s=>[s.id,s.title]),state.company)}
                ${guide?"":select("site","全部校内食堂",places.map(r=>[r.id,r.title]),state.site)}
                ${currencies.length>1?select("currency","币种",currencies.map(c=>[c,c]),state.currency,true):""}
                ${guide?"":select("stage","食谱状态",[["approved","已审核食谱"],["draft","草稿试算"]],state.stage,true)}
                ${!tab?select("status","全部状态",[["warning","偏差预警"],["missing","缺价或配方待核对"],["open","待核实日结"]],state.status)+
                    `<label>偏差提醒 ≥ <input type="number" name="limit" min="1" max="999" value="${state.limit}">%</label>`:""}
                ${btn("reset","重置","","link")}</section>
                <div class="mc-period"></div><div class="mc-results"></div><dialog aria-label="查看明细"></dialog>`;
            list();
        }
        function list(){
            const keep=r=>(!state.company||r.company===state.company)&&(!state.site||state.site===r.site)&&r.currency===state.currency;
            const filtered=data.rows.filter(keep).sort((a,b)=>a.day.localeCompare(b.day));
            const notes=data.notes.filter(n=>(!state.company||n.company===state.company)&&schools.get(n.company)?.currency===state.currency);
            const dates=data.start===data.end?data.start:data.start+" 至 "+data.end;
            $(".mc-period").innerHTML=`<strong>${esc(dates)}</strong> · ${esc(state.currency||"—")} ·
                ${tab==="prices"?"按学校与食材库存单位管理。":state.stage==="draft"?"草稿仅试算，未计入审核数据。":"仅统计校内食谱。历史回算采用查询时可追溯的价格。"}
                ${notes.length?pill(notes.length+" 份食谱依据不全，已排除，汇总暂停","warn"):""}`;
            if(!tab){
                rows=rollup(filtered,state.mode).filter(r=>!state.status||(state.status==="warning"?anomaly(r,state.limit):
                    state.status==="missing"?r.invalid||r.missing:state.stage==="approved"&&r.used==null));
                visible=rows;
                costBoard(notes);
            }else if(tab==="prices"){
                visible=guides.rows.filter(r=>r.currency===state.currency&&(!state.company||r.company===state.company));
                priceTable();
            }else{
                visible=filtered.flatMap(r=>r.meals.map(m=>({...r,entry:m})));
                mealTable();
            }
        }
        const metric=(label,value,hint)=>`<article><small>${esc(label)}</small><b>${value}</b><small>${esc(hint)}</small></article>`;
        const pct=v=>v==null?"—":(v>0?"+":"")+fmt(v,1)+"%";
        function costBoard(notes){
            const days=rows.flatMap(r=>r.days);
            const s=stats(days);
            const warn=rows.filter(r=>anomaly(r,state.limit));
            const ok=!notes.length;
            const report=v=>ok?cost(v):"—";
            const per=v=>ok?cost(v,3):"—";
            const dayGroups=group(days,d=>d.day).map(items=>({day:items[0].day,...stats(items)})).sort((a,b)=>a.day.localeCompare(b.day));
            bySchool=group(days,d=>d.company).map(days=>({company:days[0].company,...stats(days)}))
                .filter(r=>r.forecast!=null&&!notes.some(n=>n.company===r.company)).sort((a,b)=>b.forecast-a.forecast);
            const max=Math.max(0,...dayGroups.flatMap(d=>[d.planned,d.used]));
            const bar=(value,type)=>value==null?"":`<i class="${type}" style="height:${max?Math.max(1,100*value/max):1}%"></i>`;
            const content=`<div class="mc-kpis">
              ${metric("计划食材成本",report(s.planned),s.missing||s.invalid?`缺价 ${s.missing} 行 · 异常 ${s.invalid} 条`:`计划 ${fmt(s.people,0)} 人次`)}
              ${metric("采购订单金额",report(s.purchased),"按原餐次归属 · 未税")}
              ${metric("实际耗用成本",report(s.used),`日结覆盖 ${s.covered} / ${days.length} 条`)}
              ${metric("每人每餐 · 计划 / 实际",per(s.forecast)+" / "+per(s.average),"按总人次加权")}
              ${metric("实际较计划偏差",ok?pct(s.delta):"—",`${warn.length} 条达到提醒阈值`)}
              </div>
              <div class="mc-charts">
                <article><h4>每日食材成本 <small><i></i> 计划　<i class="actual"></i> 实际</small></h4>
                ${ok&&dayGroups.length?`<div class="mc-bars">${dayGroups.map(d=>`<button data-do="day" data-id="${d.day}"
                    title="${d.day} · 计划 ${cost(d.planned)} / 实际 ${cost(d.used)}">
                    <small>${dayGroups.length<=10?cost(d.planned):""}</small>
                    <div>${bar(d.planned,"")}${bar(d.used,"actual")}</div>${d.day.slice(-2)}</button>`).join("")}</div>`:
                    empty("暂无完整的成本趋势")}</article>
                <article><h4>学校成本排行 <small>每人每餐计划成本 · 从高到低</small></h4>
                    <div class="mc-rank">${bySchool.map((r,i)=>`<button data-do="school" data-id="${i}"><span>${i+1}</span>
                        ${esc(school(r.company))}<b>${cost(r.forecast,3)}</b> <small>实际 ${cost(r.average,3)}</small></button>`).join("")||empty("暂无可比学校")}</div></article>
              </div>`;
            $(".mc-results").innerHTML=content+`<section class="mc-list"><h4>食谱成本明细 <small>${rows.length} 条 · 空值不按零元计</small></h4><div class="mc-table">${rows.length?
                table(["学校 / 食堂","计划人次","计划成本","采购金额","实际耗用","计划 / 实际每人每餐","偏差率","核对状态","操作"],rows.map(r=>[
                    title(r)+`<small>${esc(basis(r.days))}</small>`,fmt(r.people),cost(r.planned),cost(r.purchased),cost(r.used),
                    cost(r.forecast,3)+" / "+cost(r.average,3),pct(r.delta),pill(issue(r),r.invalid||r.missing||anomaly(r,state.limit)?"warn":""),
                    btn("detail","查看明细","","link")]),true):empty("当前范围没有匹配的食谱记录")}</div></section>`;
        }
        function mealTable(){
            const nutrition=tab==="nutrition";
            const cols=nutrition?Object.values(keys):["菜品","计划人数","计划成本","价格依据"];
            $(".mc-results").innerHTML=`<section class="mc-list"><h4>${nutrition?"每人每餐计划营养":"按餐次查看食谱"}
                <small>${visible.length} 餐次 · ${nutrition?"* 含估算值，缺项不合计":"可查看菜品、配方用量和计价依据"}</small></h4>
                <div class="mc-table">${visible.length?table(["学校 / 食堂","日期 / 餐次",...cols,"操作"],visible.map(r=>{
                    const m=r.entry;
                    return [title(r),esc(r.day)+`<small>${esc(m.slot)}${m.adjusted?" · 已调整":""}</small>`,
                        ...(nutrition?Object.keys(keys).map(k=>fmt(m.metrics[k]?.value)+(m.metrics[k]?.estimated?" *":"")):
                        [esc(m.dishes.join("、")||"配方待核对"),fmt(m.people),cost(m.amount),pill(m.basis)]),btn("detail","详情","","link")];
                }),true):empty("当前范围没有排餐记录")}</div></section>`;
        }
        function priceTable(){
            $(".mc-results").innerHTML=`<section class="mc-list"><h4>有效期内的指导价 <small>${data.admin?"撤销后不影响已审核的价格快照":"只读"} · 共 ${visible.length} 条</small></h4>
              <div class="mc-table">${visible.length?table(["学校","食材","库存单位","指导单价","有效期","发布单位及依据","操作"],
                visible.map((r,i)=>[esc(school(r.company)),esc(r.title||r.item_code)+`<small>${esc(r.item_code)}</small>`,
                esc(r.stock_uom),fmt(r.unit_rate,6),esc(r.valid_from)+" 至 "+esc(r.valid_to),esc(r.authority),
                data.admin?btn("withdraw","撤销",i,"link"):"只读"])):empty("所选期间没有生效的指导价")}</div></section>`;
        }
        function dialog(title,html){
            const d=$("dialog");
            d.innerHTML=`<header><strong>${esc(title)}</strong>${btn("close","关闭")}</header><section class="mc-content">${html}</section>`;
            if(!d.open)d.showModal();
        }
        function details(r){
            chosen=tab?{...r,days:[r]}:r;
            dialog("食谱成本详情",`<h3>${esc(school(r.company))} · ${esc(site(r.site))}</h3><small>${esc(r.currency)} · 按原排餐日期归集</small>
                <div class="mc-dates">${chosen.days.map((d,i)=>btn("pick",d.day.slice(5)+(d.draft?" 草稿":""),i)).join("")}</div>
                <div class="mc-facts" aria-live="polite"></div>`);
            pick(0,r.entry?.slot);
        }
        async function pick(index,slot){
            const d=chosen.days[index],id=++detailSeq;
            root.querySelectorAll("[data-do=pick]").forEach((b,i)=>b.classList.toggle("on",i===index));
            $(".mc-facts").textContent="正在核对价格和食材…";
            try{
                const r=await rpc("detail",{company:d.company,site:d.site,day:d.day,week:d.week,stage:state.stage});
                if(id!==detailSeq)return;
                const purchases=r.purchases.map(p=>[esc(p.order),esc(p.meal),esc(p.code),fmt(p.qty,6)+" "+esc(p.unit),cost(p.amount)]);
                $(".mc-facts").innerHTML=`<h4>${esc(r.day)} · ${esc(r.week)}</h4>
                    <div class="mc-kpis">${metric("计划成本",cost(r.planned),r.people+" 计划人次")}
                    ${metric("订单金额",cost(r.purchased),r.unlinked?"存在未归属采购行":r.orders+" 行")}
                    ${metric("实际耗用",cost(r.used),r.voucher||"暂无有效日结")}</div>
                    <p>${esc(basis([r]))} · 每餐人数按餐次统计，实际耗用以日结为准。</p>
                    ${r.meals.map(m=>`<details ${slot===m.slot||(!slot&&r.meals[0]===m)?"open":""}>
                        <summary>${esc(m.slot)}　${fmt(m.people)} 人 · ${cost(m.amount)}　${m.missing?pill("缺价 "+m.missing+" 行","warn"):""}</summary>
                        <small>${esc(m.plan)} · ${esc(m.basis)} · 计价日 ${esc(m.priced_on)}</small>
                        ${group(m.lines,r=>r.bom).map(lines=>`<h4>${esc(lines[0].dish)} <small>${cost(total(lines,"amount"),4)}</small></h4>
                            ${table(["食材","总毛料量","库存单价","金额","计价依据"],lines.map(i=>[
                                esc(i.title)+`<small>${esc(i.code)}</small>`,fmt(i.qty,6)+" "+esc(i.unit),fmt(i.rate,6),cost(i.amount,5),
                                pill(i.kind,i.rate==null?"warn":"")+`<small>${esc(i.source)}</small>`]))}`).join("")||empty("缺少有效配方依据")}</details>`).join("")}
                    <details><summary>采购明细 · ${purchases.length} 行</summary>
                        ${purchases.length?table(["订单","餐次","食材编码","采购量","未税金额"],purchases):"暂无已提交采购单"}</details>`;
            }catch{if(id===detailSeq)$(".mc-facts").textContent="无法核对所属学校、食谱或原始依据，请刷新。";}
        }
        function priceForm(){
            dialog("发布食材指导价",`<form>
              <label>适用学校${select("scope","请选择学校",data.schools.map(s=>[s.id,s.title+" · "+s.currency]),state.company)}</label>
              <label>食材名称或编码<input type="search" name="item" list="mc-items" required placeholder="输入名称，选择标准食材"></label>
              <datalist id="mc-items">${guides.items.map(i=>`<option value="${esc(i.code)}">${esc(i.title)} · ${esc(i.unit)}</option>`).join("")}</datalist>
              <small class="mc-unit">按所选学校本位币及食材库存单位填写未税价格。</small>
              <label>指导单价<input name="rate" type="number" min="0.000001" max="1000000" step="0.000001" required></label>
              <label>生效日<input name="first" type="date" required value="${data.start}"></label>
              <label>截止日<input name="last" type="date" required value="${data.end}"></label>
              <label>发布单位及文件依据<input name="source" required maxlength="180" placeholder="填写教育局名称、文件名及文号"></label>
              <button class="primary" type="submit">确认发布</button></form>`);
            const form=$("form");
            form.oninput=()=>{
                const i=guides.items.find(r=>r.code===form.elements.item.value);
                $(".mc-unit").textContent=i?i.title+" · "+i.unit+" · "+(schools.get(form.elements.scope.value)?.currency||"请选择学校"):"请从列表选择食材";
            };
            form.onsubmit=e=>{
                e.preventDefault();
                const f=Object.fromEntries(new FormData(form));
                if(!f.scope||!guides.items.some(r=>r.code===f.item))return frappe.msgprint("请选择学校及有效的标准食材。");
                return save("publish_guide",{company:f.scope,code:f.item,rate:f.rate,first:f.first,last:f.last,source:f.source});
            };
        }
        async function save(method,args){
            if(busy)return;
            const id=seq;
            busy=true;
            try{
                await rpc(method,args,"POST");
                if(id===seq){close();await load();}
            }catch{if(id===seq)frappe.show_alert({message:"未能保存，请核对权限、单价及有效期。",indicator:"orange"});}
            finally{busy=false;}
        }
        function download(){
            const records=[["学校","食堂","起始日","结束日","币种","计划人次","计划成本","采购未税金额","实供人次","实际耗用","计划每人每餐","实际每人每餐","偏差率(%)","状态","价格依据","预警阈值(%)"],
                ...rows.map(r=>[school(r.company),site(r.site),r.first,r.last,r.currency,r.people,r.planned,r.purchased,r.actual,r.used,
                    r.forecast,r.average,r.delta,issue(r),basis(r.days),state.limit])];
            const csv=records.map(row=>row.map(v=>csvCell(typeof v==="number"?Number(v.toFixed(6)):v)).join(",")).join("\r\n");
            const a=document.createElement("a");a.href=URL.createObjectURL(new Blob(["\uFEFF",csv],{type:"text/csv;charset=utf-8"}));
            a.download="食谱成本-"+data.start+"-"+data.end+".csv";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
        }
        async function load(){
            clear();const id=seq;
            root.innerHTML=empty("正在核对食谱与计价依据…");
            try{
                const args=state.date?{start:range(state.date,state.mode)[0],end:range(state.date,state.mode)[1]}:{};
                const guide=tab==="prices";
                const response=await (guide?rpc("guide_list",args):rpc("overview",{...args,stage:state.stage}));
                if(id!==seq)return;
                if(guide)guides=response;
                data=guide?{...response,notes:[],sites:[],rows:[]}:response;
                state.date=state.date||data.today;
                schools=new Map(data.schools.map(s=>[s.id,s]));sites=new Map(data.sites.map(s=>[s.id,s]));
                if(!schools.has(state.company))state.company="";
                render();
            }catch{
                if(id===seq)root.innerHTML=empty("未能读取食谱成本，请核对授权范围及日期。")+btn("reset","返回本周重试");
            }
        }
        root.addEventListener("change",e=>{
            const t=e.target;
            if(!t.closest(".mc-tools"))return;
            if(t.name==="limit"){
                state.limit=Math.min(999,Math.max(1,Number(t.value)||10));t.value=state.limit;
                return list();
            }
            if(t.name==="date"&&!t.value){t.value=state.date;return;}
            state[t.name]=t.value;
            if(t.name==="date"||t.name==="stage"){state.status="";return load();}
            if(t.name==="company")state.site="";
            if(t.name==="site"&&t.value)state.company=sites.get(t.value).company;
            render();
        });
        root.addEventListener("click",e=>{
            const b=e.target.closest("button"),r=e.target.closest("[data-row]");
            const act=b?.dataset.do,id=b?.dataset.id;
            if(act==="close")return close();
            if(act==="reset"){
                Object.assign(state,{company:"",site:"",date:"",mode:"week",limit:10,status:"",stage:"approved",currency:""});
                return load();
            }
            if(act==="reload")return load();
            if(act==="tab")return frappe.set_route(route,...(id?[id]:[]));
            if(act==="today"){state.date=data.today;state.mode="day";return load();}
            if(act==="mode"){state.mode=id;return load();}
            if(act==="step"){state.date=range(state.date,state.mode,Number(id))[0];return load();}
            if(act==="day"){state.mode="day";state.date=id;state.status="";return load();}
            if(act==="school"){state.company=bySchool[Number(id)].company;return render();}
            if(act==="pick")return pick(Number(id));
            if(act==="new"&&data.admin)return priceForm();
            if(act==="export"&&data.notes.some(n=>(!state.company||n.company===state.company)&&schools.get(n.company)?.currency===state.currency))return frappe.msgprint("存在无法核对的食谱，请核对或缩小范围后再导出。");
            if(act==="export")return rows.length?download():frappe.msgprint("当前没有可导出的记录。");
            if(act==="withdraw"){
                const row=visible[Number(id)];
                if(window.confirm("撤销该指导价？已审核的价格快照会保留。"))return save("withdraw_guide",{company:row.company,name:row.name});
            }
            if(act==="help")return dialog("统计口径",`<h4>计划食材成本</h4>
               <p>按每份配方毛料量、计划人数及对应库存单位单价计算。依次采用本餐或本周已提交订单、有效协议、指导价、近 90 天本校膳食采购加权均价。缺价和冲突不按零计。</p>
               <p>新审核的食谱及变更餐次保留审核日价格快照。历史回算与草稿预估随计价依据变化。按学校本位币分开汇总。</p>
               <h4>采购与实际耗用</h4><p>采购金额按未税订单行金额和原计划供餐日归集，未扣采购退货。日结食材耗用取核验后的库存账。任一供餐日缺少依据时该项不合计。</p>
               <h4>偏差与排名</h4><p>偏差率为实际耗用减计划成本后除以计划成本。绝对偏差率达到当前阈值时提醒，仅用于核对。每人每餐成本按总金额除以总人次计算。</p>
               <h4>营养数据</h4><p>营养按餐次所有菜品的每份含量合计，已审核食谱使用营养快照，含估算项以 * 提示。</p>`);
            if(r)return details(visible[Number(r.dataset.row)]);
        });
        root.addEventListener("cancel",()=>{detailSeq++;},true);
        frappe.router?.on("change",()=>{if(!frappe.get_route().includes(route))clear();});
        wrapper.refreshCosts=()=>{
            const path=frappe.get_route(),key=path[path.indexOf(route)+1];
            tab=Object.hasOwn(tabs,key)?key:"";
            const jump=frappe.tjySuite?.takeRegional?.(route);
            if(jump)Object.assign(state,{company:jump.school||"",site:"",stage:"approved",date:"",mode:"week"});
            state.status="";
            page.set_title?.(tabs[tab]);return load();
        };
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.refreshCosts();
})();
