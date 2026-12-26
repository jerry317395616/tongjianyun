(()=>{
    "use strict";
    // {% include "tongjianyun/tongjianyun_supervision/finance_ui.js" %}
    const ui=typeof tjyFinanceUI==="function"?tjyFinanceUI():require("../../finance_ui.js")();
    const {period,filters,esc,btn,small,tag,money,cash,share,table,empty,sel,saveCsv}=ui;
    const route="regional-meal-balance",api="tongjianyun.tongjianyun_supervision.regional_meal_balance.";
    const tabs=["学校收支平衡","经费结构分析","生均经费分析","收支趋势分析","异常经费监管"];
    const fields=[["opening","期初结余"],["income","本期收入"],["expense","本期费用"],["balance","本期结余"],["closing","期末结余"],["rate","结余率"]];
    const pct=v=>v==null?"—":Number(v).toFixed(2)+"%";
    const rank=(rows,key)=>rows.slice().sort((a,b)=>(a[key]==null)-(b[key]==null)||Number(b[key])-Number(a[key])||a.title.localeCompare(b.title,"zh-CN"));
    const issues=r=>[...r.flags,...r.issues_text];
    const amount=(r,k)=>k==="rate"?pct(r.rate):money(r[k]);
    const missingSide=r=>(r.income==null)===(r.expense==null)?"":r.income==null?"收入待核对":"费用待核对";
    const status=r=>missingSide(r)?tag(missingSide(r),"amber"):r.flags.length?tag(r.flags[0],"red"):r.issues_text.length?tag("待核对","amber"):tag("已核算","green");
    const label=r=>btn("detail",r.title,r.id,"link");
    const displayRows=(rows,state,search)=>rows.filter(r=>(!state||(state==="gap"?r.issues_text.length:state==="flag"?r.flags.length:r.balance<0))&&
        (!search||[r.title,...issues(r)].join(" ").toLowerCase().includes(search.trim().toLowerCase())));
    if(typeof module!=="undefined"&&module.exports)module.exports={amount,rank,displayRows,missingSide};
    if(typeof frappe==="undefined")return;

    function cards(d){
        const s=d.summary,notes=["按已复核依据接续","总账收入类科目","总账费用类科目","本期收入减费用","期初加本期结余","本期结余 ÷ 收入"];
        return `<div class="rf-cards mb-cards">${fields.map(([k,t],i)=>`<article><span>${t}</span><b class="${s[k]<0?"mb-negative":""}" title="${amount(s,k)}">${amount(s,k)}</b>${small(notes[i])}</article>`).join("")}</div>
            <div class="rf-summary"><span>已核算 ${s.covered} / ${d.by_school.length} 所</span><span>账面差额为负 ${s.deficit} 所</span>
            ${btn("focus",`预警 ${s.alerts} 所`,"flag",s.alerts?"rf-warning":"link")}
            ${btn("focus",`待核对 ${s.missing} 所`,"gap",s.missing?"rf-warning":"link")}
            <small>${d.by_school.some(missingSide)?"有学校仅录入收入或费用，差额待核对。":""}仅汇总可核算学校，期初与期末合计须全部可核实。</small></div>`;
    }
    function schoolTable(rows,sort){
        if(!rows.length)return empty("没有匹配的学校","请核对学校授权和筛选条件。");
        return table(["排名","学校",...fields.map(f=>f[1]),"核对状态","操作"],rank(rows,sort).map((r,i)=>[
            r[sort]==null?"—":i+1,label(r),...fields.map(([k])=>k==="rate"?pct(r.rate):cash(r[k])),
            status(r)+(r.pending?small(`${r.pending} 条依据待复核`):""),btn("detail","查看 ›",r.id,"link")]));
    }
    function structure(d){
        if(!d.structure.length)return empty("暂无经费结构","请先核对成本中心与本期收入、费用分录。");
        const totals=d.summary||d;
        return table(["项目","分类","本期金额","同类占比"],d.structure.map(row=>[
            row.kind==="income"?tag("收入","green"):tag("费用","blue"),esc(row.title),
            cash(row.amount),share(row.amount,totals[row.kind])]));
    }
    function students(rows){
        return table(["学校","实际就餐学生数","生均收入","生均费用","生均结余","核对状态"],
            rank(rows,"per_balance").map(r=>[label(r),r.people||"—",cash(r.per_income),cash(r.per_expense),cash(r.per_balance),
                !r.people?tag("人数待核实","amber"):status(r)]));
    }
    function monthly(d,compact=false){
        if(!d.timeline.length)return empty("暂无月度收支","缺少可核算的分录时不推算结余。");
        const rows=d.timeline, series=[["income","#16845f"],["expense","#d58628"],["closing","#477bb8"]];
        const values=rows.flatMap(r=>series.map(([k])=>r[k])).filter(v=>v!=null).map(Number);
        const hi=Math.max(0,...values),lo=Math.min(0,...values),point=(i,v)=>[rows.length>1?12+850*i/(rows.length-1):436,10+110*(hi-v)/(hi-lo||1)];
        const graph=series.map(([key,color])=>rows.map((row,i)=>{
            if(row[key]==null)return "";
            const [x,y]=point(i,row[key]),prev=i&&rows[i-1][key]!=null?point(i-1,rows[i-1][key]):null;
            return (prev?`<line x1="${prev[0]}" y1="${prev[1]}" x2="${x}" y2="${y}" stroke="${color}" stroke-width="2"/>`:"")+`<circle cx="${x}" cy="${y}" r="4" fill="${color}"><title>${esc(row.period)} ${money(row[key])}</title></circle>`;
        }).join("")).join("");
        return (!compact&&rows.length>1?`<div class="rf-trend"><div class="rp-row">${tag("收入","green")}${tag("费用","amber")}${tag("累计结余","blue")}${small("首尾月份仅计所选日期")}</div>
            <svg viewBox="0 0 880 130" role="img" aria-label="收支及累计结余趋势，数值见下表"><path d="M0 10H880M0 65H880M0 120H880" stroke="#e5ede8"/>${graph}</svg>
            <div>${esc(rows[0].period)}<span>${esc(rows.at(-1).period)}</span></div></div>`:"")+
            table(["月份","确认收入","确认费用","本期结余","累计结余","结余率"],rows.map(r=>[esc(r.period),cash(r.income),cash(r.expense),cash(r.balance),cash(r.closing),pct(r.rate)]));
    }
    function problems(rows){
        const matches=rows.filter(r=>issues(r).length);
        return matches.length?table(["学校","预警","资料完整性","操作"],matches.map(r=>[label(r),
            r.flags.map(x=>tag(x,"red")).join(" ")||"—",r.issues_text.map(esc).join("<br>")||"—",btn("detail","查看依据",r.id,"link")])):
            empty("未见匹配的异常或缺项","可调整学校范围或时间后重新查询。");
    }
    function guide(){
        return `<h4>核算范围</h4><p>取有效食堂成本中心的已过账收入与费用，剔除取消、开账和期末结转分录。同一成本中心按日期去重。仓储资金及现金收付仅供对照。未配置、政策未覆盖全期或缺少损益分录的学校不参加合计或排名。</p>
            <h4>结余与比例</h4><p>本期结余为确认收入减确认费用。只有一侧入账时显示账面差额并提示核对。收入非正时不算结余率。期初取最近已复核依据加至所选期间前的账面收支差额，期间政策缺失则不接续。期末为期初加本期结余。</p>
            <h4>生均经费</h4><p>分母为同校、同一查询期间已核实的实际就餐学生去重人数。同一名学生参加多餐只计一次。待复核记录不参与计算，重新复核后按最新有效记录展示。</p>
            <h4>预警规则</h4><p>默认提示本期赤字和截至期末连续两个完整自然月赤字。结余率上限须另行设置。阈值用于人工核对，不作合规认定。可在「膳食与食堂 → 基础设置 → 地方采购与财务流程」检查成本中心。</p>`;
    }
    function ruleForm(d){
        const first=d.by_school[0].rule;
        const mixed=d.by_school.some(r=>r.rule.months!==first.months||r.rule.limit!==first.limit);
        return `<div class="rf-message">本次统一更新 ${d.by_school.length} 所学校。${mixed?"所选学校规则不同，请重新指定统一阈值。":"仅影响页面预警，不改写账务。"}</div>
            <div class="rp-box">${table(["学校","连续赤字月数","结余率上限"],d.by_school.map(r=>[esc(r.title),r.rule.months,pct(r.rule.limit)]))}</div>
            <form data-form="rule"><label>连续赤字月数（2 至 12）<input type="number" name="months" min="2" max="12" step="1" required value="${mixed?"":first.months}"></label>
            <label>结余率上限（%，留空停用）<input type="number" step="0.01" name="limit" min="0.01" max="100" value="${mixed?"":esc(first.limit)}"></label>
            <label><input type="checkbox" required> 已核对学校范围，同意应用以上规则</label>
            <button type="submit" class="primary">保存预警规则</button></form>`;
    }
    function evidence(d,r){
        const p=d.filters;
        return `<h4>经费依据登记与复核</h4><div class="rp-note">期初结余取 ${esc(p.start)} 日开始前的金额。就餐人数按 ${esc(p.start)} 至 ${esc(p.end)} 的实际就餐学生去重。请由另一位经授权人员复核。</div>
        ${r.basis_records.length?`<div class="rp-box">${table(["项目","核对值","依据编号","状态","操作"],r.basis_records.map((x,i)=>[esc(x.kind),esc(x.value),esc(x.reference)+small(x.time),tag(x.state),
            x.review?btn("accept","复核通过",i,"link")+btn("reject","驳回",i,"link"):x.own&&x.state==="待复核"?"待他人复核":"—"]))}</div>`:""}
        <details><summary>登记或更正依据</summary><form data-form="basis">
            <label>核对项目${sel("kind","项目","期初结余",["期初结余","就餐人数"])}</label>
            <label>期初金额或去重人数<input type="number" name="value" required step="0.01"></label>
            <label>依据编号<input name="reference" required maxlength="100" placeholder="填写经核实的单据或报表编号，不含个人信息"></label>
            <button type="submit" class="primary">提交他人复核</button></form></details>`;
    }
    function detail(d,r,school){
        const entries=fields.map(([k,label])=>[label,amount(r,k)]);
        const cashFields=[["实际到账","received"],["收入退款","refund"],["实际付款","paid"],["供应商退款","returned"],["现金净流量","net"],["本期单据当前待收","receivable"],["本期发票当前待付","payable"]];
        const grid=values=>`<div class="rp-fields">${values.map(([k,v])=>`<div>${small(k)}<b>${esc(v)}</b></div>`).join("")}</div>`;
        const notices=issues(r).length?`<div class="rf-message">${issues(r).map(esc).join("<br>")}</div>`:"";
        const ref=r.anchor_date?`已复核基准日 ${r.anchor_date} · 期初 ${money(r.anchor_value)}`:"暂无已复核期初依据";
        const AI=r.ai?`<details><summary>AI 经费分析建议</summary>
            <p>仅将以下匿名汇总经 Frappe Flow 发送至 DeepSeek，不包含校名、人员或单据编号。</p>
            <div class="rp-box">${table(["指标","发送值"],Object.entries(r.ai.facts).map(([k,v])=>[esc(k),esc(v??"缺失")]))}</div>
            ${btn("ai","确认使用 DeepSeek 生成建议","","primary")}<p class="mb-ai" role="status"></p></details>`:small("AI 解读需有效收支数据及现有 Flow 授权。");
        return `<h3>${esc(r.title)}</h3>${small(d.filters.start+" 至 "+d.filters.end+" · "+d.filters.currency)}
            <div class="rp-row">${r.flags.map(x=>tag(x,"red")).join("")||status(r)}${small("连续赤字 "+r.rule.months+" 个月 · 结余率上限 "+(r.rule.limit==null?"未启用":pct(r.rule.limit)))}</div>
            ${notices}<h4>收支平衡</h4>${grid(entries)}${small(ref)}
            ${small("实际就餐学生 "+(r.people||"待核实")+" · 生均结余 "+money(r.per_balance))}
            ${school.basis?evidence(d,r):""}
            <h4>收付款与库存对照</h4>${grid(cashFields.map(([label,key])=>[label,money(r.cash[key])]).concat([["期末库存金额",r.stock?money(r.stock.closing):"未获库存授权"]]))}
            ${r.stock?.issues?.length?small(r.stock.issues.join("、")):""}
            <div class="rp-note">${school.receipts&&school.payments?"":"仅显示已获授权的收付款汇总。"}现金净流量按可归属的账面收付款扣除相关退款计算。待收、待付是本期单据当前余额。库存不重复扣减。</div>
            <details><summary>经费结构与月度结余</summary><div class="rp-box">${structure(r)}</div><div class="rp-box">${monthly(r,true)}</div></details>
            <h4>可见关联单据 <span>${r.total} 条</span></h4>
            ${r.total?`<div class="rp-box">${table(["记账日","单据","编号","确认金额"],r.links.map((x,i)=>[esc(x.date),esc(x.document),btn("voucher",x.number,i,"link"),cash(x.amount)]))}</div>
            ${r.total>20?`<div class="rp-row">${btn("page","上一页",r.page-1,"",r.page===1)}${r.page} / ${Math.ceil(r.total/20)}${btn("page","下一页",r.page+1,"",r.page*20>=r.total)}</div>`:""}<div class="mb-voucher"></div>`:
            small("仅展示另行获得收入或支出明细权限的单据。")}
            ${AI}`;
    }
    function voucher(r){
        return `<h4>${esc(r.document)} · ${esc(r.number)}</h4>${small(r.date+" · "+r.canteen+" · "+r.center)}
            ${r.gl?.length?`<div class="rp-box">${table(["科目","借方","贷方"],r.gl.map(x=>[esc(x.account),cash(x.debit),cash(x.credit)]))}</div>`:small(r.proof===false?"未授权支出凭证分录":"未见可核对分录")}`;
    }
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"膳食经费收支平衡",single_column:true});
        const root=document.createElement("section");
        root.className="tjy-rp tjy-funds tjy-balance";
        page.main.empty().append(root);
        let data,tab=0,preset="month",state="",search="",sort="balance",serial=0,dialog,selected;
        const read=key=>root.querySelector(`[name="${key}"]`)?.value||"";
        const request=async(method,args={},type="GET")=>(await frappe.call({method:method.includes(".")?method:api+method,args,type})).message;
        const query=()=>JSON.stringify(data.filters);
        const terms=()=>data.terms.filter(t=>t.start<=data.today).map(t=>({...t,end:t.end>data.today?data.today:t.end}));
        function show(title,body){
            if(dialog?.open)dialog.close();
            const el=document.createElement("dialog");
            dialog=el;
            el.setAttribute("aria-label",title);
            el.innerHTML=`<div class="rp-header"><h3>${esc(title)}</h3>${btn("close","关闭")}</div><div class="rp-body">${body}</div>`;
            root.append(el);el.onclose=()=>el.remove();el.showModal();
        }
        function panel(){
            const list=displayRows(data.by_school,state,search);
            const content=()=>[()=>schoolTable(list,sort),()=>structure(data),()=>students(list),()=>monthly(data),()=>problems(list)][tab]();
            root.querySelector(".rp-scroll").innerHTML=data.by_school.length?content():empty("暂无可查看学校","请核对膳食经费收支平衡授权。");
        }
        function render(){
            const d=data,showList=[0,2,4].includes(tab);
            root.innerHTML=`<div class="rp-header"><div><h3>膳食经费收支平衡 ${tag(d.filters.currency||"本位币","green")}</h3></div>
                ${btn("guide","核算口径","","link")}${d.can_set?btn("rule","预警设置"):""}
                ${d.can_export?btn("download","导出平衡专报","","primary"):tag("当前范围未获导出权限")}</div>
                ${filters({...d,terms:terms()},preset)}${cards(d)}
                <div class="rp-panel"><div class="rp-tabs">${tabs.map((t,i)=>btn("tab",t,i,tab===i?"active":"")).join("")}</div>
                ${showList?`<div class="rp-filters"><input type="search" name="search" aria-label="搜索学校" placeholder="搜索学校或核对事项" value="${esc(search)}">
                ${sel("state","状态",state,[["","全部状态"],["flag","有预警"],["gap","资料待核对"],["loss","本期赤字"]])}
                ${tab===0?sel("sort","排名",sort,[["balance","按本期结余排名"],["rate","按结余率排名"],["closing","按期末结余排名"]]):""}
                ${small(tab===2?"分母为已复核的期间就餐学生去重人数":"筛选只影响列表，专报按上方学校与日期范围导出")}</div>`:""}
                <div class="rp-scroll"></div></div>`;
            panel();
        }
        async function load(changes={},reset=false){
            const id=++serial;
            root.setAttribute("aria-busy","true");
            try{
                const result=await request("dashboard",{filters:JSON.stringify(reset?{}:{...data?.filters,...changes})});
                if(id!==serial)return;
                data=result;
                if(preset.startsWith("term-")){
                    const i=terms().findIndex(t=>t.start===data.filters.start&&t.end===data.filters.end);
                    preset=i<0?"custom":"term-"+i;
                }
                render();
            }catch(e){
                if(id===serial)root.innerHTML=empty("读取失败","请核对日期范围和学校授权后重试。")+btn("reset","重新加载");
                throw e;
            }finally{if(id===serial)root.removeAttribute("aria-busy");}
        }
        async function openSchool(company,pageNo=1){
            const id=++serial;
            const row=await request("detail",{company,page:pageNo,filters:query()});
            if(id!==serial)return;
            selected=row;
            show("学校经费详情",detail(data,row,data.schools.find(s=>s.id===company)));
        }
        function apply(){
            const start=read("start"),end=read("end");
            if(!start||!end||end>data.today||start>end||Date.parse(end)-Date.parse(start)>=366*86400000){
                frappe.show_alert({message:"请选择截至今天、最多 366 天的日期范围",indicator:"orange"});return;
            }
            return load({start,end});
        }
        async function save(method,args){
            const company=selected?.id;
            await request(method,{...args,filters:query()},"POST");
            dialog.close();
            frappe.show_alert({message:method==="configure"?"预警规则已保存":method==="register"?"已提交，等待另一人复核":"复核结果已保存",indicator:"green"});
            await load();
            if(method!=="configure")await openSchool(company);
        }
        async function analyze(b){
            const output=dialog.querySelector(".mb-ai");
            output.textContent="正在生成，仅供人工核对…";
            let result=await request("analyze",{company:selected.id,filters:query(),fingerprint:selected.ai.fingerprint,consent:"DeepSeek"},"POST");
            for(let i=0;i<45&&dialog?.open&&b.isConnected;i++){
                await new Promise(resolve=>setTimeout(resolve,2000));
                if(!b.isConnected)return;
                result=await request("tongjianyun.canteen_ops.flow_assistant.result",{run:result.run},"POST");
                if(result.status!=="Running"){
                    output.textContent=result.text||result.message||"本次未生成建议。";return;
                }
            }
            output.textContent="已停止等待，可继续核对原始数据。";
        }
        root.onsubmit=async e=>{
            e.preventDefault();
            const form=e.target,button=form.querySelector("button[type=submit]");
            if(!button||button.disabled)return;
            const values=Object.fromEntries(new FormData(form));
            button.disabled=true;
            try{
                if(form.dataset.form==="rule")await save("configure",{...values,version:data.version});
                else await save("register",{...values,company:selected.id});
            }finally{button.disabled=false;}
        };
        root.oninput=e=>{if(e.target.name==="search"){search=e.target.value;panel();}};
        root.onchange=e=>{
            const {name,value}=e.target;
            if(name==="area")return load({area:value,company:"",currency:""});
            if(name==="company")return load({company:value,currency:""});
            if(name==="currency")return load({currency:value});
            if(name==="period"){
                preset=value;
                if(value!=="custom")return load(period(data.today,value,terms()));
            }
            if(name==="start"||name==="end"){preset="custom";root.querySelector('[name="period"]').value=preset;}
            if(name==="state"){state=value;panel();}
            if(name==="sort"){sort=value;panel();}
            if(name==="kind"){
                const v=dialog.querySelector('[name="value"]');v.step=value==="就餐人数"?"1":"0.01";v.value="";
            }
        };
        root.onclick=async e=>{
            const b=e.target.closest("[data-action]");
            if(!b||b.disabled)return;
            const {action,value}=b.dataset;
            if(action==="close")return dialog.close();
            if(action==="guide")return show("核算口径",guide());
            if(action==="rule")return show("预警规则设置",ruleForm(data));
            if(action==="reset"){preset="month";state=search="";sort="balance";return load({},true);}
            if(action==="apply")return apply();
            if(action==="focus"||action==="tab"){
                tab=action==="focus"?4:Number(value);state=action==="focus"?value:"";search="";render();return;
            }
            b.disabled=true;
            try{
                if(action==="detail")await openSchool(value);
                if(action==="page")await openSchool(selected.id,Number(value));
                if(action==="download"){
                    const csv=await request("download",{filters:query()},"POST");
                    saveCsv(csv,"膳食经费收支平衡-"+data.filters.start+"-"+data.filters.end);
                }
                if(action==="accept"||action==="reject"){
                    const r=selected.basis_records[Number(value)];
                    const decision=action==="accept"?"已复核":"已驳回";
                    if(window.confirm(`请核对${selected.title}的${r.kind} ${r.value}，确认${action==="accept"?"通过":"驳回"}此依据？`))
                        await save("review",{company:selected.id,name:r.name,version:r.version,decision});
                }
                if(action==="voucher"){
                    const line=selected.links[Number(value)];
                    const method="tongjianyun.tongjianyun_supervision.regional_"+(line.side==="expense"?"expenses":"funds")+".detail";
                    const target=dialog.querySelector(".mb-voucher");
                    const row=await request(method,{filters:query(),key:line.key,company:selected.id});
                    target.innerHTML=voucher(row);target.scrollIntoView({block:"nearest"});
                }
                if(action==="ai")await analyze(b);
            }catch(err){
                if(action==="ai"&&dialog?.open)dialog.querySelector(".mb-ai").textContent="智能解读未完成，仍可核对原始数据。";
                console.error(err);
            }finally{b.disabled=false;}
        };
        wrapper.loadBalance=()=>load();
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.loadBalance();
})();
