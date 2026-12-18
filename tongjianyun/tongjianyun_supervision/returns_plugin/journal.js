"use strict";
const $=s=>document.querySelector(s);
const form=$("#filters"), login=$("#login"), drawer=$("dialog");
let config;
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const val=v=>esc(v??"—");
const small=v=>`<small>${val(v)}</small>`;
const td=(v,sub)=>`<td>${val(v)}${sub==null?"":small(sub)}</td>`;
const num=(v,css="")=>`<td class="num ${css}">${val(v)}</td>`;
const btn=(v,action)=>`<button class="link" data-action="${action}">${esc(v)}</button>`;
const currency=(r,key)=>!r.money?"未授权":r[key]==null?"待核价":"¥ "+r[key].replace(/\B(?=(\d{3})+\.)/g,",");
const price=(r,k)=>num(currency(r,k),!r.money||r[k]==null?"missing":Number(r[k])?k:"");
const status=t=>{
    const css=["已完成","已同步","已调整","已处理","复核通过","相符","审核通过"].includes(t)?"good":
        ["已逾期","退回复核","待补传","退回补充","高损耗","频繁损耗"].includes(t)?"red":["未复核","未安排","已记录"].includes(t)?"":"amber";
    return `<span class="tag ${css}">${esc(t)}</span>`;
};
const headers=cols=>"<tr>"+cols.map(s=>s.startsWith("#")?`<th class="num">${s.slice(1)}</th>`:`<th>${s}</th>`).join("")+"</tr>";
const table=(cols,body,css="")=>`<div class="table-wrap"><table class="${css}"><thead>${headers(cols)}</thead><tbody>${body}</tbody></table></div>`;
let data,applied,drill=null,view=null,version=0,detailVersion=0;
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
    view=config.initial;data=applied=drill=null;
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
    for(const [key,title] of Object.entries({school:"学校",canteen:"食堂",warehouse:"仓库",...config.filters})){
        const el=form.elements[key];
        const rows=key==="school"?opts.schools.map(s=>[s.school,s.title+" · "+s.school]):opts[key].map(s=>[s,s]);
        el.replaceChildren(new Option("全部"+title,""),...rows.map(([k,label])=>new Option(label,k)));
        el.value=params.get(key)||"";
        if(el.selectedIndex<0)el.value="";
    }
}
async function load(page=1){
    const token=++version;
    const params=new URLSearchParams(new FormData(form));
    params.set("view",view);params.set("size",$("#size").value);params.set("page",page);
    if(drill?.code){params.set("code",drill.code);params.set("unit",drill.unit);}
    if(drill?.params)for(const [key,value] of Object.entries(drill.params))params.set(key,value);
    $("#export").disabled=true;
    try{
        const d=await request(config.path+"/list?"+params);
        if(token!==version)return;
        data=d;applied=params;populate(d.options,params);
        $("#loading").hidden=login.hidden=true;
        $("main").hidden=$("#logout").hidden=$("#returns").hidden=false;
        $("#user").textContent=d.login;
        $("#scope").textContent="已授权 "+d.options.schools.length+" 所学校";
        config.summary(d);
        $("nav").innerHTML=Object.keys(config.views).map(v=>`<button data-view="${v}" aria-pressed="${view===v}" class="${view===v?"active":""}">${config.views[v]}<small>${d.counts[v]}</small></button>`).join("");
        $("#drill").hidden=!drill;$("#drill span").textContent=drill?.label||"";
        config.renderRows(d);
        $("#total").textContent="共 "+d.total+config.units[view];
        $("#page").textContent=`${d.page} / ${Math.max(1,Math.ceil(d.total/d.size))}`;
        $("#prev").disabled=d.page<=1;$("#next").disabled=d.page*d.size>=d.total;
        $("#export").disabled=!d.exportable;
        $("#export").title=config.exportTitle;
        $("#notice").textContent=!d.counts[config.records]||!d.total?"":!d.exportable?"部分学校未授权导出，请按学校筛选。":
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
function show(title){
    $(".bar b").textContent=title;
    $("article").textContent="正在读取…";$("article").scrollTop=0;
    drawer.showModal();
    return ++detailVersion;
}
$("#close").onclick=()=>drawer.close();
drawer.onclose=()=>{detailVersion++;$("article").replaceChildren();};
form.onsubmit=e=>{e.preventDefault();load();};
form.onchange=e=>{
    if(e.target.name==="school"){
        form.elements.canteen.value=form.elements.warehouse.value="";drill=null;
        if(form.elements.category)form.elements.category.value="";
        if(form.elements.meal)form.elements.meal.value="";
        if(form.elements.purpose)form.elements.purpose.value="";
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
        const blob=await request(config.path+"/export?"+applied);
        const a=document.createElement("a");
        a.href=URL.createObjectURL(blob);a.download=config.filename;a.click();
        setTimeout(()=>URL.revokeObjectURL(a.href),1000);
    }catch(err){$("#notice").textContent=err.message;}
};

function startJournal(options){
    config=options;
    view=config.initial;
    month();load();
}
