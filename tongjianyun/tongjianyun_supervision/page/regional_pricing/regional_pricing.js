(()=>{
    "use strict";
    const route="regional-pricing", tabs=["食材定价台账","批量调价","定价审核","历史价格走势","超价采购监管"];
    const modes=["指导价","最高限价","统一执行价"];
    const shift=(d,n)=>new Date(Date.parse(d)+n*86400000).toISOString().slice(0,10);
    const prices=(doc,school)=>doc.sheets.filter(x=>!school||x.schools.includes(school));
    const expiring=(s,today)=>s.state==="生效中"&&s.end<=shift(today,7);
    const matches=(i,q,cat,id="")=>(!cat||i.category===cat)&&(!q||[i.title,i.code,id].join(" ").toLowerCase().includes(q.trim().toLowerCase()));
    function metrics(data,school){
        const sheets=prices(data,school), live=sheets.filter(r=>r.state==="生效中");
        const covered=new Set(live.flatMap(s=>s.items.map(i=>i.code)));
        const priced=data.catalog.filter(i=>covered.has(i.code)).length;
        const exceptions=data.exceptions.filter(e=>!school||e.school===school);
        const canSee=data.schools.some(s=>(!school||s.id===school)&&s.orders);
        return [priced,data.catalog.length-priced,live.length,live.filter(s=>expiring(s,data.today)).length,
            sheets.filter(s=>s.state==="待审核").length,canSee?new Set(exceptions.map(e=>e.order)).size:"—"];
    }
    function adjust(value,by,delta){
        const p=Number(value),d=Number(delta);
        if(!String(delta).trim()||!Number.isFinite(d)||!p)return null;
        const v=Number((by==="比例"?p*(1+d/100):p+d).toFixed(6));
        return v>0&&v<=1e6?String(v):null;
    }
    function trend(rows,code,school,mode,unit,currency){
        return rows.filter(s=>s.stage==="已发布"&&s.schools.includes(school)&&s.mode===mode&&s.currency===currency&&s.start<=s.end)
            .map(s=>({day:s.start,price:Number(s.items.find(i=>i.code===code&&i.unit===unit)?.rate)}))
            .filter(t=>Number.isFinite(t.price)).sort((a,b)=>a.day.localeCompare(b.day));
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={shift,metrics,adjust,trend,matches};
    if(typeof frappe==="undefined")return;
    const esc=v=>frappe.utils.escape_html(String(v??""));
    const amount=v=>v==null?"—":Number(v).toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:6});
    const btn=(a,label,id="",cls="")=>`<button type="button" data-rp="${a}" data-id="${esc(id)}" class="${cls}">${esc(label)}</button>`;
    const sel=(field,rows,current,title)=>`<select name="${field}" aria-label="${esc(title||field)}">${title?`<option value="">${esc(title)}</option>`:""}${rows.map(o=>{
        const [v,name]=typeof o==="string"?[o,o]:o;
        return `<option value="${esc(v)}" ${current===v?"selected":""}>${esc(name)}</option>`;
    }).join("")}</select>`;
    const tag=s=>`<span class="rp-tag ${["待审核","最高限价","待生效","已审核"].includes(s)?"amber":s==="统一执行价"?"blue":
        ["指导价","生效中","符合"].includes(s)?"green":["已驳回","超最高限价","高于指导价","执行价不符","无法核价"].includes(s)?"red":""}">${esc(s)}</span>`;
    const table=(titles,rows,empty="暂无匹配记录")=>`<table><thead><tr>${titles.map(t=>`<th>${esc(t)}</th>`).join("")}</tr></thead><tbody>${
        rows.length?rows.map(cols=>`<tr>${cols.map(c=>`<td>${c}</td>`).join("")}</tr>`).join(""):`<tr><td class="rp-empty" colspan="${titles.length}">${esc(empty)}</td></tr>`
    }</tbody></table>`;
    const small=v=>`<small>${esc(v)}</small>`;
    const food=i=>`<b>${esc(i.title)}</b>${small(i.code+" · "+i.unit)}`;
    function warn(msg){
        const area=document.querySelector(".tjy-rp dialog[open] .rp-feedback");
        if(!area)return frappe.show_alert({message:msg,indicator:"orange"});
        area.textContent=msg;
        area.hidden=false;
    }
    function errorText(err){
        try{
            const raw=err?.responseJSON?._server_messages||err?._server_messages;
            const first=JSON.parse(raw)[0];
            const text=typeof first==="string"?JSON.parse(first).message:first.message;
            if(typeof text==="string"&&text.length<=400)return text;
        }catch{ /* Transport failures do not carry Frappe validation messages. */ }
        return "操作未完成，请核对学校权限、定价日期与食材单价，或刷新后重试。";
    }
    const api=async(method,args={})=>{
        const res=await frappe.call({method:"tongjianyun.tongjianyun_supervision.regional_pricing."+method,
            type:["reference","dashboard"].includes(method)?"GET":"POST",args});
        if(res.exc||res.message==null)throw res;
        return res.message;
    };
    function chart(points,currency,unit){
        if(points.length<2)return `<div class="rp-note">同校、同模式、同单位的版本不足两期，暂不绘制趋势。</div>`;
        const list=points.slice(-8),vals=list.map(p=>p.price),lo=Math.min(...vals),hi=Math.max(...vals);
        const coords=list.map((p,i)=>[45+i*550/(list.length-1),hi===lo?74:120-(p.price-lo)*87]);
        return `<div class="rp-plot"><b>最近 ${list.length} 期 · ${esc(currency)} / ${esc(unit)}</b>
            <svg viewBox="0 0 640 155" role="img" aria-label="定价走势">
            <path d="M35 130 H605" stroke="#c9ded4"/><polyline points="${coords.map(v=>v.join(",")).join(" ")}" fill="none" stroke="#16805d" stroke-width="2.5"/>
            ${coords.map(([x,y],i)=>`<circle cx="${x}" cy="${y}" r="4" fill="#13875d"><title>${esc(list[i].day)} · ${amount(vals[i])}</title></circle>
            <text x="${x}" y="${y-11}" text-anchor="middle">${amount(vals[i])}</text>
            <text x="${x}" y="149" text-anchor="middle">${list[i].day.slice(5)}</text>`).join("")}</svg></div>`;
    }
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"食材定价管理",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-rp";page.main.empty().append(root);
        const $=selector=>root.querySelector(selector),val=name=>$(`[name="${name}"]`)?.value||"";
        let data,tab=0,school="",q="",category="",mode="",stage="",p=0,seq=0,editing,working=false,refs={},lookup=0;
        let schools,items,write,groups,first="",last="",current;
        const size=25,sheet=id=>data.sheets.find(s=>s.id===id);
        const label=co=>schools.get(co)?.title||co;
        const scope=s=>s.schools.length===1?esc(label(s.schools[0])):`${s.schools.length} 所学校${s.partial?"（可见）":""}`;
        const period=s=>s.end<s.start?"生效前停用":`${s.start} 至 ${s.end}`;
        const copyable=s=>!s.partial&&s.schools.every(c=>schools.get(c)?.write);
        const buttons=s=>btn("detail",s.actions.includes("审核通过")?"审核":s.actions.length?"办理":"查看",s.id,"link");
        function close(){
            $("dialog")?.close();editing=null;
        }
        async function load(){
            const ticket=++seq;
            try{
                const doc=await api("dashboard",first?{first,last}:{});
                if(ticket!==seq)return;
                data=doc;first=doc.first;last=doc.last;
                schools=new Map(doc.schools.map(s=>[s.id,s]));
                if(!schools.has(school))school="";
                items=new Map(doc.catalog.map(i=>[i.code,i]));
                write=doc.schools.filter(s=>s.write);
                groups=[...new Set(doc.catalog.map(i=>i.category))].sort((a,b)=>a.localeCompare(b,"zh-CN"));
                refs={};lookup++;close();render();
                await reference();
            }catch{
                if(ticket===seq)root.innerHTML=`<div class="rp-empty">未能加载定价，请检查网络和学校授权。 ${btn("refresh","重试")}</div>`;
            }
        }
        async function reference(){
            const id=++lookup;
            refs={};
            if(!school||(!schools.get(school)?.guidance&&!schools.get(school)?.supply))return;
            try{
                const value=await api("reference",{company:school,day:data.today});
                if(id===lookup){refs=value;grid();}
            }catch{if(id===lookup)warn("参考价暂不可用，请刷新重试。");}
        }
        function reset(){p=0;q="";category="";mode="";stage="";}
        function render(){
            const numbers=metrics(data,school);
            root.innerHTML=`<div class="rp-header"><div><h3>食材定价管理</h3>${small(`已授权 ${schools.size} 所学校 · 按库存单位、本位币未税单价执行`)}</div>
            ${btn("refresh","刷新")}${write.length?btn("new","＋ 新建定价","","primary"):""}</div>
            <div class="rp-kpis">${["已定价食材","未定价食材","生效中","7 天内到期","待审核","超价采购"].map((title,n)=>
                `<button type="button" data-rp="kpi" data-id="${n}"><span>${title}</span><b>${numbers[n]}</b><span>${n<2?"种":n===5?"单":"份"}</span></button>`).join("")}</div>
            <div class="rp-panel"><div class="rp-tabs">${tabs.map((t,i)=>i===1&&!write.length?"":btn("tab",t,i,i===tab?"active":"")).join("")}</div>
            <div class="rp-filters"><input name="q" aria-label="搜索食材或单号" type="search" value="${esc(q)}" placeholder="搜索食材、编码或单号">
            ${sel("school",data.schools.map(s=>[s.id,s.title]),school,"全部授权学校")}
            ${stage==="未定价"?"":sel("mode",modes,mode,"定价方式")}${sel("category",groups,category,"食材分类")}
            ${tab===0?sel("stage",["生效中","即将到期","未定价","待生效","待审核","已审核","已到期","已停用","已撤回","已驳回"],stage,"全部状态"):""}
            ${tab===4?`<input name="first" type="date" aria-label="订单起始日期" value="${first}">至<input name="last" type="date" aria-label="订单截止日期" value="${last}">${btn("dates","查询")}`:""}
            ${btn("reset","重置","","link")}</div><div class="rp-note"></div><div class="rp-scroll"></div><div class="rp-foot"></div></div><dialog></dialog>`;
            grid();
        }
        function grid(){
            const docs=prices(data,school);
            let heads,rows,empty="暂无匹配记录",note="";
            if(tab===4){
                const entries=data.exceptions.filter(e=>(!school||e.school===school)&&(!mode||e.mode===mode)&&
                    matches({...e,category:items.get(e.code)?.category},q,category,e.order));
                heads=["采购订单","学校","食材 / 单位","定价方式","定价","成交价","核对结果","例外复核"];
                rows=entries.map(e=>[esc(e.order)+small(e.day),esc(label(e.school)),food(e),tag(e.mode),amount(e.price)+small(e.currency),
                    amount(e.actual),tag(e.status),esc(e.review||"—")]);
                const entitled=data.schools.some(s=>(!school||s.id===school)&&s.orders);
                note=entitled?"仅统计拥有订单权限学校的已提交订单，按提交时的价格快照核对，排除已取消订单。":"查看采购执行情况还需要该校的历史采购订单权限。";
                if(!entitled)empty="未获订单查看权限";
            }else if(tab===1||tab===2){
                heads=["定价单号","适用学校","食材数量","定价方式","生效区间","状态","操作"];
                rows=docs.filter(s=>(tab===1?copyable(s)&&s.stage==="已发布":(stage?s.state===stage:["待审核","已审核"].includes(s.stage)))&&
                    (!mode||s.mode===mode)&&s.items.some(i=>matches(i,q,category,s.id))).map(s=>[esc(s.id),scope(s),s.items.length+" 种",tag(s.mode),
                    period(s),tag(s.state),tab===1?btn("copy","复制调价",s.id,"link"):buttons(s)]);
                note=tab===1?"选择原定价复制到新一期，支持按分类、比例或金额调整。新价格须重新审核发布。":"审核须由另一位获授权人员办理，审核通过后由申请人发布。";
            }else if(stage==="未定价"){
                const live=new Set(docs.filter(s=>s.state==="生效中").flatMap(s=>s.items.map(i=>i.code)));
                heads=["食材 / 单位","食材分类","定价状态","操作"];
                rows=data.catalog.filter(i=>!live.has(i.code)&&matches(i,q,category)).map(i=>[food(i),esc(i.category),tag("未定价"),
                    (school?schools.get(school).write:write.length)?btn("single","定价",i.code,"link"):"—"]);
                note="当前所选范围内没有生效定价的食材。按学校筛选可查看各校缺项。";
            }else{
                const history=tab===3;
                const lines=docs.filter(s=>(!mode||s.mode===mode)&&(history?s.stage==="已发布"&&s.start<=s.end:
                    !stage||(stage==="即将到期"?expiring(s,data.today):s.state===stage)))
                    .flatMap(s=>s.items.filter(i=>matches(i,q,category,s.id)).map(i=>({i,s})));
                if(history)lines.sort((a,b)=>b.s.start.localeCompare(a.s.start));
                heads=["食材 / 单位","适用学校","定价方式","定价单价",...(school?["今日指导 / 供货价"]:[]),"生效区间","状态","操作"];
                rows=lines.map(({s,i})=>{
                    const ref=refs[i.code]||{};
                    const guide=ref.unit===i.unit?ref.guide:null;
                    return [`<b>${esc(i.title)}</b> · ${esc(i.unit)}`+small(i.code+" / "+s.id),scope(s),tag(s.mode),`<strong>${amount(i.rate)}</strong> ${esc(s.currency)}`,
                        ...(school?[`${guide==="价格冲突"?"冲突":amount(guide)} / ${amount(ref.supply_unit===i.unit?ref.supply:null)}`]:[]),
                        period(s),tag(s.state),history?btn("trend","价格走势",s.id+"|"+i.code,"link"):buttons(s)];
                });
                note=history?"按学校、定价方式和库存单位比较历次发布价格。":school?
                    "参考列按独立权限展示教育局指导价与最低有效供货价。空缺、无权或单位不符时显示 —。":
                    "食材按授权范围去重，任一学校生效即计入已定价。选择学校可查看本校参考价。超价采购按查询期统计，默认本月至今。";
            }
            const pages=Math.max(1,Math.ceil(rows.length/size));
            p=Math.min(p,pages-1);
            $(".rp-note").textContent=note;
            $(".rp-scroll").innerHTML=table(heads,rows.slice(p*size,(p+1)*size),empty);
            $(".rp-scroll").scrollTop=0;
            $(".rp-foot").innerHTML=`<span>共 ${rows.length} 条</span>${p>0?btn("prev","上一页"):""} ${p+1} / ${pages} ${p+1<pages?btn("next","下一页"):""}`;
        }
        function drawer(title,body,footer){
            const d=$("dialog");
            d.innerHTML=`<div class="rp-header"><h3>${esc(title)}</h3>${btn("close","关闭")}</div>
                <div class="rp-body">${body}</div><div class="rp-feedback" role="alert" hidden></div><div class="rp-foot">${footer}</div>`;
            if(!d.open)d.showModal();
        }
        function details(s){
            current=s;
            drawer(s.id+" · 定价详情",`<div class="rp-row">${tag(s.mode)} ${tag(s.state)} ${period(s)}</div>
                <h4>适用学校 · ${s.schools.length} 所</h4>${esc(s.schools.map(label).join("、"))}
                ${s.reason?`<h4>定价说明</h4>${esc(s.reason)}`:""}
                ${s.partial?small("仅显示获授权学校的已发布价格"):""}
                <h4>定价明细 · ${s.items.length} 种</h4><div class="rp-box">${table(["食材 / 单位","分类","单价 · "+s.currency,"操作"],s.items.map(i=>[
                    food(i),esc(i.category),amount(i.rate),btn("trend","走势",s.id+"|"+i.code,"link")]))}</div>
                ${s.history.length?"<h4>操作记录</h4>":""}${s.history.map(h=>`<p>${esc(h.action)}　${esc(h.by)}　${esc(h.at)} ${small(h.note)}</p>`).join("")}
                ${s.actions.length?'<textarea name="note" rows="2" maxlength="300" placeholder="办理意见，驳回、停用时必填"></textarea>':""}`,
                (copyable(s)?btn("copy","复制调价",s.id):"")+s.actions.map(a=>btn("decide",a,a,["审核通过","发布"].includes(a)?"primary":"")).join(""));
        }
        function plot(s,i,co){
            const list=trend(data.sheets,i.code,co,s.mode,i.unit,s.currency);
            current={s,i};
            drawer(i.title+" · 历史价格走势",`<div class="rp-row">${sel("plot",s.schools.map(x=>[x,label(x)]),co)} ${tag(s.mode)}</div>
                ${chart(list,s.currency,i.unit)}${table(["生效日期","单价","较上期"],list.map((r,n)=>[r.day,amount(r.price),
                n?((r.price/list[n-1].price-1)*100).toFixed(2)+"%":"—"]).reverse())}`,btn("detail","查看定价单",s.id));
        }
        function edit(s,code){
            const start=s&&s.end>=data.today?shift(s.end,1):data.today;
            editing={schools:new Set(s?s.schools:school&&schools.get(school)?.write?[school]:[]),
                rates:new Map(s?s.items.map(i=>[i.code,i.rate]):[]),source:s,offset:0};
            if(s&&s.items.some(i=>items.get(i.code)?.unit!==i.unit)){
                editing=null;return warn("原定价含已停用或单位变更的食材，请重新新建定价。");
            }
            drawer(s?"复制调价 · "+s.id:"新建食材定价",`<div class="rp-fields"><label>定价方式${sel("rule",modes,s?.mode||modes[0])}</label>
                <label>生效日期<input name="start" type="date" value="${start}" min="${data.today}"></label>
                <label>结束日期<input name="end" type="date" value="${shift(start,29)}" min="${start}"></label></div>
                <div class="rp-note" id="rp-tips"></div><h4>适用学校 <span id="rp-count"></span></h4>
                <div class="rp-row">${sel("area",data.areas.map(a=>[a.id,a.title]),"","全部授权区域")}
                ${btn("all","选中当前区域全部可维护学校","","link")}${btn("clear","清空","","link")}</div>
                <div class="rp-schools"></div>
                <h4>定价明细 <span id="rp-total"></span></h4>
                <div class="rp-row"><input name="find" type="search" placeholder="食材名称或编码" value="${esc(code)}">
                ${sel("group",groups,"","全部分类")}${btn("template","下载模板")}${btn("upload","导入 Excel")}<input name="file" type="file" accept=".xlsx" hidden></div>
                <div class="rp-row">${sel("by",["统一填价","比例","金额"],"统一填价")}<input type="number" name="delta" step="any" placeholder="单价、涨跌 % 或金额">
                ${btn("apply","应用到筛选结果")}${btn("undo","撤销上次调整","","link")}</div>
                <div class="rp-box" id="rp-edit"></div><div class="rp-row" id="rp-pages"></div>
                <label>定价说明<textarea name="reason" maxlength="300" rows="2" placeholder="请说明定价依据或调价原因"></textarea></label>`,
                btn("close","取消")+btn("submit","提交审核","","primary"));
            schoolList();editGrid();tips();
        }
        function tips(){
            $("#rp-tips").textContent={
                指导价:"高于指导价时提醒，不阻止订单提交。",
                最高限价:"超限须填写例外说明，由另一位采购主管复核后方可提交。",
                统一执行价:"采购未税单价必须等于执行价，不允许例外。"
            }[val("rule")]+" 金额以学校本位币和库存单位为准，留空跳过。";
        }
        const targets=()=>write.filter(s=>!val("area")||s.areas.includes(val("area")));
        function schoolList(){
            const list=targets();
            $(".rp-schools").innerHTML=list.map(s=>`<label><input type="checkbox" data-co="${esc(s.id)}"
                ${editing.schools.has(s.id)?"checked":""}>${esc(s.title)} · ${esc(s.currency)}</label>`).join("")||"该区域暂无可维护学校";
            $("#rp-count").textContent=`已选 ${editing.schools.size} 所`;
        }
        const filtered=()=>data.catalog.filter(i=>matches(i,val("find"),val("group")));
        const totals=()=>$("#rp-total").textContent=`已填 ${editing.rates.size} 种`;
        function editGrid(){
            totals();
            const rows=filtered(),start=editing.offset;
            $("#rp-edit").innerHTML=table(["食材 / 库存单位","食材分类","原单价","定价单价"],
                rows.slice(start,start+30).map(i=>[food(i),esc(i.category),
                amount(editing.source?.items.find(o=>o.code===i.code)?.rate),
                `<input type="number" step="0.000001" min="0.000001" max="1000000" data-code="${esc(i.code)}" aria-label="${esc(i.title)}定价" value="${esc(editing.rates.get(i.code))}" placeholder="未定价">`]));
            $("#rp-edit").scrollTop=0;
            $("#rp-pages").innerHTML=`匹配 ${rows.length} 种 · ${Math.min(rows.length,start+1)}–${Math.min(start+30,rows.length)}
                ${start?btn("less","上一页"):""}${start+30<rows.length?btn("more","下一页"):""}`;
        }
        function batch(){
            const delta=val("delta"), by=val("by"), rows=filtered();
            const changed=by==="统一填价"?rows:rows.filter(i=>editing.rates.has(i.code));
            if(!changed.length)return warn("当前没有可调整价格，请先填价或复制上期定价。");
            const next=new Map(editing.rates);
            for(const i of changed){
                const price=by==="统一填价"?delta:adjust(next.get(i.code),by,delta);
                if(!price||!(Number(price)>0&&Number(price)<=1e6))return warn("请检查调价数值，结果须为有效正数。");
                next.set(i.code,price);
            }
            if(!window.confirm(`将更改筛选结果中的 ${changed.length} 种食材，包含其他分页。确认应用？`))return;
            editing.undo=editing.rates;editing.rates=next;editGrid();
        }
        async function excel(file){
            if(!file){
                const link=document.createElement("a");
                link.href="data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,"+await api("spreadsheet");
                link.download="食材定价模板.xlsx";link.click();return;
            }
            if(file.size>2097152)return warn("请上传 2 MB 以内的 Excel 模板。");
            const owner=editing;
            const encoded=await new Promise((ok,no)=>{
                const r=new FileReader();r.onload=()=>ok(r.result.split(",")[1]);r.onerror=no;r.readAsDataURL(file);
            });
            const rows=await api("spreadsheet",{encoded});
            if(!editing||editing!==owner||!window.confirm(`校验通过，导入 ${rows.length} 种食材并覆盖同名编码的单价？`))return;
            editing.undo=new Map(editing.rates);
            rows.forEach(i=>editing.rates.set(i.code,i.rate));editGrid();
        }
        async function submit(){
            const draft={mode:val("rule"),start:val("start"),end:val("end"),reason:val("reason").trim(),schools:[...editing.schools],
                items:[...editing.rates].map(([code,rate])=>({...items.get(code),rate}))};
            if(!draft.start||draft.start<data.today||draft.start>draft.end)return warn("请检查生效和结束日期。");
            if(!draft.schools.length||!draft.reason||!draft.items.length)return warn("请勾选学校、填写食材单价和定价说明。");
            if(!window.confirm(`向 ${draft.schools.length} 所学校提交 ${draft.items.length} 种食材的${draft.mode}审核？`))return;
            await api("submit",{data:JSON.stringify(draft)});
            close();reset();tab=2;school="";await load();
        }
        async function decide(action){
            const note=val("note").trim();
            if(["停用","驳回"].includes(action)&&!note)return warn("请填写办理原因。");
            const tip=action==="停用"?"生效中的定价自次日起停止，未来定价取消生效。":"";
            if(!window.confirm(`${tip}确认${action} ${current.id}（${current.mode}，${current.schools.length} 所学校）？`))return;
            await api("decide",{name:current.id,version:current.version,action,note});
            close();await load();
        }
        root.addEventListener("input",({target:t})=>{
            if(t.name==="q"){q=t.value;p=0;grid();}
            if(t.name==="find"){editing.offset=0;editGrid();}
            if(t.dataset.code){
                if(t.value)editing.rates.set(t.dataset.code,t.value);
                else editing.rates.delete(t.dataset.code);
                totals();
            }
        });
        root.addEventListener("change",({target:t})=>{
            if(t.dataset.co){
                if(t.checked)editing.schools.add(t.dataset.co);
                else editing.schools.delete(t.dataset.co);
                $("#rp-count").textContent=`已选 ${editing.schools.size} 所`;return;
            }
            switch(t.name){
                case "plot":return plot(current.s,current.i,t.value);
                case "area":editing.schools.clear();return schoolList();
                case "group":editing.offset=0;return editGrid();
                case "rule":return tips();
                case "start":$('[name="end"]').min=t.value;return;
                case "file":if(t.files[0])excel(t.files[0]).catch(err=>warn(errorText(err)));t.value="";return;
                case "school":school=t.value;refs={};reference();break;
                case "category":category=t.value;break;
                case "mode":mode=t.value;break;
                case "stage":stage=t.value;mode="";break;
                default:return;
            }
            p=0;render();
        });
        root.addEventListener("click",async e=>{
            const b=e.target.closest("[data-rp]");
            if(!b||working)return;
            const {rp,id}=b.dataset;
            working=true;
            if($(".rp-feedback"))$(".rp-feedback").hidden=true;
            try{
                switch(rp){
                    case "refresh":return await load();
                    case "close":return close();
                    case "tab":reset();tab=Number(id);break;
                    case "dates":{
                        const start=val("first"),end=val("last");
                        if(!start||start>end||end>shift(start,366))return warn("请检查订单日期，单次最多查询一年。");
                        first=start;last=end;p=0;return await load();
                    }
                    case "kpi":reset();tab=Number(id)===5?4:Number(id)===4?2:0;stage=["生效中","未定价","生效中","即将到期","待审核",""][Number(id)];break;
                    case "reset":reset();school="";refs={};lookup++;first="";last="";return await load();
                    case "prev":p--;return grid();
                    case "next":p++;return grid();
                    case "new":return edit(null,"");
                    case "single":return edit(null,id);
                    case "copy":return edit(sheet(id),"");
                    case "detail":return details(sheet(id));
                    case "trend":{
                        const cut=id.indexOf("|"),s=sheet(id.slice(0,cut)),i=s.items.find(x=>x.code===id.slice(cut+1));
                        return plot(s,i,school||s.schools[0]);
                    }
                    case "all":editing.schools=new Set(targets().map(s=>s.id));return schoolList();
                    case "clear":editing.schools.clear();return schoolList();
                    case "more":editing.offset+=30;return editGrid();
                    case "less":editing.offset-=30;return editGrid();
                    case "apply":return batch();
                    case "undo":if(editing.undo){editing.rates=editing.undo;editing.undo=null;editGrid();}return;
                    case "template":return await excel();
                    case "upload":return $('[name="file"]').click();
                    case "submit":return await submit();
                    case "decide":return await decide(id);
                    default:return;
                }
                render();
            }catch(err){warn(errorText(err));}
            finally{working=false;}
        });
        wrapper.refreshPricing=load;
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.refreshPricing();
})();
