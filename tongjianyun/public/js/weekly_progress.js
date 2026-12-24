/* The dashboard supplies one permission-filtered snapshot per selected canteen/week. */
frappe.tjyWeekProgress = ({panel, board, data, esc, icon, act, openAssistant}) => {
    const nodes = data.nodes;
    if (!nodes.length) {
        panel.innerHTML = '<div class="wp-head">当前岗位暂无可查看的周业务。<button type="button" class="mh-link" data-cmd="week">回到本周</button></div>';
        return;
    }
    const current = nodes.find(n=>n.key===data.focus) || nodes[0];
    const safety = nodes.find(n=>n.key==="safety");
    const main = nodes.filter(n=>n!==safety);
    const tones = {done:"已完成",active:"进行中",pending:"待处理",later:"未开始",issue:"有异常",skip:"无需办理",unknown:"暂无可见记录"};
    const owner = n => n.owners.length?n.owners.join("、"):n.role;
    const caption = n => n.handoff ? n.handoff.role : n.supplier_count ? n.supplier_count+" 家供应商" : owner(n);
    const isCurrent = board.days.some(d=>d.date===board.today);
    const range = date => date.slice(5).replace("-","/");
    const advice = n => n.issues[0] || n.handoff?.instruction || n.mine[0]?.title || n.waiting[0]?.waiting_for || n.waiting[0]?.title ||
        (n.state==="unknown"?"当前账号暂无可见记录，可查看办理说明。":
        n.state==="done"?n.title+"已完成，可查看办理记录。":
        n.state==="skip"?"库存可覆盖本周需求，请按实际情况核对备料。":
        n.groups[0].tracking.next_step || n.groups[0].instruction);
    const nodeButton = (n,i) => `<button type="button" class="wp-node" data-phase="${n.key}" data-state="${n.state}"
        aria-haspopup="dialog" ${n===current?'aria-current="step"':""} title="${esc([n.title,n.label,owner(n)].join(" · "))}">
        <i aria-hidden="true">${n.state==="done"?"✓":n.state==="issue"?"!":n.state==="skip"?"–":i+1}</i>
        <strong>${esc(n.title)}${n.mine.length?`<b>${n.handoff && n.mine[0].action.name!==n.handoff.ref?"另有待办":"待我"}</b>`:""}</strong>
        <span>${esc(n.state==="skip"?"无需采购":n.handoff?.label||n.label)}</span><small>${esc(caption(n))}</small>
    </button>`;
    const weekTitle = board.class_only?"班级周进度":isCurrent?"本周业务进度":"供餐周进度";
    const task = current.mine[0];
    const prompt = task?task.title:advice(current);
    const who = task || current.handoff ? "" : owner(current)+" · ";
    const tag = task?"待我处理":current.issues.length?"需核对":current.waiting.length?"等待交接":"本周提示";
    const tab = `<div class="wp-head"><h2>${icon("flow")}${weekTitle}</h2>
        <small>${range(data.week)} – ${range(data.end)}</small>
        ${safety?`<button type="button" class="wp-safety" data-phase="safety" data-state="${safety.state}">食安整改${safety.issues.length?" · "+safety.issues.length+" 项提醒":safety.mine.length?" · 待我处理":""}</button>`:""}
        <div class="mh-week-actions"><button type="button" data-move="-7" aria-label="上一周">${icon("chevron")}上周</button>
        <button type="button" data-cmd="week">本周</button><button type="button" data-move="7" aria-label="下一周">下周${icon("chevron")}</button></div>
        ${board.topics?.week?`<button type="button" class="mh-link wp-report" data-week-report>${icon("spark")}周报解读</button>`:""}
    </div>`;
    panel.innerHTML = tab + `<div class="wp-line">${main.map(nodeButton).join("")}</div>
        <div class="wp-next" data-state="${current.state}" role="status"><b>${tag}</b>
        <button class="wp-text" type="button" title="${esc(prompt)}" data-phase="${current.key}">${esc(current.title)} · ${esc(who+prompt)}</button>
        <button type="button" class="mh-link" ${task?"data-week-task":`data-phase="${current.key}"`}>${esc(task?.action.label || "查看详情")}${icon("chevron")}</button></div>`;
    const line=panel.querySelector(".wp-line"), selected=line.querySelector("[aria-current]");
    if(selected)line.scrollLeft=Math.max(0,selected.offsetLeft-(line.clientWidth-selected.offsetWidth)/2);

    async function run(action) {
        if (!panel.isConnected || !action) return;
        if (action.kind==="menu") {
            const {message} = await frappe.call({method:"tongjianyun.canteen_ops.menu_workflow.open_menu",
                args:{task:action.task},type:"POST",freeze:true});
            return frappe.set_route("Form","Meal Planning Week",message.name);
        }
        if (action.kind==="new" && action.doctype!=="Tongjianyun Meal Publication") return frappe.new_doc(action.doctype,action.defaults);
        return act({...action,canteen:board.canteen,company:board.company});
    }
    function detail(node) {
        const dialog = document.createElement("dialog");
        dialog.className="mh-assist wp-drawer";
        dialog.setAttribute("aria-label",node.title+"详情");
        const commands=[];
        const button=(label,action,style="mh-link")=>`<button type="button" class="${style}" data-open="${commands.push(action)-1}">${esc(label)}</button>`;
        const record = r => `<li><div><strong>${esc(r.label)} · ${esc(r.status)}</strong>
            <small>${esc([r.detail,r.person,r.planned&&"计划 "+r.planned,r.actual&&"实际 "+r.actual].filter(Boolean).join(" · "))}</small>
            <small>${esc(r.name)}</small>${r.reason?`<p class="wp-warning">${esc(r.reason)}</p>`:""}</div>
            ${button("查看",{kind:"form",doctype:r.doctype,name:r.name})}</li>`;
        const jobs=(title,items)=>!items.length?"":`<section><h3>${title} · ${items.length}</h3><ul>${items.map(t=>`<li>
            <div><strong>${esc(t.title)}</strong><small>${esc([t.date,t.waiting_for,t.detail].filter(Boolean).join(" · "))}</small></div>
            ${button(t.action.label || "查看",t.action)}</li>`).join("")}</ul></section>`;
        const form = (doctype,name,label=name) => button(label,{kind:"form",doctype,name});
        const inquiries = (node.inquiries||[]).map(q=>`<section>
            <h3>供应商报价 <small>已报价 ${q.replies} / ${q.suppliers.length} 家</small></h3>
            <p>${form("Request for Quotation",q.name)} ${q.closed?"已关闭":q.deadline?"截止 "+esc(q.deadline.slice(0,16)):""}</p>
            <ul>${q.suppliers.map(s=>`<li><div><strong>${esc(s.supplier)}</strong>
            ${s.orders.map(o=>form("Purchase Order",o)).join(" ")}</div><span>${esc(s.status)}</span></li>`).join("")}</ul>
        </section>`).join("");
        const batch = b => `<article class="wp-batch">
            <div>${form("Tongjianyun Canteen Delivery",b.name)}<b>${esc(b.handoff ? b.handoff.role+" · "+b.handoff.label : b.status)}</b></div>
            <small>${esc([b.order,b.planned&&"预计 "+b.planned,b.late_arrival&&"晚于预计日到货",b.stocked?"已入库":b.received?"已验收":b.arrived&&b.status!=="验收中"?"待现场验收":""].filter(Boolean).join(" · "))}</small>
            ${b.status==="拒接" ? `<p>${esc(b.reason||"请核对拒接记录")}</p>` :
            `<div class="wp-steps">${b.timeline.map(t=>`<div class="${t.done?"is-done":""}">
                <i aria-hidden="true">${t.done?"✓":""}</i>${esc(t.label)}
                <small>${t.at?esc(t.at.slice(5,10)+" "+t.at.slice(11)):t.done?"已完成":"待完成"}</small>
            </div>`).join("")}</div>
            ${b.timeline.filter(t=>t.due&&!t.done).map(t=>`<small>${t.label==="已接单"?"接单":"发货"}期限 ${esc(t.due)}</small>`).join("")}`}
            ${b.risks.length?`<p class="wp-warning">${esc(b.risks.join(" · "))}，请核对处理或补送安排</p>`:b.replenished?"<small>验收差异已补齐</small>":b.resolved?"<small>异常已登记处理</small>":""}
            ${b.items.length?`<details><summary>配送明细 · ${b.items.length} 行</summary><ul>
                ${b.items.map(i=>`<li><div>${esc(i.title)}<small>${i.accepted==null?"":esc("实收 "+i.accepted+" · 拒收 "+i.rejected)}</small></div>
                    <span>${esc(i.qty+" "+i.uom)}</span></li>`).join("")}</ul></details>`:""}</article>`;
        const route = !node.steps?.length || node.state==="skip" ? "" : `<section class="wp-route" aria-label="配送分工">
            <h3>配送分工<small>按订单和批次分别跟踪</small></h3>
            <ol>${node.steps.map((step,i)=>`<li class="${step.count?"open":""}" ${node.handoff?.index===i?'aria-current="step"':""}>
                <b>${i+1}</b><strong>${esc(step.title)}</strong><small>${esc(step.role)}</small>
                <span>${step.count ? step.count+(i?" 批":" 单") : "—"}</span></li>`).join("")}</ol>
            ${node.work?.length?`<div class="wp-work">${node.work.map(w=>`<p><b>${esc(w.role+" · "+w.label)}</b><span>${esc(w.supplier||"")}</span>${form(w.index?"Tongjianyun Canteen Delivery":"Purchase Order",w.ref)}<small>${esc(w.date?.slice(5)||"")}</small></p>`).join("")}</div>`:""}
        </section>`;
        const partners = !node.suppliers?.length?"":`<section class="wp-partners">
            <h3>配送跟踪 <small>${node.supplier_count} 家供应商 · ${node.total||0} 个有效批次</small></h3>
            ${node.suppliers.map((s,index)=>`<details class="wp-partner" ${!index?"open":""}>
                <summary><strong>${esc(s.supplier||"供应商信息不可见")}</strong>
                    <span>${s.alerts?`<b class="wp-warning">${s.alerts} 批异常</b> · `:""}${s.total?`到货 ${s.arrived}/${s.total}`:"未见有效批次"}</span></summary>
                ${s.orders.map(o=>`<div class="wp-order">${form("Purchase Order",o.name)}
                    ${o.planned?`<span>预计 ${esc(o.planned.slice(5))}</span>`:""}
                    ${o.received!=null?`<span>收货 ${esc(Number(o.received).toFixed(1).replace(/\.0$/,""))}%</span>`:""}
                    ${o.handoff ? `<small>采购员安排配送 · ${o.next_day?esc(o.next_day)+" 需送 "+o.next_rows+" 行，":""}共余 ${o.remaining} 行</small>` :
                        o.remaining ? `<small>后续待安排 ${o.remaining} 行</small>` : ""}
                    ${o.contact?`<small>订单联系人　${esc(o.contact)}</small>`:""}</div>`).join("")}
                ${s.batches.map(batch).join("")}</details>`).join("")}
            <small>拒接批次单独列出。到货以登记为准，实际入库请查看验收入库节点。</small></section>`;
        const outlook = board.controls?.forecast && node.key==="supplier" ?
            `<div class="wp-tools">${button("核对备料缺口",{kind:"control",view:"forecast",date:data.week},"mh-row-btn")}
            ${button("近 90 天履约",{kind:"control",view:"forecast",date:data.week,tab:"score"},"mh-row-btn")}</div>`:"";
        const group = g => `<section><h3>${esc(g.title)}<small>${esc(g.role)}</small></h3>
            <p>${esc(g.instruction)}</p>
            ${node.state==="skip"?"":(g.actions||[]).map(a=>button(a.label,a,"mh-row-btn")).join(" ")}
            ${g.records.length?`<details ${partners||inquiries?"":"open"}><summary>可见记录 · ${g.records.length}</summary><ul>${g.records.map(record).join("")}</ul></details>`:
            '<small>暂无可见原单</small>'}</section>`;
        // Reuse only the receiver's scoped task for the exact batch shown here.
        const receipt=node.handoff?.index===3 && nodes.find(n=>n.key==="delivery")?.mine.find(t=>
            t.action.kind==="receive" && t.action.delivery===node.handoff.ref);
        const first=receipt?.action || node.mine[0]?.action;
        const primary=node.key==="supplier"&&first?.doctype==="Tongjianyun Canteen Delivery"
            ? "跟进 "+first.name : node.handoff && first?.doctype==="Purchase Order" && first.name!==node.handoff.ref
                ? "安排下一批" : first?.label||"立即办理";
        dialog.innerHTML=`<header><div><h2>${esc(node.title)}详情</h2><span>${esc(board.sites.find(s=>s.name===board.canteen)?.canteen_name)} · ${data.week} 至 ${data.end}</span></div>
            <button type="button" aria-label="关闭详情" data-dismiss>×</button></header>
            <div class="wp-body"><div class="wp-summary" data-state="${node.state}">
            <h3>${tones[node.state]}${node.label!==tones[node.state]?" · "+esc(node.label):""}</h3>
            ${node.total?`<progress value="${node.done}" max="${node.total}"></progress>${node.label.includes("/")?"":`<p>${node.done} / ${node.total} ${esc(node.unit)}</p>`}`:""}
            <p>${node.handoff?"当前责任岗位":node.owners.length?"责任人":"责任岗位"}　${esc(owner(node))}${node.planned?"　计划 "+esc(node.planned):""}</p>
            ${node.issues.length&&node.handoff?`<p>${esc(node.handoff.instruction)}</p>`:""}
            ${node.issues.length?node.issues.map(t=>`<p class="wp-warning">${esc(t)}</p>`).join(""):`<p>${esc(advice(node))}</p>`}</div>
            ${node.key==="supplier"&&node.label==="待确认订单"?'<div class="wp-tools"><button class="mh-row-btn" data-order type="button">查看询价下单</button></div>':""}
            ${route}${outlook}${inquiries}${partners}
            ${jobs("待我处理",node.mine)}${jobs("等待交接",node.waiting)}${partners?"":node.groups.map(group).join("")}
            <small>仅统计当前食堂和供餐周内可查看的关联记录。没有可见记录时无法判断是否办结。</small></div>
            <footer>${board.class_only?"":'<button type="button" class="mh-row-btn" data-full>供餐全流程</button>'}
            ${first?button(primary,first,"mh-row-btn mh-primary"):'<button type="button" class="mh-row-btn mh-primary" data-dismiss>返回工作台</button>'}</footer>`;
        panel.append(dialog);
        dialog.addEventListener("close",()=>dialog.remove(),{once:true});
        dialog.onclick=e=>{
            e.stopPropagation();
            const b=e.target.closest("button");
            if(!b)return;
            dialog.close();
            if(b.hasAttribute("data-order"))return detail(nodes.find(n=>n.key==="order"));
            if(b.hasAttribute("data-full"))return frappe.tjyMealDesk.openServiceFlow({canteen:board.canteen,week:data.week,act});
            if(b.hasAttribute("data-open"))return run(commands[Number(b.dataset.open)]);
        };
        dialog.showModal();
    }
    panel.onclick=e=>{
        if(panel.closest('[aria-busy="true"]'))return;
        const b=e.target.closest("button");
        if(!b)return;
        if(b.dataset.phase)detail(nodes.find(n=>n.key===b.dataset.phase));
        if(b.hasAttribute("data-week-report"))openAssistant("week",board.date);
        if(b.hasAttribute("data-week-task"))return run(task.action);
    };
};
