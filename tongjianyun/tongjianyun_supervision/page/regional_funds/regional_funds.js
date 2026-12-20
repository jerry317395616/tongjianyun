(()=>{
    "use strict";
    // {% include "tongjianyun/tongjianyun_supervision/finance_ui.js" %}
    const ui=typeof tjyFinanceUI==="function"?tjyFinanceUI():require("../../finance_ui.js")();
    const {money,percent,share,period,esc,small,tag,btn,sel,table,empty,cash,schoolTitle,schoolLink,flags,coverageText,blankHint,chart,mount}=ui;
    const route="regional-funds", api="tongjianyun.tongjianyun_supervision.regional_funds.";
    const tabs=["收入明细","学校收入分析","收入分类分析","收入趋势分析","异常收入监管"];
    const overview=["学校收支","收支趋势","数据核对"];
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
    function trends(d,income){
        const other=income?"received":"expense",label=income?"实际到账":"费用总额";
        return chart(d,"income",other,"收入",label)+
            table([d.filters.grain==="week"?"周一所在日（仅计筛选期）":"期间","收入总额",label,income?"退款":"收支差额","净到账"],
                d.timeline.map(r=>[esc(r.period),cash(r.income),cash(r[other]),cash(income?r.refund:r.balance),cash(r.net)]));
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
    mount({route,api,tabs,overview,records,schoolsTable,categories,trends,listTools,kpis,detail,explain});
})();
