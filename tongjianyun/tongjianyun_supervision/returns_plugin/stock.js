"use strict";
const $ = s => document.querySelector(s);
const form = $("#filters"), login = $("#login"), drawer = $("dialog");
const labels = {schools:"按学校汇总",foods:"按食材汇总",lots:"批次库存明细",alerts:"异常库存"};
const esc = v => String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const val = v => esc(v??"—");
const amount = r => !r.money ? "未授权" : r.amount==null ? (r.asOf===null?"—":"待核价") :
    "¥ "+r.amount.replace(/\B(?=(\d{3})+\.)/g,",");
const tag = t => {
    const color = ["正常","已同步"].includes(t) ? "good" :
        ["负库存","过期","账实差异","待补传"].includes(t) ? "red" : "amber";
    return `<span class="tag ${color}">${esc(t)}</span>`;
};
const flags = r => (r.flags.length?r.flags:["正常"]).map(tag).join("");
const num = n => `<td class="num">${val(n)}</td>`;
const badge = n => `<td class="num${n?" issue":""}">${val(n)}</td>`;
const link = s => `<button class="link">${esc(s)}</button>`;
const small = s => `<small>${val(s)}</small>`;
const cell = (s,sub) => `<td>${val(s)}${small(sub)}</td>`;
let view="schools", data, drill=null, applied, serial=0, detailSerial=0, currentId, historyPage=1, dirty=false;
const paths=[
    "M2 9l10-6 10 6M5 10v10h14V10m-16 10h18M10 20v-6h4v6",
    "M12 21V11M4 7L12 3l8 4v10l-8 4-8-4zM4 7l8 4 8-4M8 5l8 4",
    "", "M4 6h16v15H4zM4 10h16M8 3v5M16 3v5M12 13v3l2 1",
    "M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0M12 6v7m0 4v.1",
    "M12 3L2 21h20zM12 10v4m0 3v.1"
];
function metrics(summary){
    const titles=["库存学校","食材种类","库存金额（元）","临期批次","过期批次","异常批次"];
    const values=summary?[summary.schools,summary.foods,amount(summary),summary.expiring,summary.expired,summary.alerts]:[];
    return titles.map((title,i)=>`<div class="metric"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
        stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="${paths[i]}"/></svg>
        <span>${title}</span><b class="${i===2&&(!summary?.amount||values[i].length>11)?"masked":""}">${val(values[i])}</b></div>`).join("");
}
function reset(){
    serial++;detailSerial++;drawer.close();
    $("#loading").hidden=$("main").hidden=$("#logout").hidden=$("#returns").hidden=true;
    login.hidden=false;login.reset();form.reset();
    for (const select of form.querySelectorAll("select")) select.replaceChildren();
    for (const s of ["article","#user","#scope","#metrics","nav","tbody","#sync","#coverage","#notice","#drill span","#page","#total"]) $(s).replaceChildren();
    data=applied=drill=currentId=null;
    dirty=false;view="schools";
    login.elements.login.focus();
}
async function request(path,opts={}){
    const response=await fetch("../api/"+path,{cache:"no-store",signal:AbortSignal.timeout(20000),...opts});
    if (response.status===401 && path!=="login") reset();
    if (!response.ok){
        const body=await response.json().catch(()=>({}));
        throw Error(body.error||"库存服务暂时不可用");
    }
    if(response.status===204)return;
    return response.headers.get("Content-Type")?.includes("application/json")?response.json():response.blob();
}
const post=(path,body)=>request(path,{method:"POST",headers:{"Content-Type":"application/json","X-Returns":"1"},body:JSON.stringify(body)});
login.onsubmit=async e=>{
    e.preventDefault();
    $("#login-error").textContent="";login.querySelector("button").disabled=true;
    try { await post("login",Object.fromEntries(new FormData(login))); login.reset(); await load(); }
    catch(err){$("#login-error").textContent=err.message;}
    finally {login.querySelector("button").disabled=false;}
};
$("#logout").onclick=async()=>{
    try { await post("logout");reset(); }
    catch {$("#notice").textContent="退出失败，请重试";}
};
function options(o,params){
    for(const [key,name] of Object.entries({school:"学校",canteen:"食堂",warehouse:"仓库",supplier:"供应商",issue:"异常类型"})){
        const el=form.elements[key];
        const entries=key==="school"?o.schools.map(s=>[s.school,s.title+" · "+s.school]):
            (key==="issue"?o.issues:o[key]).map(v=>[v,v]);
        el.replaceChildren(new Option("全部"+name,""),...entries.map(([v,t])=>new Option(t,v)));
        el.value=params.get(key)||"";
        if(el.selectedIndex<0)el.value="";
    }
}
function renderRows(d){
    const schools=view==="schools",foods=view==="foods";
    const cols=schools?["学校 / 编码","食材种类","库存批次","账存数量","库存金额","临期","过期","异常","数据截至 · 北京时间","同步状态","操作"]:
        foods?["食材 / 编码","分布学校","库存批次","账存数量","可用数量","库存金额","临期","过期","异常","同步状态","操作"]:
        ["食材 / 批次","学校 / 食堂","仓库","供应商","账存","预留","可用","单价 / 金额（元）","到期日","库存状态","操作"];
    $("thead").innerHTML="<tr>"+cols.map((col,i)=>{
        const numeric=schools||foods ? (i>=1&&i<=8&&!(schools&&i===3)) : i>=4&&i<=7;
        return `<th class="${numeric?"num":""}">${col}</th>`;
    }).join("")+"</tr>";
    $("tbody").innerHTML=d.rows.map((r,i)=>{
        let cells;
        if(schools){
            const qty=Object.entries(r.qtyByUnit).map(([unit,n])=>esc(n+" "+unit)).join(" · ");
            cells=`<td>${esc(r.title)}${small(r.school)}</td>${num(r.foods)}${num(r.lots)}<td>${qty||"—"}</td>
                ${num(amount(r))}${badge(r.expiring)}${badge(r.expired)}${badge(r.alerts)}<td>${val(r.asOf)}</td><td>${tag(r.sync)}</td>`;
        }else if(foods){
            cells=`<td>${esc(r.food)}${small(r.code)}</td>${num(r.schools)}${num(r.lots)}
                ${num(r.qtyByUnit[r.unit]+" "+r.unit)}${num(r.available+" "+r.unit)}${num(amount(r))}
                ${badge(r.expiring)}${badge(r.expired)}${badge(r.alerts)}<td>${tag(r.incomplete?"待核对":"已同步")}</td>`;
        }else{
            cells=`${cell(r.food,r.lot)}<td>${esc(r.title)}${small(r.canteen)}${r.sync!=="已同步"?tag(r.sync):""}</td>
                <td>${esc(r.warehouse)}</td><td>${esc(r.supplier||"未记录")}</td>${num(r.qty+" "+r.unit)}${num(r.reserved)}${num(r.available)}
                <td class="num">${r.money?val(r.rate)+small(amount(r)):"未授权"}</td><td>${val(r.expiry)}</td><td>${flags(r)}</td>`;
        }
        const available=!schools||r.lots;
        return `<tr ${available?`data-index="${i}"`:""}>${cells}<td>${available?link(schools||foods?"查看批次 ›":"详情 ›"):"—"}</td></tr>`;
    }).join("");
    $("#empty").hidden=!!d.rows.length;
    $("#empty").textContent=!d.options.schools.length?"尚未获得学校库存查看权限":!d.summary?"没有已同步的库存数据":"暂无符合条件的库存记录";
}
function render(d,params,auto){
    $("#user").textContent=d.login;
    const good=d.sync.filter(s=>s.sync==="已同步").length;
    const missing=d.sync.length-good;
    $("#sync").textContent=`同步 ${good}/${d.sync.length} 校${missing?` · ${missing} 校待核对`:""} ›`;
    $("#sync").classList.toggle("warning",!!missing);
    $("#scope").textContent=`${d.checked} 查询 · 每 30 秒刷新`;
    $("#metrics").innerHTML=metrics(d.summary);
    $("#coverage").classList.toggle("warn",!!missing);
    $("#coverage").textContent=(missing?"含未接入或同步异常学校，仅汇总已收到的账存。":"")+
        "临期指 7 天内到期。可用量扣除预留，排除过期、隔离和缺效期批次。异常按批次去重。";
    $("nav").innerHTML=Object.keys(labels).map(v=>`<button data-view="${v}" aria-pressed="${view===v}" class="${view===v?"active":""}">${labels[v]}<small>${d.counts[v]}</small></button>`).join("");
    if(!auto||!form.contains(document.activeElement))options(d.options,params);
    $("#drill").hidden=!drill;
    $("#drill span").textContent=drill?.label||"";
    renderRows(d);
    if(!auto)$(".grid").scrollTop=0;
    $("#total").textContent="共 "+d.total+({schools:" 所学校",foods:" 个食材与单位组合"}[view]||" 个批次");
    $("#page").textContent=`${d.page} / ${Math.max(1,Math.ceil(d.total/d.size))}`;
    $("#prev").disabled=d.page<=1;$("#next").disabled=d.page*d.size>=d.total;
    $("#export").disabled=!d.exportable;
    $("#notice").textContent=d.counts[view==="alerts"?"alerts":"lots"]?
        !d.exportable?"部分学校未开通库存导出，请按学校筛选。":!d.exportMoney?"部分学校未开通金额权限，导出将省略价格和金额。":"":"";
}
async function load(page=1,auto=false){
    const version=++serial;
    const params=new URLSearchParams(new FormData(form));
    params.set("view",view);params.set("page",page);params.set("size",$("#size").value);
    if(drill?.code){params.set("code",drill.code);params.set("unit",drill.unit);}
    $("#export").disabled=true;
    dirty=false;
    try{
        const result=await request("stock/list?"+params);
        if(version!==serial)return;
        data=result;applied=params;
        render(data,params,auto);
        $("#loading").hidden=login.hidden=true;
        $("main").hidden=$("#logout").hidden=$("#returns").hidden=false;
    }catch(err){
        if(version!==serial)return;
        if(!data){reset();$("#login-error").textContent=err.message;return;}
        $("#notice").textContent="库存未更新，请重新查询。"+err.message;
        $("#sync").textContent="连接异常";$("#scope").textContent="";
        $("#sync").classList.add("warning");
        for(const s of ["tbody","#metrics","nav","#total","#page","#coverage"])$(s).replaceChildren();
        $("#next").disabled=$("#prev").disabled=true;
        drawer.close();
    }
}
function info(title,value){return `<div><dt>${title}</dt><dd>${val(value)}</dd></div>`;}
function graph(points){
    const ys=points.map(p=>Number(p.balance)), low=Math.min(0,...ys), high=Math.max(0,...ys);
    const dots=points.map((p,i)=>[points.length>1?12+i*576/(points.length-1):300,96-82*(ys[i]-low)/(high-low||1)]);
    const zero=96+82*low/(high-low||1);
    return `<div class="legend"><span>最低 ${Math.min(...ys)}</span><span>最高 ${Math.max(...ys)}</span></div>
      <svg class="chart" role="img" aria-label="库存变化折线图" viewBox="0 0 600 108">
      <path d="M8 ${zero}H592" stroke="#c1d5cb" stroke-dasharray="5 4"/>
      <polyline points="${dots.map(p=>p.join(",")).join(" ")}" stroke="#15865a" stroke-width="2.5" fill="none"/>
      ${dots.map(([x,y],i)=>`<circle cx="${x}" cy="${y}" r="4" fill="#127351"><title>${esc(points[i].stamp)} · ${ys[i]}</title></circle>`).join("")}</svg>
      <div class="legend"><span>${esc(points[0].stamp)}</span><span>${esc(points.at(-1).stamp)}</span></div>`;
}
function contents(r){
    return `<div class="doc-title"><strong>${esc(r.food)}</strong>${flags(r)}</div>
    <p>${esc(r.title)} · ${esc(r.canteen)} · ${esc(r.warehouse)}</p>
    <dl class="summary">${info("账面库存",r.qty+" "+r.unit)}${info("预留",r.reserved+" "+r.unit)}${info("可用库存",r.available+" "+r.unit)}</dl>
    <dl>${info("食材编码",r.code)}${info("批次",r.lot)}${info("来源供应商",r.supplier||"未记录")}${info("到期日",r.expiry)}
    ${r.money?info("单价（元）",r.rate)+info("库存金额（元）",amount(r)):""}
    ${info("最近盘点",r.counted_at)}${info("未处理盘点差异",r.difference)}
    ${info("批次最后变动",r.updated)}${info(r.sync+" · 数据截至",r.asOf)}</dl>
    <section><h2>库存变化 · 最近 ${r.trend.length} 笔（${esc(r.unit)}）</h2>${graph(r.trend)}</section>
    <section><h2>库存流水 · ${r.total} 笔</h2><div class="table-wrap"><table>
    <thead><tr><th>业务 / 时间</th><th>原单号</th><th>经办人</th><th class="num">业务数量</th><th class="num">账存变动</th><th class="num">结存</th></tr></thead>
    <tbody>${r.events.map(e=>`<tr>${cell(e.kind,e.stamp)}<td>${esc(e.ref)}</td><td>${esc(e.operator||"—")}</td>
        <td class="num">${val(e.qty)}${e.difference!==null?small("差异 "+e.difference):""}</td>
        ${num(e.delta)}${num(e.balance)}</tr>`).join("")}</tbody></table></div>
    <div class="history"><button data-page="${r.page-1}" ${r.page<=1?"disabled":""}>上一页</button>${r.page}/${Math.ceil(r.total/r.size)}
    <button data-page="${r.page+1}" ${r.page*r.size>=r.total?"disabled":""}>下一页</button></div></section>`;
}
function showSync(){
    currentId=null;
    $(".bar b").textContent="学校同步状态";
    $("article").innerHTML=`<p>北京时间。超过 15 分钟未更新标记为同步超时，缺少连续流水标记为待补传。</p>
    <table><thead><tr><th>学校</th><th>数据截至</th><th>流水序号</th><th>状态</th></tr></thead><tbody>
    ${data.sync.map(s=>`<tr>${cell(s.title,s.school)}<td>${val(s.asOf)}</td>${num(s.through)}<td class="status">${tag(s.sync)}</td></tr>`).join("")}</tbody></table>`;
    if(!drawer.open)drawer.showModal();
}
async function openLot(id,page=1,auto=false){
    const version=++detailSerial;
    currentId=id;historyPage=page;
    $(".bar b").textContent="批次库存详情";
    if(!drawer.open){$("article").textContent="正在读取批次…";drawer.showModal();}
    const scroll=$("article").scrollTop;
    try{
        const result=await request(`stock/lot/${id}?page=${page}`);
        if(version!==detailSerial||!drawer.open)return;
        $("article").innerHTML=contents(result);
        if(auto||page>1)$("article").scrollTop=scroll;
    }catch(err){if(version===detailSerial)$("article").textContent=err.message;}
}
$("#close").onclick=()=>drawer.close();
drawer.onclose=()=>{currentId=null;detailSerial++;$("article").replaceChildren();};
$("article").onclick=e=>{if(e.target.dataset.page)openLot(currentId,Number(e.target.dataset.page));};
$("#sync").onclick=showSync;
$("tbody").onclick=e=>{
    const tr=e.target.closest("[data-index]");
    if(!tr||data.view!==view)return;
    const r=data.rows[tr.dataset.index];
    if(view==="schools"||view==="foods"){
        drill={origin:view,page:data.page,school:form.elements.school.value,label:r.title||r.food+" · "+r.unit};
        if(view==="schools")form.elements.school.value=r.school;
        else Object.assign(drill,{code:r.code,unit:r.unit});
        view="lots";load();
    }else openLot(r.id);
};
$("#drill button").onclick=()=>{
    view=drill.origin;form.elements.school.value=drill.school;
    const page=drill.page;drill=null;load(page);
};
$("nav").onclick=e=>{
    const tab=e.target.closest("[data-view]");if(!tab)return;
    view=tab.dataset.view;
    if(["schools","foods"].includes(view))drill=null;
    load();
};
form.onsubmit=e=>{e.preventDefault();load();};
form.onchange=e=>{
    if(e.target.name==="school"){
        for(const key of ["canteen","warehouse","supplier"])form.elements[key].value="";
        drill=null;
    }
    if(e.target.name!=="q")load();
};
form.elements.q.oninput=()=>{
    serial++;dirty=true;$("#export").disabled=true;
    $("#notice").textContent="按回车或点击查询以应用搜索条件。";
};
form.elements.q.onsearch=()=>{if(!form.elements.q.value)load();};
$("#clear").onclick=()=>{form.reset();drill=null;load();};
$("#size").onchange=()=>load();
$("#prev").onclick=()=>load(data.page-1);
$("#next").onclick=()=>load(data.page+1);
$("#reload").onclick=()=>load(data.page);
$("#export").onclick=async()=>{
    try{
        const file=await request("stock/export?"+applied);
        const a=document.createElement("a");
        a.href=URL.createObjectURL(file);a.download="辖区库存批次.csv";a.click();
        setTimeout(()=>URL.revokeObjectURL(a.href),1000);
    }catch(err){$("#notice").textContent=err.message;}
};
async function refresh(){
    if(!data||document.hidden||dirty)return;
    await load(data.page,true);
    if(drawer.open&&data){
        if(currentId)openLot(currentId,historyPage,true);
        else showSync();
    }
}
document.addEventListener("visibilitychange",refresh);
setInterval(refresh,30000);
load();
