"use strict";
const $=s=>document.querySelector(s);
const form=$("#filters"), login=$("#login"), drawer=$("dialog");
const views={schools:"学校盘点概览",history:"历史盘点记录",analysis:"盘盈盘亏分析",alerts:"盘点异常"};
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const val=v=>esc(v??"—");
const small=v=>`<small>${val(v)}</small>`;
const td=(v,sub)=>`<td>${val(v)}${sub==null?"":small(sub)}</td>`;
const num=(v,css="")=>`<td class="num ${css}">${val(v)}</td>`;
const btn=(v,action)=>`<button class="link" data-action="${action}">${esc(v)}</button>`;
const currency=(r,key)=>!r.money?"未授权":r[key]==null?"待核价":"¥ "+r[key].replace(/\B(?=(\d{3})+\.)/g,",");
const price=(r,k)=>num(currency(r,k),!r.money||r[k]==null?"missing":Number(r[k])?k:"");
const status=t=>{
    const css=["已完成","已同步","已调整","已处理","复核通过","相符"].includes(t)?"good":
        ["已逾期","退回复核","待补传"].includes(t)?"red":["未复核","未安排","已记录"].includes(t)?"":"amber";
    return `<span class="tag ${css}">${esc(t)}</span>`;
};
const headers=cols=>"<tr>"+cols.map(s=>s.startsWith("#")?`<th class="num">${s.slice(1)}</th>`:`<th>${s}</th>`).join("")+"</tr>";
const table=(cols,body,css="")=>`<div class="table-wrap"><table class="${css}"><thead>${headers(cols)}</thead><tbody>${body}</tbody></table></div>`;
let data,applied,drill=null,view="schools",version=0,detailVersion=0;
async function request(path,opts={}){
    const response=await fetch("../api/"+path,{cache:"no-store",signal:AbortSignal.timeout(30000),...opts});
    if(response.status===401&&path!=="login")signOut();
    if(!response.ok){
        const msg=await response.json().catch(()=>({}));
        throw Error(msg.error||"查询失败，请稍后重试");
    }
    if(response.status===204)return;
    return response.headers.get("Content-Type")?.includes("application/json")?response.json():response.blob();
}
const post=(path,body)=>request(path,{method:"POST",headers:{"Content-Type":"application/json","X-Returns":"1"},body:JSON.stringify(body)});
function month(){
    const today=new Date(Date.now()+8*3600*1000).toISOString().slice(0,10);
    form.elements.start.value=today.slice(0,8)+"01";
    form.elements.end.value=today;
}
function signOut(){
    version++;detailVersion++;drawer.close();
    $("#loading").hidden=$("main").hidden=$("#logout").hidden=$("#returns").hidden=true;
    login.hidden=false;login.reset();form.reset();month();
    for(const sel of form.querySelectorAll("select"))sel.replaceChildren();
    for(const s of ["#user","article","nav","#scope","#metrics","tbody","#notice","#coverage","#drill span","#page","#total"])$(s).replaceChildren();
    view="schools";data=applied=drill=null;
    login.elements.login.focus();
}
login.onsubmit=async e=>{
    e.preventDefault();$("#login-error").textContent="";
    login.querySelector("button").disabled=true;
    try{await post("login",Object.fromEntries(new FormData(login)));login.reset();await load();}
    catch(err){$("#login-error").textContent=err.message;}
    finally{login.querySelector("button").disabled=false;}
};
$("#logout").onclick=async()=>{
    try{await post("logout");signOut();}catch{$("#notice").textContent="退出失败，请重试";}
};
function populate(opts,params){
    for(const [key,title] of Object.entries({school:"学校",canteen:"食堂",warehouse:"仓库"})){
        const el=form.elements[key];
        const rows=key==="school"?opts.schools.map(s=>[s.school,s.title+" · "+s.school]):opts[key].map(s=>[s,s]);
        el.replaceChildren(new Option("全部"+title,""),...rows.map(([k,label])=>new Option(label,k)));
        el.value=params.get(key)||"";
        if(el.selectedIndex<0)el.value="";
    }
}
function metrics(s,count){
    const entries=[
        ["应盘点学校",s.scheduled,"M2 9l10-6 10 6M5 10v10h14V10m-16 10h18M10 20v-6h4v6"],
        ["已完成学校",s.done,"M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0M8 12l3 3 5-6"],
        ["未完成学校",s.remaining,"M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0M12 6v6l4 2"],
        ["盘点完成率",s.percent==null?(s.unknown?"待核对":"—"):s.percent+"%","M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0M12 3v9h9"],
        ["盘盈金额",currency(s,"gain"),"M3 17l7-7 4 4 7-8M15 6h6v6"],
        ["盘亏金额",currency(s,"loss"),"M3 7l7 7 4-4 7 8M15 18h6v-6"]
    ];
    if(!count)entries[4][1]=entries[5][1]="—";
    return entries.map(([name,v,path])=>`<div class="metric"><span>${name}<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="${path}"/></svg></span><b class="${String(v).length>11?"masked":""}">${val(v)}</b></div>`).join("");
}
function renderRows(d){
    const columns={
        schools:["学校 / 编码","最近盘点","#单据数","#完成周期","#盘盈金额","#盘亏金额","#待处理行","进度","同步状态","操作"],
        history:["盘点单号 / 时间","学校 / 食堂","仓库","盘点人","#食材行数","#盘盈金额","#盘亏金额","盘点 / 复核","操作"],
        analysis:["食材 / 编码","单位","#涉及学校","#盘点单数","#盘盈数量","#盘亏数量","#盘盈金额","#盘亏金额","#待处理行","操作"],
        alerts:["学校","盘点单号","仓库","盘点日 / 截止日","异常情况","操作"]
    };
    $("thead").innerHTML=headers(columns[view]);
    $("tbody").innerHTML=d.rows.map((r,i)=>{
        let row;
        const amounts=view==="schools"&&!r.count?num(null)+num(null):price(r,"gain")+price(r,"loss");
        if(view==="schools"){
            row=td(r.title,r.school)+td(r.last)+num(r.count)+num(r.scheduled?r.done+" / "+r.scheduled:"—")+amounts+
                num(r.pending,r.pending?"issue":"")+`<td>${status(r.state)}</td><td>${status(r.sync)}</td>
                <td>${btn("周期","periods")}${r.count?btn("历史 ›","history"):""}</td>`;
        }else if(view==="history"){
            row=`<td>${btn(r.ref,"detail")}${small(r.stamp+" · 第 "+r.round+" 轮")}</td>`+td(r.title,r.canteen)+td(r.warehouse)+
                td(r.operators.join("、")||"—")+num(r.count)+amounts+`<td>${status(r.complete?"已完成":"已记录")}${status(r.review)}</td><td>${btn("详情 ›","detail")}</td>`;
        }else if(view==="analysis"){
            row=td(r.food,r.code)+td(r.unit)+num(r.schools)+num(r.documents)+num(r.positive)+num(r.negative)+amounts+
                num(r.pending,r.pending?"issue":"")+`<td>${btn("查看原单 ›","history")}</td>`;
        }else{
            row=td(r.title,r.school)+td(r.ref)+td(r.warehouse)+td(r.day)+`<td>${status(r.reason)}</td>
                <td>${r.id?btn("详情 ›","detail"):btn("查看周期","periods")}</td>`;
        }
        return `<tr data-index="${i}">${row}</tr>`;
    }).join("");
    $(".grid").scrollTop=0;
    $("#empty").hidden=!!d.total;
    $("#empty").textContent=!d.options.schools.length?"尚未获得学校盘点查看权限":view==="alerts"?"该范围内暂无已识别的异常":"该范围内暂无记录";
}
async function load(page=1){
    const token=++version;
    const params=new URLSearchParams(new FormData(form));
    params.set("view",view);params.set("size",$("#size").value);params.set("page",page);
    if(drill?.code){params.set("code",drill.code);params.set("unit",drill.unit);}
    $("#export").disabled=true;
    try{
        const d=await request("counts/list?"+params);
        if(token!==version)return;
        data=d;applied=params;populate(d.options,params);
        $("#loading").hidden=login.hidden=true;
        $("main").hidden=$("#logout").hidden=$("#returns").hidden=false;
        $("#user").textContent=d.login;
        $("#scope").textContent="已授权 "+d.options.schools.length+" 所学校";
        $("#metrics").innerHTML=metrics(d.summary,d.counts.history);
        $("#coverage").classList.toggle("warn",!!d.summary.unknown);
        $("#coverage").textContent=(d.summary.unknown?d.summary.unknown+" 校数据待核对，暂不计算完成率。":"")+
            "进度按学校和所选日期覆盖的周期计算。金额按匹配盘点单的历史单价汇总，盘盈盘亏分开统计。";
        $("nav").innerHTML=Object.keys(views).map(v=>`<button data-view="${v}" aria-pressed="${view===v}" class="${view===v?"active":""}">${views[v]}<small>${d.counts[v]}</small></button>`).join("");
        $("#drill").hidden=!drill;$("#drill span").textContent=drill?.label||"";
        renderRows(d);
        $("#total").textContent="共 "+d.total+({schools:" 所学校",history:" 张盘点单",analysis:" 项食材",alerts:" 项异常"}[view]);
        $("#page").textContent=`${d.page} / ${Math.max(1,Math.ceil(d.total/d.size))}`;
        $("#prev").disabled=d.page<=1;$("#next").disabled=d.page*d.size>=d.total;
        $("#export").disabled=!d.exportable;
        $("#export").title="按当前筛选条件导出全部匹配盘点单明细";
        $("#notice").textContent=!d.counts.history?"":!d.exportable?"部分学校未授权导出，请按学校筛选。":
            !d.exportMoney?"部分学校未授权金额，导出时将省略价格和金额列。":"";
    }catch(err){
        if(token!==version)return;
        if(!data){signOut();$("#login-error").textContent=err.message;return;}
        for(const s of ["#metrics","nav","tbody","#total","#page"])$(s).replaceChildren();
        $("#prev").disabled=$("#next").disabled=true;
        $("#notice").textContent=err.message;
    }
}
function info(k,v){return `<div><dt>${k}</dt><dd>${val(v)}</dd></div>`;}
function contents(d){
    const columns=["食材 / 规格","批次 / 单位","#账存","#实盘","#差异",...(d.money?["#单价","#盘盈","#盘亏"]:[]),"状态 / 原因"];
    const lines=d.lines.map(r=>`<tr data-diff="${Number(r.diff)!==0}">${td(r.food,r.spec||r.code)}${td(r.lot,r.unit)}
        ${num(r.book)}${num(r.actual)}${num(r.diff,Number(r.diff)<0?"loss":Number(r.diff)>0?"gain":"")}
        ${d.money?num(r.rate)+price(r,"gain")+price(r,"loss"):""}
        <td>${status(r.status)}${r.large?status("差异较大"):""}${small(r.reason||"—")}</td></tr>`).join("");
    const notes=d.notes.map(n=>`<li><b>${esc(n.kind)}</b> · ${esc(n.operator)} ${small(n.stamp)}<p>${esc(n.result)}</p></li>`);
    const adjustments=d.lines.filter(r=>r.next_kind&&Number(r.diff)).map(r=>
        `<li><b>${esc(r.next_kind)}</b> · ${esc(r.next_ref)} ${small(r.next_stamp)}
         <p>${esc(r.food)} / ${esc(r.lot)} · ${esc(r.next_operator||"未记录经办人")}${r.next_kind==="盘点调整"?" · 账存变动 "+esc(r.next_delta)+" "+esc(r.unit):""}</p></li>`);
    const files=!d.proof?"未开通附件查看权限":d.files.map(f=>`<a class="related" href="../api/counts/doc/${d.id}/proof/${f.id}" download>↓ ${esc(f.title)} · ${esc(f.kind)}</a>`).join("")||"暂无附件";
    return `<div class="doc-title"><strong>${esc(d.ref)}</strong>第 ${d.round} 轮 ${status(d.complete?"已完成":"已记录")}${status(d.review)}</div>
        <dl>${info("学校 / 食堂",d.title+" · "+d.canteen)}${info("仓库",d.warehouse)}
            ${info("盘点人",d.operators.join("、")||"未记录")}${info("盘点时间",d.stamp)}
            ${info("复核人",d.reviewer||"未记录")}${info("较大差异阈值",d.threshold+"%")}</dl>
        <div class="amounts"><div><span>差异行 / 总行数</span><b>${d.changed} / ${d.count}</b></div>
            <div><span>盘盈金额</span><b class="gain">${currency(d,"gain")}</b></div>
            <div><span>盘亏金额</span><b class="loss">${currency(d,"loss")}</b></div></div>
        ${d.legacy?'<p class="reason">部分记录来自旧流水，未保存的历史价格不参与估算。</p>':""}
        <section><div class="flags"><h2>盘点明细</h2><label><input id="different" type="checkbox">只看差异</label></div>
        ${table(columns,lines,"lines")}<p>账存与实盘为盘点时快照。差异为实盘减账存，状态反映后续处理情况。</p></section>
        <section><h2>复核与处理记录</h2><ul class="timeline">${notes.join("")||"暂无记录"}</ul></section>
        <section><h2>库存调整与复盘</h2><ul class="timeline">${adjustments.join("")||"暂无记录"}</ul></section>
        <section><h2>相关附件</h2><p>${files}</p></section>`;
}
function show(title){
    $(".bar b").textContent=title;
    $("article").textContent="正在读取…";$("article").scrollTop=0;
    drawer.showModal();
    return ++detailVersion;
}
async function detail(id){
    const token=show("盘点单详情");
    try{
        const d=await request("counts/doc/"+id);
        if(token!==detailVersion)return;
        $("article").innerHTML=contents(d);
        $("#different").onchange=e=>{
            for(const row of document.querySelectorAll("tr[data-diff=false]"))row.hidden=e.target.checked;
        };
    }catch(err){if(token===detailVersion)$("article").textContent=err.message;}
}
function periods(r){
    show(r.title+" · 盘点进度");
    const periods=r.period?[r.period]:r.periods;
    $("article").innerHTML=table(["周期","开始日期","截止日期","进度"],periods.map(t=>
        `<tr>${td(t.cycle)}${td(t.since)}${td(t.due)}<td>${status(t.state)}</td></tr>`).join(""))+
        (periods.length?"<p>学校确认完成后计入相应周期，未同步完整的过期周期标记为待核对。</p>":"<p>所选日期未安排盘点。</p>");
}
$("#plans").onclick=async()=>{
    const token=show("各校盘点周期");
    try{
        const rows=await request("counts/plans");
        if(token!==detailVersion)return;
        $("article").innerHTML=table(["学校","生效日期","周期","较大差异阈值"],rows.map(r=>
            `<tr>${td(r.title,r.school)}${td(r.start)}${td(r.cycle||"未设置")}${td(r.threshold?r.threshold+"%":"—")}</tr>`).join(""))+
            "<p>由插件管理员配置周期。仅统计已安排的学校和周期，未设置阈值时按 10% 标记较大差异。</p>";
    }catch(err){if(token===detailVersion)$("article").textContent=err.message;}
};
$("#close").onclick=()=>drawer.close();
drawer.onclose=()=>{detailVersion++;$("article").replaceChildren();};
$("tbody").onclick=e=>{
    const tr=e.target.closest("[data-index]");
    if(!tr||data.view!==view)return;
    const row=data.rows[tr.dataset.index];
    if(row.id)return detail(row.id);
    if(e.target.closest("[data-action=periods]")||row.period||row.count===0)return periods(row);
    drill={view,page:data.page,school:form.elements.school.value,label:row.title||row.food+" · "+row.unit};
    if(row.school)form.elements.school.value=row.school;
    else Object.assign(drill,{code:row.code,unit:row.unit});
    view="history";load();
};
$("#drill button").onclick=()=>{
    const back=drill;drill=null;view=back.view;form.elements.school.value=back.school;load(back.page);
};
$("nav").onclick=e=>{
    const tab=e.target.closest("[data-view]");if(!tab)return;
    if(drill)form.elements.school.value=drill.school;
    view=tab.dataset.view;drill=null;load();
};
form.onsubmit=e=>{e.preventDefault();load();};
form.onchange=e=>{
    if(e.target.name==="school"){
        form.elements.canteen.value=form.elements.warehouse.value="";drill=null;
    }
    if(e.target.name!=="q")load();
};
form.elements.q.oninput=()=>{
    version++;$("#export").disabled=true;$("#notice").textContent="按回车或点击查询以应用搜索条件。";
};
form.elements.q.onsearch=()=>{if(!form.elements.q.value)load();};
$("#month").onclick=()=>{month();load();};
$("#clear").onclick=()=>{form.reset();drill=null;load();};
$("#reload").onclick=()=>load(data?.page||1);
$("#prev").onclick=()=>load(data.page-1);
$("#next").onclick=()=>load(data.page+1);
$("#size").onchange=()=>load();
$("#export").onclick=async()=>{
    try{
        const blob=await request("counts/export?"+applied);
        const a=document.createElement("a");
        a.href=URL.createObjectURL(blob);a.download="辖区盘点历史明细.csv";a.click();
        setTimeout(()=>URL.revokeObjectURL(a.href),1000);
    }catch(err){$("#notice").textContent=err.message;}
};
month();load();
