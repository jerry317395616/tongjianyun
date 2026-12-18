"use strict";
const views={records:"损耗记录",schools:"学校损耗分析",foods:"食材损耗分析",alerts:"异常损耗监管"};
const badges=arr=>arr.map(status).join("")||"—";
const rateText=r=>r.rate==null?"—":r.rate+"%";
function summary(d){
    const s=d.summary;
    const cards=[
        ["涉及学校",s.schools,"M2 9l10-6 10 6M5 10v10h14V10m-16 10h18M10 20v-6h4v6"],
        ["损耗单数",s.docs,"M5 5h14v16H5zM9 3h6v4H9zM9 11h6M9 15h4"],
        ["食材种类",s.foods,"M12 21V11M4 7L12 3l8 4v10l-8 4-8-4zM4 7l8 4 8-4M8 5l8 4"],
        ["损耗总金额",s.docs?currency(s,"amount"):"—","M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0M9 8l3 4 3-4m-6 5h6m-3-1v5"],
        ["综合损耗率",rateText(s),"M5 19L19 5M6 4a3 3 0 1 0 .1 0M18 14a3 3 0 1 0 .1 0"],
        ["异常损耗单",s.alerts,"M12 3L2 21h20zM12 10v4m0 3v.1"]
    ];
    $("#metrics").innerHTML=cards.map(([name,v,path])=>`<div class="metric"><span>${name}<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="${path}"/></svg></span><b class="${String(v).length>11?"masked":""}">${val(v)}</b></div>`).join("");
    $("#coverage").classList.toggle("warn",!!s.unconfirmed);
    $("#coverage").textContent=(s.unconfirmed?`${s.unconfirmed} 校同步待核对。`:"")+
        "综合损耗率 = 损耗金额 ÷（损耗金额 + 正常耗用金额）。"+
        (s.why?"本次未计算，"+s.why+"。":"")+
        "数量与金额按筛选后的明细统计。";
}
function renderRows(d){
    const reference=["损耗单号 / 时间","学校 / 食堂","仓库","损耗原因","#明细行数","#损耗金额","审核状态","异常","操作"];
    const columns={
        records:reference,alerts:reference,
        schools:["损耗率排名","学校 / 编码","#损耗单数","#食材种类","#损耗金额","#损耗率","#异常单数","数据截至 / 同步状态","操作"],
        foods:["食材 / 编码","食材类别","损耗原因","#涉及学校","#单据数","#损耗数量","#损耗金额","操作"]
    };
    $("thead").innerHTML=headers(columns[view]);
    $("tbody").innerHTML=d.rows.map((r,i)=>{
        let cells;
        if(view==="schools"){
            cells=td(r.rank)+td(r.title,r.school)+num(r.docs)+num(r.foods)+(r.docs?price(r,"amount"):num(null))+
                `<td class="num">${rateText(r)}${r.why?small(r.why):""}</td>`+
                num(r.alerts,r.alerts?"issue":"")+td(r.asOf,r.sync);
        }else if(view==="foods"){
            cells=td(r.food,r.code)+td(r.category)+td(r.reason)+num(r.schools)+num(r.docs)+
                num(r.qty+" "+r.unit)+price(r,"amount");
        }else{
            cells=`<td>${btn(r.ref,"detail")}${small(r.stamp)}</td>`+td(r.title,r.canteen)+td(r.warehouse)+
                td(r.reasons.join("、"))+num(r.count)+price(r,"amount")+
                `<td>${status(r.review)}${r.reviewer?small(r.reviewer):""}</td><td class="flags">${badges(r.flags)}</td>`;
        }
        const canOpen=r.doc||r.docs;
        return `<tr ${canOpen?`data-index="${i}"`:'class="no-action"'}>${cells}<td>${canOpen?btn(r.doc?"详情 ›":"查看记录 ›","open"):"—"}</td></tr>`;
    }).join("");
    $(".grid").scrollTop=0;
    $("#empty").hidden=!!d.total;
    $("#empty").textContent=!d.options.schools.length?"尚未获得学校损耗查看权限":view==="alerts"?"未发现符合筛选条件的异常":"暂无符合筛选条件的损耗记录";
}
function contents(d){
    const lines=d.lines.map(r=>`<tr>${td(r.food,r.spec||r.code)}${td(r.category,r.lot)}${num(r.qty+" "+r.unit)}
        ${d.money?num(r.rate)+price(r,"amount"):""}${td(r.reason||"未填写",r.remarks||null)}
        ${td(r.method||"未记录",r.operator||null)}<td>${badges(r.flags)}</td></tr>`).join("");
    const trace=d.lines.map(r=>`<tr>${td(r.food,r.lot)}${td(r.kind,r.stamp)}${num(r.before)}${num(r.delta,"loss")}${num(r.balance)}
        ${td(r.receipt)}${td(r.issue)}${td(r.count_ref)}</tr>`).join("");
    const rules=d.lines.filter(r=>r.flags.includes("高损耗")||r.flags.includes("频繁损耗")).map(r=>{
        const tips=[];
        if(r.flags.includes("高损耗"))tips.push(`单笔损耗达到变动前批次库存的 ${esc(r.threshold)}% 阈值`);
        if(r.flags.includes("频繁损耗"))tips.push(`近 ${r.days} 天累计 ${r.times} 单，阈值 ${r.frequency} 单`);
        return `<div>${esc(r.food)}（${esc(r.lot)}）· ${tips.join("，")}</div>`;
    }).join("");
    const files=!d.proof?"未开通该校附件权限":d.files.map(f=>{
        const url=`../api/losses/doc/${d.doc}/proof/${f.id}`;
        return `<a href="${url}" download>${f.mime.startsWith("image/")?`<img alt="现场照片" src="${url}?preview=1" loading="lazy">`:""}↓ ${esc(f.title)}</a>`;
    }).join("")||"未上传附件";
    const notes=d.notes.map(n=>`<li><b>${esc(n.kind)}</b> · ${esc(n.operator)} ${small(n.stamp)}<p>${esc(n.result)}</p></li>`).join("");
    return `<div class="doc-title"><strong>${esc(d.ref)}</strong>${status(d.review)}</div>
        <dl>${info("学校 / 食堂",d.title+" · "+d.canteen)}${info("仓库",d.warehouse)}
        ${info("经办人",[...new Set(d.lines.map(r=>r.operator).filter(Boolean))].join("、")||"未记录")}
        ${info("审核人",d.reviewer||"未记录")}</dl>
        <div class="amounts"><div><span>损耗日期</span><b>${esc(d.stamp.slice(0,10))}</b></div>
        <div><span>整单明细</span><b>${d.lines.length} 行</b></div>
        <div><span>整单金额</span><b class="loss">${currency(d,"amount")}</b></div></div>
        ${d.legacy?'<p class="reason">历史流水未保存当时单价，金额待核价。</p>':""}
        <section><h2>食材损耗明细</h2>
        ${table(["食材 / 规格","类别 / 批次","#损耗数量",...(d.money?["#单价","#金额"]:[]),"原因 / 说明","处理 / 经办人","预警"],lines,"lines")}
        ${rules?`<div class="reason">${rules}</div>`:""}</section>
        <section><h2>来源单据与库存变动</h2>
        ${table(["食材 / 批次","业务 / 时间","#变动前","#变动","#结存","入库单","出库单","盘点单"],trace,"trace")}
        <p>仅显示能在同校、同批次流水中核对的关联单号。盘亏确认沿用盘点调整记录。</p></section>
        <section><h2>现场照片与附件</h2><div class="pictures">${files}</div></section>
        <section><h2>审核与处理记录</h2><ul class="timeline">${notes||"暂无记录"}</ul></section>`;
}
async function detail(id){
    const token=show("损耗单详情");
    try{
        const d=await request("losses/doc/"+id);
        if(token===detailVersion)$("article").innerHTML=contents(d);
    }catch(err){if(token===detailVersion)$("article").textContent=err.message;}
}
$("#plans").onclick=async()=>{
    const token=show("损耗预警规则");
    try{
        const {defaults,rules}=await request("losses/rules");
        if(token!==detailVersion)return;
        const rows=[...rules,{...defaults,title:"默认规则",category:"*"}];
        $("article").innerHTML=table(["学校","食材类别","生效日期","高损耗阈值","频次阈值"],rows.map(r=>
          `<tr>${td(r.title)}${td(r.category==="*"?"全部类别":r.category)}${td(r.start)}${td(r.threshold+"%")}${td(r.days+" 天内 "+r.frequency+" 单")}</tr>`).join(""))+
          "<p>高损耗按单笔损耗数量与变动前批次库存比较。频次按同校同食材的不同单据计算，包含筛选起始日前的观察期。食材类别规则优先于学校通用规则。</p>";
    }catch(err){if(token===detailVersion)$("article").textContent=err.message;}
};
function restore(){
    if(!drill)return;
    for(const [k,v] of Object.entries(drill.filters))form.elements[k].value=v;
    drill=null;
}
$("tbody").onclick=e=>{
    const tr=e.target.closest("[data-index]");
    if(!tr||data.view!==view)return;
    const row=data.rows[tr.dataset.index];
    if(row.doc)return detail(row.doc);
    const keys=row.school?["school"]:["category","reason"];
    const filters=Object.fromEntries(keys.map(k=>[k,form.elements[k].value]));
    drill={view,page:data.page,filters,label:row.title||row.food+" · "+row.unit+" · "+row.reason};
    for(const key of keys)form.elements[key].value=row[key];
    if(row.code)Object.assign(drill,{code:row.code,unit:row.unit});
    view="records";load();
};
$("#drill button").onclick=()=>{
    const back=drill;restore();view=back.view;load(back.page);
};
$("nav").onclick=e=>{
    const tab=e.target.closest("[data-view]");if(!tab)return;
    restore();view=tab.dataset.view;load();
};
form.addEventListener("change",e=>{if(["category","reason"].includes(e.target.name))drill=null;});
startJournal({views,initial:"records",path:"losses",records:"records",renderRows,summary,
    filters:{category:"类别",reason:"原因",alert:"预警"},
    units:{records:" 张损耗单",schools:" 所学校",foods:" 项食材与原因组合",alerts:" 张异常单据"},
    filename:"辖区损耗明细.csv",exportTitle:"导出符合筛选条件的所有明细，异常视图仅导出异常行"});
