/* One scoped queue. Native Supplier Quotation remains the document of record. */
frappe.pages["meal-quote-review"].on_page_load = wrapper => {
    const page = frappe.ui.make_app_page({parent:wrapper,title:"供应商报价审核",single_column:true});
    const root=document.createElement("section");
    root.className="tjy-qr";
    page.main.empty().append(root);
    const find=s=>root.querySelector(s);
    const esc=s=>frappe.utils.escape_html(String(s??""));
    const fmt=new Intl.NumberFormat("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:4});
    const money=x=>x==null?"—":fmt.format(x);
    const day=x=>String(x||"").slice(0,10);
    const stamp=x=>String(x||"").slice(0,16);
    const unit=u=>esc(__(u||""));
    const icon=id=>frappe.utils.icon(id,"sm");
    const btn=(id,label,style="",attrs="")=>`<button type="button" data-qr="${id}" class="${style}" ${attrs}>${label}</button>`;
    const link=(id,label,ref)=>btn(id,esc(label),"qr-link",`data-ref="${esc(ref)}"`);
    const rpc=async(method,args={},type="GET",group="quotation_review")=>
        (await frappe.call({method:"tongjianyun.canteen_ops."+group+"."+method,args,type})).message;
    const states=["待审核","异常报价","待重报","即将过期","已审核","全部"];
    let list=[],data=null,status="待审核",tab="明细",busy=false,seq=0,filter="",term="",selected=new Set(),notes=new Map();
    const fits=(q,s)=>s==="全部"||s===q.state||(s==="异常报价"&&q.flagged>0)||(s==="即将过期"&&q.expiring)||(s==="已审核"&&q.state==="已选定");
    const tone=q=>q.state==="待审核"?"pending":q.state==="待重报"?"bad":"";
    const tag=(label,kind="")=>`<span class="qr-tag ${kind}">${esc(label)}</span>`;
    const hint=(text)=>`<div class="qr-empty">${esc(text)}</div>`;
    const visible=()=>list.filter(q=>fits(q,status)&&[q.supplier,q.supplier_name,q.company,q.canteen,q.inquiry,q.name,q.title].join(" ").toLowerCase().includes(filter));
    root.innerHTML=`<header class="qr-head"><nav aria-label="报价状态"></nav>
        <div>${btn("refresh",icon("refresh")+" 刷新")}${btn("export",icon("download")+" 导出明细","","hidden")}</div></header>
        <div class="qr-work"><aside><label class="qr-search">${icon("search")}<input type="search" aria-label="搜索报价" placeholder="供应商、询价或报价单号"></label>
        <div class="qr-queue"></div></aside><section class="qr-detail" aria-live="polite"></section></div>`;
    const panel=find(".qr-detail");
    function layout(){
        if(root.offsetWidth)root.style.setProperty("--qr-h",Math.max(410,window.innerHeight-root.getBoundingClientRect().top-14)+"px");
    }
    new ResizeObserver(layout).observe(page.main[0]);
    window.addEventListener("resize",layout);
    function queue(){
        find(".qr-head nav").innerHTML=states.map((s,i)=>btn("state",`${s} <b>${list.filter(q=>fits(q,s)).length}</b>`,s===status?"active":"",`data-i="${i}" aria-pressed="${s===status}"`)).join("");
        const rows=visible();
        find(".qr-queue").innerHTML=rows.map(q=>btn("pick",`
            <span><strong>${esc(q.supplier_name||q.supplier)}</strong>${tag(q.state,tone(q))}</span>
            <small>${esc(q.name)}</small>
            <span><b>${esc(q.currency)} ${money(q.net_total)}</b><small>${q.flagged?`<span class="qr-red">${q.flagged} 异常 · </span>`:""}${q.lines} 行</small></span>
            <small class="${q.expired?"qr-red":""}">${esc(q.canteen)} · ${q.expired?"已过期":q.valid_till?"有效至 "+day(q.valid_till):"缺有效期"}</small>`,
            q.name===data?.name?"chosen":"",`data-ref="${esc(q.name)}" aria-pressed="${q.name===data?.name}"`)).join("")||hint("暂无匹配的报价");
    }
    async function pick(name){
        const version=++seq;
        data=null;term="";selected.clear();tab="明细";
        find('[data-qr="export"]').hidden=true;
        if(!name){
            panel.innerHTML=hint(status==="待审核"&&!filter?"当前没有待审核报价，可切换到全部查看历史记录。":"暂无可查看的报价");
            queue();return;
        }
        panel.innerHTML=hint("正在核对询价、报价与历史采购价格…");
        try {
            const result=await rpc("detail",{name});
            if(version!==seq)return;
            data=result;
            if(status==="异常报价")tab="异常";
            queue();draw();
            find(".qr-queue .chosen")?.scrollIntoView({block:"nearest",inline:"nearest"});
        }catch(e){
            if(version===seq)panel.innerHTML=hint("读取报价失败，请刷新后重新选择。");
        }
    }
    async function load(name){
        const key=++seq;
        panel.innerHTML=hint("正在读取报价…");
        try{
            const rows=await rpc("queue");
            if(seq!==key)return;
            list=rows;
            const target=list.find(q=>q.name===name);
            if(target&&!fits(target,status))status=target.state==="已选定"?"已审核":states.includes(target.state)?target.state:"全部";
            if(name&&!target)frappe.show_alert("未找到有权查看的关联报价");
            queue();
            await pick(target?.name||visible()[0]?.name);
        }catch(e){if(seq===key)panel.innerHTML=hint("报价加载失败，请点击刷新。");}
    }
    const flagged=i=>i.alerts.length||i.errors.length;
    const tabs=()=>["明细","异常","历史价格","横向比价","审核记录"];
    function draw(){
        const d=data, review=d.can_review&&!frappe.boot.read_only;
        const count=d.rows.filter(flagged).length;
        const missing=d.rows.filter(i=>!i.samples).length;
        const notices=[...d.problems];
        if(d.minimum>d.comparable)notices.push(`已审核有效报价 ${d.comparable} 份，采购规则要求 ${d.minimum} 家，请在选商前核对`);
        if(d.state==="待重报")notices.push("已退回，等待供应商修改后重新报送");
        if(review&&!d.accepts)notices.push("询价已截止，如需退回请先延长截止时间");
        find('[data-qr="export"]').hidden=!d.export;
        panel.innerHTML=`<div class="qr-summary">
            <div class="qr-line"><h2>${esc(d.supplier)}</h2>${tag(d.state,tone(d))}
            ${btn("ai",icon("sparkles")+" 智能分析","qr-ai")}</div>
            <div class="qr-meta">${esc(d.name)}　·　${link("inquiry",d.inquiry,d.inquiry)}　·　${esc(d.site)}　·　有效至 ${day(d.valid_till)||"未填"}</div>
            <div class="qr-stats">
              <div><small>按量比价（${esc(d.currency)}，未税）</small><strong>${money(d.total)}</strong><small>数量乘单价后合计，逐行取整后单据金额可能有差异</small></div>
              <div><small>食材明细</small><strong>${d.rows.length} <small>行</small></strong></div>
              <div><small>需核对</small><strong class="${count?"qr-red":""}">${count} <small>行</small></strong></div>
              <div><small>暂无历史价</small><strong>${missing} <small>行</small></strong></div>
            </div></div>
            ${notices.length?`<div class="qr-banner">${notices.map(esc).join("　·　")}</div>`:""}
            <div class="qr-tabs"><nav>${tabs().map((t,i)=>btn("tab",["全部明细","异常 "+count,"历史价格","横向比价","审核记录"][i],"",`data-i="${i}"`)).join("")}</nav>
            <input type="search" aria-label="搜索食材" placeholder="查找食材、编码"></div>
            <div class="qr-basis"></div><div class="qr-table"></div>
            ${review || (d.can_award&&!frappe.boot.read_only)?`<label class="qr-note"><span>${review?"审核意见":"选商依据"}</span><textarea maxlength="800" rows="2" placeholder="${review?"退回或异常通过时必填，可先勾选需修改的明细":"填写选商依据，供采购员核实后带入订单价格复核"}">${esc(notes.get(d.name)??(review?d.note:d.history.find(r=>r.action==="审核通过")?.note??""))}</textarea></label>`:""}
            <footer><span class="qr-selected" role="status"></span>
              ${btn("details","报价信息")}
              ${review?btn("note","暂存意见")+btn("return","退回修改","qr-danger",d.accepts?"":"disabled")+btn("approve","审核通过","primary",d.problems.length?"disabled":""):""}
              ${d.can_award&&!frappe.boot.read_only?btn("award","选定供应商","primary"):""}
              ${d.can_order&&!frappe.boot.read_only?btn("order","生成订单草稿","primary"):""}
              ${!review?btn("inquiry","查看询价","","data-ref=\""+esc(d.inquiry)+"\""):""}
            </footer>`;
        table();
    }
    function details(){
        const d=data;
        frappe.msgprint({title:"报价信息",message:`<p>${esc(d.company)} · ${esc(d.site)}</p><p>${esc(d.title)}　${esc(d.inquiry)}</p>
        <p>报价日期 ${day(d.date)}　有效至 ${day(d.valid_till)||"未填"}</p><p>供应商报价总额　${esc(d.submitted_currency)} ${money(d.submitted_total)}</p>
        <p>报价条件　${esc(d.terms||"未填写")}</p><p>各行统一按本位币、库存单位及询价数量计算未税金额。实际订单金额以采购单据为准。</p>`});
    }
    function table(){
        const d=data, wrap=find(".qr-table"), history=tab==="审核记录", compare=tab==="横向比价", past=tab==="历史价格";
        find(".qr-tabs input").hidden=history;
        root.querySelectorAll('[data-qr="tab"]').forEach((b,i)=>b.setAttribute("aria-pressed",String(tabs()[i]===tab)));
        find(".qr-selected").textContent=selected.size?`已选 ${selected.size} 行`:"";
        find(".qr-basis").textContent=history?"记录包含首次报送、退回、重报、审核和选商":
            compare?"相同需求量下的未税单价。绿色标出已审核、有效且完整报价中的最低价。":
            `单价按库存单位折算 · ${d.threshold?"偏离近 90 天成交中位价超过 "+d.threshold+"% 标记异常":"未设置价格偏差阈值"} · 无参考价单独标识`;
        if(history){
            wrap.innerHTML=d.history.map(e=>`<article><div><b>${esc(e.action)}</b>　${esc(e.by)}　<small>${stamp(e.at)}</small></div>
                <p>${esc(e.note)}</p>
                ${e.items?.length?`<small>涉及食材　${d.rows.filter(i=>e.items.includes(i.id)).map(i=>esc(i.title)).join("、")}</small>`:""}
                ${e.changes?.length?`<details><summary>查看 ${e.changes.length} 行改价</summary>${e.changes.map(x=>`<p>${esc(x.title)}　${money(x.before)} → ${money(x.after)} / ${unit(x.unit)}</p>`).join("")}</details>`:""}</article>`).join("");
            return;
        }
        const lines=d.rows.filter(i=>(tab!=="异常"||flagged(i))&&[i.code,i.title,i.idx].join(" ").toLowerCase().includes(term));
        const select=d.can_review&&!frappe.boot.read_only;
        const columns=compare?d.comparison.map(b=>`${link("pick",b.supplier,b.name)}<small>${esc(b.state)} · ${money(b.total)}</small>`):
            past?["本次单价","上次单价","最近采购日","90 天中位价","样本行","协议单价上限"]:
                ["需求量","报价单价","参考中位价","涨跌","金额","核对结果"];
        const heading=`<tr><th>食材 / 单位</th>${columns.map(col=>`<th>${col}</th>`).join("")}</tr>`;
        const controls=i=>select?`<input aria-label="标记第${i.idx}行" type="checkbox" value="${esc(i.id)}" ${selected.has(i.id)?"checked":""}>`:"";
        const markup=lines.map(i=>{
            const delta=i.delta==null?"—":(i.delta>0?"+":"")+i.delta.toFixed(1)+"%";
            const issues=[...i.errors,...i.alerts];
            const td=compare?d.comparison.map(b=>`<td class="${b.comparable&&i.lowest!=null&&b.prices[i.id]===i.lowest?"qr-low":""}">${money(b.prices[i.id])}</td>`).join(""):
            past?`<td>${money(i.rate)}</td><td>${money(i.previous)}</td><td>${esc(i.prior_date||"—")}</td><td>${money(i.reference)}</td><td>${i.samples}</td><td>${money(i.ceiling)}</td>`:
            `<td>${i.quantity}</td><td><b>${money(i.rate)}</b></td><td>${money(i.reference)}</td><td class="${issues.length?"qr-red":""}">${delta}</td>
             <td>${money(i.amount)}</td><td>${issues.length?tag(issues.join("、"),"bad"):i.samples?tag("正常"):tag("暂无参考价","muted")}</td>`;
            return `<tr><th scope="row"><label>${controls(i)}<span>${esc(i.title)} <small>/ ${unit(i.unit)}</small><small>${i.idx}　${day(i.day)}</small>${i.regional?"<small>"+esc(i.regional)+"</small>":""}</span></label></th>${td}</tr>`;
        }).join("");
        wrap.innerHTML=lines.length?`<table><thead>${heading}</thead><tbody>${markup}</tbody></table>`:hint(term?"没有匹配的食材":"未发现需核对的明细");
        wrap.scrollTop=0;
    }
    const ask=(text)=>new Promise(resolve=>frappe.confirm(text,()=>resolve(true),()=>resolve(false)));
    async function decide(action){
        const d=data, field=find(".qr-note textarea"), note=field?.value.trim()||"";
        if(!note&&(action==="award"||action==="note"||action==="return"||(action==="approve"&&d.alerts))){
            field?.focus();
            field?.setCustomValidity(action==="award"?"请填写选商依据":action==="approve"?"请填写异常价格通过依据":"请填写审核意见");
            field?.reportValidity();return;
        }
        const warnings={return:`退回给 ${esc(d.supplier)} 修改${selected.size?"，标记 "+selected.size+" 行":""}？供应商可在门户查看意见，不发送消息。`,
            approve:`确认审核通过 ${esc(d.supplier)} 的 ${d.rows.length} 行报价？通过后锁定报价，选商和下单需另行确认。`,
            award:`确定选用 ${esc(d.supplier)}？选定后结束本次评审，不会自动生成订单。`};
        if(warnings[action]&&!await ask(warnings[action]))return;
        await rpc("decide",{name:d.name,version:d.version,action,note,items:[...selected]},"POST");
        notes.delete(d.name);
        if(action==="note"){
            field.value=note;
            find('[data-qr="note"]').textContent="已暂存";
            return;
        }
        filter="";find(".qr-search input").value="";
        await load(d.name);
    }
    async function analyze(){
        const d=data;
        if(!await ask("仅向园务助手提交异常数、缺失数和可比报价数等汇总，不包含供应商名称或单价。是否生成建议？"))return;
        const dialog=new frappe.ui.Dialog({title:"报价核对建议",fields:[{fieldtype:"HTML",fieldname:"answer"}]});
        dialog.show();
        const output=dialog.fields_dict.answer.$wrapper[0];
        output.style.whiteSpace="pre-wrap";output.textContent="正在核对统计依据…";
        try{
            const {run}=await rpc("analyze",{name:d.name,canteen:d.canteen,version:d.version},"POST");
            for(let j=0;j<50;j++){
                await new Promise(r=>setTimeout(r,1800));
                if(!output.getClientRects().length)return;
                const r=await rpc("result",{run},"POST","flow_assistant");
                if(r.status!=="Running"){output.textContent=r.text||r.message||"解读暂不可用";return;}
            }
            output.textContent="本次解读超时，请稍后重试。";
        }catch{output.textContent="暂时无法生成建议，可继续人工核对明细。";}
    }
    function openOrders(orders){
        const url=frappe.tjyMealDesk.purchaseOrderLink;
        if(orders.length===1)return frappe.set_route(url(orders[0]));
        frappe.msgprint({title:"关联采购订单",message:orders.map(id=>
            `<a href="${esc(url(id))}">${esc(id)}</a>`).join("<br>")});
    }
    async function order(d){
        const args={name:d.inquiry,quotation:d.name};
        const preview=await rpc("order_preview",args,"GET","inquiry_board");
        if(preview.orders.length)return openOrders(preview.orders);
        const convert=values=>rpc("convert",{...args,...values},"POST","inquiry_board");
        if(!preview.past_due){
            const message=preview.source_order?"将已选定的报价应用到原采购订单草稿？":
                `根据已选定的报价生成 ${preview.rows} 行采购订单草稿？订单仍需独立审批。`;
            if(await ask(message))return openOrders(await convert({}));
            return;
        }
        const unchanged=preview.rows-preview.past_due;
        const dialog=new frappe.ui.Dialog({
            title:"生成采购订单草稿",
            fields:[
                {fieldtype:"HTML",fieldname:"summary",options:
                    `<p>${esc(d.supplier)} · ${esc(d.name)}</p><p>共 ${preview.rows} 行食材，<b>${preview.past_due} 行已过需用日期</b>。${unchanged?`其余 ${unchanged} 行保留原需用日期。`:""}</p>`},
                {fieldname:"arrival_date",fieldtype:"Date",label:"逾期食材预计到货日",reqd:1,
                    min_date:frappe.datetime.str_to_obj(preview.today),
                    description:`请填写与供应商确认的日期，最早可选 ${preview.today}。仅生成草稿，订单仍需审批。`}
            ],
            primary_action_label:"生成草稿",
            async primary_action({arrival_date}){
                if(!arrival_date||arrival_date<preview.today){
                    frappe.msgprint("预计到货日不能早于 "+preview.today+"，请重新选择。");
                    return;
                }
                const orders=await convert({arrival_date});
                dialog.hide();
                return openOrders(orders);
            }
        });
        dialog.show();
    }
    function download(){
        const rows=[["报价单","供应商","食材","单位","需求量","未税单价","90天中位价","金额","问题"],
            ...data.rows.map(i=>[data.name,data.supplier,i.title,i.unit,i.quantity,i.rate,i.reference,i.amount,[...i.errors,...i.alerts].join("、")])];
        const csv=rows.map(row=>row.map(v=>{let s=String(v??"");if(/^\s*[=+@-]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"';}).join(",")).join("\r\n");
        const a=document.createElement("a");
        a.href=URL.createObjectURL(new Blob(["\ufeff"+csv],{type:"text/csv;charset=utf-8"}));a.download=data.name+".csv";a.click();
        setTimeout(()=>URL.revokeObjectURL(a.href),1500);
    }
    root.addEventListener("click",async e=>{
        const b=e.target.closest("[data-qr]");
        if(!b||busy)return;
        const {qr:cmd,i,ref}=b.dataset;
        if(cmd==="tab"){tab=tabs()[Number(i)];table();return;}
        if(cmd==="details")return details();
        if(cmd==="export")return download();
        if(cmd==="inquiry")return frappe.set_route(frappe.tjyMealDesk.inquiryLink(ref));
        if(cmd==="ai")return analyze();
        busy=true;root.setAttribute("aria-busy","true");
        try {
            if(cmd==="refresh")return await load(data?.name);
            if(cmd==="state"){status=states[Number(i)];queue();return await pick(visible()[0]?.name);}
            if(cmd==="pick"){
                if(!visible().some(q=>q.name===ref)){filter="";find(".qr-search input").value="";status="全部";}
                return await pick(ref);
            }
            if(cmd==="order")return await order(data);
            if(["approve","note","return","award"].includes(cmd))await decide(cmd);
        } finally {busy=false;root.removeAttribute("aria-busy");}
    });
    root.addEventListener("input",e=>{
        const el=e.target;
        if(el.closest(".qr-search")){filter=el.value.trim().toLowerCase();queue();return;}
        if(el.closest(".qr-tabs")){term=el.value.trim().toLowerCase();table();return;}
        if(el.matches("textarea")){
            el.setCustomValidity("");
            notes.set(data.name,el.value);
            const saveNote=find('[data-qr="note"]');
            if(saveNote)saveNote.textContent="暂存意见";
        }
        if(el.type==="checkbox"){
            if(el.checked)selected.add(el.value);else selected.delete(el.value);
            find(".qr-selected").textContent=selected.size?"已选 "+selected.size+" 行":"";
        }
    });
    wrapper.tjyQuotes=()=>{
        const name=frappe.route_options?.quotation||new URLSearchParams(location.search).get("quotation");
        filter=String(frappe.route_options?.inquiry||new URLSearchParams(location.search).get("inquiry")||"").toLowerCase();
        status=filter?"全部":"待审核";
        frappe.route_options=null;find(".qr-search input").value=filter;
        requestAnimationFrame(layout);
        load(name);
    };
};
frappe.pages["meal-quote-review"].on_page_show = wrapper=>wrapper.tjyQuotes();
