(()=>{
    "use strict";
    // {% include "tongjianyun/tongjianyun_supervision/finance_ui.js" %}
    const ui=typeof tjyFinanceUI==="function"?tjyFinanceUI():require("../../finance_ui.js")();
    const {money,percent,share,period,esc,small,tag,btn,sel,table,empty,cash,schoolTitle,schoolLink,flags,coverageText,blankHint,chart,mount}=ui;
    const route="regional-expenses",api="tongjianyun.tongjianyun_supervision.regional_expenses.";
    const tabs=["支出明细","学校支出分析","支出分类分析","支出趋势分析","异常支出监管"];
    const ledgerStages=[["orders","采购订单"],["checks","食材验收"],["receipts","采购入库"],["statements","供应商对账"],["invoices","采购发票"],["payments","供应商收付款"],["requests","资金申请"],["journals","会计凭证"]];
    const rankings=schools=>schools.slice().sort((a,b)=>(a.expense==null)-(b.expense==null)||Number(b.expense)-Number(a.expense)||a.title.localeCompare(b.title,"zh-CN"));
    function indicators(s,reported){
        return [["支出总额",money(s.expense),"费用科目净借方"],["实际付款",money(s.paid),"账面付款，未扣退款"],
            ["食材采购支出",money(s.food),"计入费用的食材"],["其他费用支出",money(s.other),"其余费用，含混合项"],
            ["待付款金额",money(s.open),"本期发票当前余额"],["异常支出",reported?s.issues+" 笔":"—","每笔记录只计一次"]];
    }
    if(typeof module!=="undefined"&&module.exports)module.exports={rankings,indicators};
    if(typeof frappe==="undefined")return;

    function kpis(d){
        const s=d.summary,issues=d.by_school.filter(r=>r.issues_text.length);
        const reported=d.by_school.some(r=>r.reported);
        const cards=indicators(s,reported).map(([name,val,hint],i)=>{
            const button=i===5&&d.detailed;
            const inner=`<span>${name}${button?" ›":""}</span><b title="${esc(val)}">${esc(val)}</b>${small(hint)}`;
            return `<article>${button?`<button type="button" data-action="issues" class="ex-issues">${inner}</button>`:inner}</article>`;
        }).join("");
        const warning=issues.length===1?issues[0].title+" · "+issues[0].issues_text[0]:`${issues.length} 所学校需核对数据`;
        return `<div class="rf-cards ex-cards">${cards}</div><div class="rf-summary">
            <span>${esc(coverageText(d))}</span><span>发票应付 ${cash(s.billed)}</span><span>收回退款 ${cash(s.returned)}</span>
            <span>净付款 ${cash(s.net)}</span><span>支出环比 ${percent(s.previous_rate)}</span><span>同比 ${percent(s.year_ago_rate)}</span>
            ${issues.length?btn("coverage",warning+" ›","","rf-warning"):""}</div>`;
    }
    function schoolsTable(d){
        if(!d.by_school.length)return empty("暂无可查看的学校","请核对学校档案和支出汇总授权。");
        return table(["排名","学校","支出总额","支出占比","在册生人均支出","实际付款","当前待付","异常笔数","数据说明"],
            rankings(d.by_school).map((s,i)=>[s.expense==null?"—":i+1,schoolLink(s),cash(s.expense),share(s.expense,d.summary.expense),
                cash(s.per_student),cash(s.paid),cash(s.open),s.reported?s.issues:"—",
                s.issues_text.length?btn("coverage",s.issues_text[0],s.id,"rf-warning"):tag("有数据","green")]));
    }
    function categories(d){
        return table(["支出分类","会计支出","支出占比","发票应付","实际付款","收回退款","当前待付","异常笔数"],
            d.categories.map(c=>[d.detailed?btn("category",c.title,c.title,"link"):esc(c.title),cash(c.expense),share(c.expense,d.summary.expense),
                cash(c.billed),cash(c.paid),cash(c.returned),cash(c.open),c.issues||"—"]));
    }
    function trends(d){
        return chart(d,"expense","paid","支出","实际付款")+
            table([d.filters.grain==="week"?"周一所在日（仅计筛选期）":"期间","会计支出","发票应付","实际付款","收回退款","净付款"],
                d.timeline.map(r=>[esc(r.period),cash(r.expense),cash(r.billed),cash(r.paid),cash(r.returned),cash(r.net)]));
    }
    function listTools(d,tab){
        const q=d.filters;
        return `<div class="rp-filters"><input type="search" name="search" value="${esc(q.search)}" aria-label="搜索支出" placeholder="查找供应商、单号、食堂或成本中心">
            ${sel("category","支出分类",q.category,[["","全部分类"],...d.categories.map(c=>c.title)])}
            ${sel("exception","异常类型",q.exception,[...(tab===0?[["","全部状态"]]:[]),"全部异常",...d.flags])}
            ${btn("apply","筛选")}${btn("clear","清除","","link")}
            <small>可查 ${d.detailed} / ${d.by_school.length} 所学校明细 · 筛选仅影响明细和明细导出</small></div>`;
    }
    function records(d){
        if(!d.records.length){
            const missing=d.by_school.every(s=>!s.reported)&&d.by_school.some(s=>s.issues_text.some(t=>t.includes("成本中心")||t.includes("财务政策")));
            return missing?empty("暂缺可核算的食堂成本中心",blankHint):empty(d.filters.exception?"未见匹配的异常记录":"未找到匹配的支出记录","请核对日期、学校、数据覆盖和筛选条件。");
        }
        return table(["记账日 / 学校","单号 / 食堂","供应商 / 分类","单据状态","会计支出","实际付款","当前待付","核对结果"],
            d.records.map(r=>[esc(r.date)+small(schoolTitle(d,r.company)),
                btn("detail",r.number,r.key,"link")+small(r.canteen),esc(r.supplier||"—")+small(r.category),esc(r.document)+small(status(r)),
                cash(r.expense),cash(r.paid)+(r.returned!=null?small("退款 "+money(r.returned)):""),cash(r.open),flags(r)]));
    }
    function status(r){
        if(r.billed!=null)return r.open==null?"余额待核对":Number(r.open)===0?"已结清":Number(r.billed)>Number(r.open)?"部分结清":"待付款";
        if(r.paid!=null||r.returned!=null)return r.mode||"已记账";
        return r.expense!=null?"已记账":"待核对";
    }
    function detail(d,r){
        const fields=[["学校",schoolTitle(d,r.company)],["食堂",r.canteen],["成本中心",r.center],["供应商",r.supplier],
            ["分类",r.category],["记账日期",r.date],["会计支出",money(r.expense)],["发票应付",money(r.billed)],["当前待付",money(r.open)],
            ["实际付款",money(r.paid)],["收回退款",money(r.returned)],["付款方式",r.mode],["到期日",r.due],["银行勾兑日",r.cleared]];
        const stages=ledgerStages.filter(([k])=>r.chain[k]?.length);
        const flow=stages.map(([key,title])=>`<div class="ex-step"><b>${title}</b><div>${r.chain[key].map(n=>tag(n,n===r.number?"green":"")).join(" ")}</div></div>`).join("");
        const proof=r.proof?(r.gl.length?`<div class="rp-box">${table(["科目","借方","贷方"],r.gl.map(l=>[esc(l.account),cash(l.debit),cash(l.credit)]))}</div>`:small("未见可归属的分录")):small("该校未授权支出凭证核对。");
        return `<h3>${esc(r.number)}</h3><div class="rp-row">${tag(r.document,"blue")} ${tag(status(r))} ${flags(r)}</div>
            <div class="rp-fields">${fields.map(([key,value])=>`<div>${small(key)}<b>${esc(value||"—")}</b></div>`).join("")}</div>
            <h4>业务追溯 <span>只列可核实的关联单据</span></h4>
            ${flow||small("没有其他可见关联单据")}
            <h4>凭证分录 <span>本成本中心 · ${esc(d.filters.currency)}</span></h4>${proof}
            <div class="rp-note">费用和付款分别按记账日期统计，发票余额为当前值。追溯范围受所选期间和成本中心限制，不展示银行账号、流水号及原始附件。</div>`;
    }
    function explain(d){
        return `<h4>支出总额</h4><p>按有效食堂成本中心，合计费用科目的借方减贷方。采购入库形成库存时不直接计作费用。多份政策引用同一中心，分录只计算一次。</p>
            <h4>实际付款与退款</h4><p>依据可归属的现金和银行分录，核对供应商收付款单、直接付现的采购发票和金额相符的费用凭证。实际付款包含未勾兑的账面付款，净付款扣除已收回的退款。多个中心间无法可靠拆分的整笔款项不计入。</p>
            <h4>发票与待付</h4><p>发票应付取本期已提交的非退回采购发票本位币金额。待付仅统计这些发票当前未结余额，不代表所有历年欠款。无法核准币种时不推算。</p>
            <h4>支出分类</h4><p>优先核对食材验收和对账关系，结合费用科目名称识别食材、水电燃气、人工和设备支出。其他费用支出包含其余费用和混合类别。付款按关联发票分类。</p>
            <h4>比较与覆盖</h4><p>人均支出按期末可核实的在册学生数计算，最晚取今天。缺少人数或统计范围不全时不展示人均值。环比期间为 ${esc(d.comparison_dates[0].join(" 至 "))}，同比期间为 ${esc(d.comparison_dates[1].join(" 至 "))}，比较基数缺失或非正时不计算增幅。</p>
            <h4>异常核对</h4><p>同校同账户、相同流水号和付款金额的多笔付款提示疑似重复。疑似超付、逾期、缺少分录等仅供复核，不自动改账。“—”表示缺少可核实数据或该指标不适用。</p>`;
    }
    mount({route,api,spending:true,tabs,records,schoolsTable,categories,trends,listTools,kpis,detail,explain});
})();
