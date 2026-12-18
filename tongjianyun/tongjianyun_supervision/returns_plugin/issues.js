"use strict";

const views={records:"出库单记录",schools:"学校出库分析",foods:"食材出库分析",alerts:"异常出库监管"};
const quantities=totals=>Object.entries(totals).map(([unit,qty])=>qty+" "+unit).join(" · ");
const names=items=>items.join("、")||"—";
const badges=flags=>flags.map(status).join("")||"—";
const group=$("#grouping select");

function summary(d){
    const s=d.summary;
    const cards=[
        ["涉及学校",s.schools,"M2 9l10-6 10 6M5 10v10h14V10m-16 10h18M10 20v-6h4v6"],
        ["出库单数",s.docs,"M5 5h14v16H5zM9 3h6v4H9zM9 11h6M9 15h4"],
        ["出库食材种类",s.foods,"M12 21V11M4 7L12 3l8 4v10l-8 4-8-4zM4 7l8 4 8-4M8 5l8 4"],
        ["出库总金额",s.docs?currency(s,"amount"):"—","M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0M9 8l3 4 3-4m-6 5h6m-3-1v5"],
        ["领料出库金额",s.docs?currency(s.requisition,"amount"):"—","M2 6h14v4M2 6v15h14v-4M7 13h15m-5-5 5 5-5 5"],
        ["异常出库单",s.alerts,"M12 3L2 21h20zM12 10v4m0 3v.1"]
    ];
    $("#metrics").innerHTML=cards.map(([name,v,path])=>`<div class="metric"><span>${name}<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="${path}"/></svg></span><b class="${String(v).length>11?"masked":""}">${val(v)}</b></div>`).join("");
    $("#coverage").classList.toggle("warn",!!s.unconfirmed);
    $("#coverage").textContent=(s.unconfirmed?s.unconfirmed+" 校同步待核对。":"")+"按已同步的出库流水统计。金额按出库时的单价计算，领料出库金额已包含在总额中。"+
        (view==="alerts"?"异常列表仅统计命中行，详情展示整单。":"");
}

function chart(points,key,compact=false){
    const w=compact?112:740,h=compact?30:176,pad=compact?4:22;
    const first=Date.parse(points[0].day), last=Date.parse(points.at(-1).day);
    const values=points.map(p=>Number(key==="docs"||key==="amount"?p[key]:p.quantities[key]||0));
    const top=values.reduce((m,v)=>Math.max(m,v),0)||1;
    const coords=points.map((p,i)=>[
        last===first?w/2:pad+(Date.parse(p.day)-first)/(last-first)*(w-2*pad),
        h-pad-values[i]/top*(h-2*pad)
    ]);
    const width=Math.min(32,Math.max(2,(w-pad*2)/Math.max(points.length,(last-first)/86400000+1)*.65));
    const marks=coords.map(([x,y],i)=>`<rect x="${x-width/2}" y="${y}" width="${width}" height="${Math.max(1,h-pad-y)}" rx="2" fill="#27815d"><title>${points[i].day} · ${values[i]}</title></rect>`).join("");
    const labels=compact?"":`<text x="${pad}" y="14" font-size="12" fill="#456354">最高 ${top}</text>
        <text x="${pad}" y="171" font-size="12">${points[0].day}</text>
        <text x="${w-pad}" y="171" font-size="12" text-anchor="end">${points.at(-1).day}</text>`;
    return `<svg class="${compact?"spark":"trend-graph"}" role="img" aria-label="每日出库趋势" viewBox="0 0 ${w} ${h}">
        <path d="M0 ${h-pad}H${w}" stroke="#c9ddd2"/>${marks}${labels}</svg>`;
}

function renderRows(d){
    $("#grouping").hidden=view!=="foods";
    const recordCols=["出库单号 / 时间","学校 / 食堂","仓库","出库类型 / 用途","领用人","#行数","#出库金额","审核状态","异常","操作"];
    const columns={
        records:recordCols,alerts:recordCols,
        schools:["学校 / 编码","#单据数","#食材种类","#出库数量","#出库金额","每日出库单数","#异常单数","数据截至 / 同步状态","操作"],
        foods:["食材"+group.value,"分组说明","#涉及学校","#出库单数","#出库数量","#出库金额","#异常单数","操作"]
    };
    $("thead").innerHTML=headers(columns[view]);
    $("tbody").innerHTML=d.rows.map((r,i)=>{
        let row;
        if(view==="schools"){
            if(!r.docs)return `<tr class="no-action">${td(r.title,r.school)}<td colspan="6">暂无匹配的出库记录</td>${td(r.asOf,r.sync)}<td>—</td></tr>`;
            row=td(r.title,r.school)+num(r.docs)+num(r.foods)+num(quantities(r.quantities),"wrap")+price(r,"amount")+
                `<td>${chart(r.trend,"docs",true)}</td>`+num(r.alerts,r.alerts?"issue":"")+td(r.asOf,r.sync)+
                `<td>${btn("趋势","trend")}${btn("单据 ›","list")}</td>`;
        }else if(view==="foods"){
            const namesByGroup={品种:[r.food,r.code],类别:[r.category,"同类别、同单位"],批次:[r.lot,r.title+" · "+r.warehouse],用途:[r.purpose||"未填写","同用途、同单位"]};
            const [title,desc]=namesByGroup[group.value];
            row=td(title,group.value==="批次"?r.food:null)+td(desc,group.value==="批次"?r.canteen:null)+num(r.schools)+
                num(r.docs)+num(r.qty+" "+r.unit)+price(r,"amount")+num(r.alerts,r.alerts?"issue":"")+
                `<td>${btn("查看单据 ›","list")}</td>`;
        }else{
            row=`<td>${btn(r.ref,"detail")}${small(r.stamp)}</td>`+td(r.title,r.canteen)+td(r.warehouse)+
                td(r.kind,names(r.purposes))+td(names(r.recipients))+num(r.count)+price(r,"amount")+
                `<td>${status(r.review||"未见审核记录")}${r.reviewer?small(r.reviewer):""}</td>
                <td class="issue-flags">${badges(r.flags)}</td><td>${btn("详情 ›","detail")}</td>`;
        }
        return `<tr data-index="${i}">${row}</tr>`;
    }).join("");
    $(".grid").scrollTop=0;
    $("#empty").hidden=!!d.total;
    $("#empty").textContent=!d.options.schools.length?"尚未获得学校出库单查看权限":view==="alerts"?"该范围暂无已识别的出库异常":"该范围暂无出库记录";
}

function trend(r){
    show(r.title+" · 出库趋势");
    const keys=["docs",...(r.money&&r.amount!==null?["amount"]:[]),...Object.keys(r.quantities)];
    const labels=["出库单数",...(r.money&&r.amount!==null?["出库金额（元）"]:[]),...Object.keys(r.quantities).map(u=>"出库数量（"+u+"）")];
    const body=r.trend.slice().reverse().map(p=>`<tr>${td(p.day)}${num(p.docs)}${num(quantities(p.quantities),"wrap")}${price(p,"amount")}</tr>`).join("");
    $("article").innerHTML=`<div class="amounts"><div><span>出库单数</span><b>${r.docs}</b></div>
        <div><span>出库数量</span><b>${esc(quantities(r.quantities))}</b></div><div><span>出库金额</span><b>${currency(r,"amount")}</b></div></div>
        <div class="trend-switch"><h2>每日出库趋势</h2><select aria-label="趋势指标">${labels.map((v,i)=>`<option value="${i}">${esc(v)}</option>`).join("")}</select></div>
        <div id="chart"></div><p class="intro">只展示所选范围内有匹配出库记录的日期。缺少记录的日期不推断为零。</p>
        ${table(["出库日期","#出库单数","#出库数量","#出库金额"],body)}`;
    const choice=$(".trend-switch select");
    const update=()=>{$("#chart").innerHTML=chart(r.trend,keys[Number(choice.value)]);};
    choice.onchange=update;update();
}

function contents(d){
    const lines=d.lines.map(r=>`<tr>${td(r.food,r.spec||r.code)}${td(r.category,r.lot)}${td(r.expiry)}
        ${num(r.qty+" "+r.unit)}${d.money?num(r.rate)+price(r,"amount"):""}${td(r.purpose||"未填写",r.recipient||null)}
        <td>${badges(r.flags)}</td></tr>`).join("");
    const trace=d.lines.map(r=>`<tr>${td(r.food,r.lot)}${td(r.operator||"未记录",r.stamp)}
        ${num(r.before)}${num(r.delta,"loss")}${num(r.balance)}${td(r.receipt,r.received)}${num(r.received_qty)}</tr>`).join("");
    const planned=d.lines.map(r=>`<tr>${td(r.food,r.lot)}${td(r.menu||"未提供")}${td(r.service_day||"—",r.meal||null)}
        ${num(r.planned)}${num(r.issued)}${num(r.variance,Number(r.variance)>0?"issue":"")}${td(r.unit)}</tr>`).join("");
    const files=!d.proof?"未开通该校附件权限":d.files.map(f=>{
        const url=`../api/issues/doc/${d.doc}/proof/${f.id}`;
        return `<a href="${url}" download>${f.mime.startsWith("image/")?`<img alt="出库凭证" src="${url}?preview=1" loading="lazy">`:""}↓ ${esc(f.title)}</a>`;
    }).join("")||"未上传附件";
    const notes=d.notes.map(n=>`<li><b>${esc(n.kind)}</b> · ${esc(n.operator)} ${small(n.stamp)}<p>${esc(n.result)}</p></li>`).join("");
    return `<div class="doc-title"><strong>${esc(d.ref)}</strong>${status(d.kind)}${status(d.review||"未见审核记录")}</div>
        <dl>${info("学校 / 食堂",d.title+" · "+d.canteen)}${info("仓库",d.warehouse)}${info("出库日期",d.day)}
        ${info("经办人",names(d.operators))}${info("领用人",names(d.recipients))}${info("审核人",d.reviewer||"未记录")}</dl>
        <div class="amounts"><div><span>领用用途</span><b>${esc(names(d.purposes))}</b></div><div><span>整单数量</span><b>${esc(quantities(d.quantities))}</b></div>
        <div><span>整单金额</span><b>${currency(d,"amount")}</b></div></div>
        ${d.legacy?'<p class="intro">包含历史流水，未留存的价格和用途按缺失显示。</p>':""}
        <section><h2>出库明细 · ${d.count} 行</h2>
        ${table(["食材 / 规格","类别 / 批次","到期日","#出库数量",...(d.money?["#单价","#金额"]:[]),"用途 / 领用人","异常"],lines,"lines")}</section>
        ${d.kind==="领料出库"||d.lines.some(r=>r.menu||r.service_day||r.meal)?`<section><h2>食谱计划与实际领用</h2>
        ${table(["食材 / 批次","周食谱","供餐日 / 餐次","#计划","#累计领用","#差异","单位"],planned,"lines")}
        <p>按同校、同食堂、同版食谱、同日同餐次及食材单位，统计截至每行的累计领用。差异为累计领用减计划量，未提供计划时不计算。</p></section>`:""}
        <section><h2>关联入库与库存变化</h2>
        ${table(["食材 / 批次","经办人 / 时间","#出库前","#变动","#结存","入库单 / 时间","#入库数量"],trace,"trace")}</section>
        <section><h2>出库凭证</h2><div class="pictures">${files}</div></section>
        <section><h2>审核与领用记录</h2><ul class="timeline">${notes||"暂无记录"}</ul></section>`;
}
async function detail(id){
    const token=show("出库单详情");
    try{
        const d=await request("issues/doc/"+id);
        if(token===detailVersion)$("article").innerHTML=contents(d);
    }catch(err){if(token===detailVersion)$("article").textContent=err.message;}
}

$("#plans").onclick=()=>{
    show("统计说明");
    $("article").innerHTML=`<h2>出库范围</h2><p class="intro">领料、调拨、损耗、采购退货和其他出库各计一次。普通耗用、调入、未确认的盘点差异均不计入出库。未能识别类型的普通出库归为其他出库。</p>
        <h2>数量与金额</h2><p class="intro">数量按计量单位分别汇总。行金额按出库时单价乘数量计算，逐行四舍五入后合计。缺少当时单价时显示待核价。</p>
        <h2>异常判定</h2><p class="intro">累计领用超过同餐计划量、出库日期晚于到期日、出库后结存为负数、用途缺失或审核退回均提示核对。过期标记也覆盖报损或退货，请结合实际用途判断。</p>
        <h2>查询与导出</h2><p class="intro">全部日期使用清空筛选。汇总和导出按匹配明细计，异常视图只导出异常行，详情展示整单。审核及凭证来自学校报送。</p>`;
};
function restore(){
    if(!drill)return;
    for(const [name,value] of Object.entries(drill.prev))form.elements[name].value=value;
    drill=null;
}
$("tbody").onclick=e=>{
    const tr=e.target.closest("[data-index]");
    if(!tr||data.view!==view)return;
    const r=data.rows[tr.dataset.index];
    if(r.doc)return detail(r.doc);
    if(view==="schools"&&!e.target.closest("[data-action=list]"))return trend(r);
    const prev={},params={};
    for(const name of ["school","canteen","warehouse","purpose","category","code","food","unit","lot"]){
        if(r[name]===undefined)continue;
        if(form.elements[name]){
            prev[name]=form.elements[name].value;
            form.elements[name].value=r[name];
        }else params[name]=r[name];
    }
    if(r.purpose==="")params.no_purpose="1";
    drill={view,page:data.page,prev,params,label:[r.title,r.food,r.category,r.lot,r.purpose,r.unit].filter(Boolean).join(" · ")};
    view="records";load();
};
$("#drill button").onclick=()=>{
    const back=drill;restore();view=back.view;load(back.page);
};
$("nav").onclick=e=>{
    const tab=e.target.closest("[data-view]");if(!tab)return;
    restore();view=tab.dataset.view;load();
};
group.onchange=()=>load();
form.addEventListener("change",e=>{if(drill&&Object.hasOwn(drill.prev,e.target.name))drill=null;});
startJournal({views,initial:"records",path:"issues",records:"records",renderRows,summary,
    filters:{category:"类别",kind:"类型",alert:"异常",purpose:"用途",meal:"餐次"},
    units:{records:" 张出库单",schools:" 所学校",foods:" 项汇总",alerts:" 张异常单据"},
    filename:"辖区出库明细.csv",exportTitle:"导出匹配的出库明细，异常视图仅导出异常行"});
