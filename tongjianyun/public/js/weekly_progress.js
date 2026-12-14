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
    const isCurrent = board.days.some(d=>d.date===board.today);
    const range = date => date.slice(5).replace("-","/");
    const advice = n => n.issues[0] || n.mine[0]?.title || n.waiting[0]?.waiting_for || n.waiting[0]?.title ||
        (n.state==="unknown"?"当前账号暂无可见记录，可查看办理说明。":
        n.state==="done"?n.title+"已完成，可查看办理记录。":
        n.state==="skip"?"库存可覆盖本周需求，请按实际情况核对备料。":
        n.groups[0].tracking.next_step || n.groups[0].instruction);
    const nodeButton = (n,i) => `<button type="button" class="wp-node" data-phase="${n.key}" data-state="${n.state}"
        aria-haspopup="dialog" ${n===current?'aria-current="step"':""} title="${esc([n.title,n.label,owner(n)].join(" · "))}">
        <i aria-hidden="true">${n.state==="done"?"✓":n.state==="issue"?"!":n.state==="skip"?"–":i+1}</i>
        <strong>${esc(n.title)}${n.mine.length?'<b>待我</b>':""}</strong>
        <span>${esc(n.state==="skip"?"无需采购":n.label)}</span><small>${esc(owner(n))}</small>
    </button>`;
    const weekTitle = board.class_only?"班级周进度":isCurrent?"本周业务进度":"供餐周进度";
    const task = current.mine[0];
    const prompt = task?task.title:advice(current);
    const who = task?"":owner(current)+" · ";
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
        const group = g => `<section><h3>${esc(g.title)}<small>${esc(g.role)}</small></h3>
            <p>${esc(g.instruction)}</p>
            ${node.state==="skip"?"":(g.actions||[]).map(a=>button(a.label,a,"mh-row-btn")).join(" ")}
            ${g.records.length?`<details open><summary>可见记录 · ${g.records.length}</summary><ul>${g.records.map(record).join("")}</ul></details>`:
            '<small>暂无可见原单</small>'}</section>`;
        const first=node.mine[0]?.action;
        dialog.innerHTML=`<header><div><h2>${esc(node.title)}详情</h2><span>${esc(board.sites.find(s=>s.name===board.canteen)?.canteen_name)} · ${data.week} 至 ${data.end}</span></div>
            <button type="button" aria-label="关闭详情" data-dismiss>×</button></header>
            <div class="wp-body"><div class="wp-summary" data-state="${node.state}">
            <h3>${tones[node.state]}${node.label!==tones[node.state]?" · "+esc(node.label):""}</h3>
            ${node.total?`<progress value="${node.done}" max="${node.total}"></progress><p>${node.done} / ${node.total} ${esc(node.unit)}</p>`:""}
            <p>${node.owners.length?"责任人":"责任岗位"}　${esc(owner(node))}${node.planned?"　计划 "+esc(node.planned):""}</p>
            ${node.issues.length?node.issues.map(t=>`<p class="wp-warning">${esc(t)}</p>`).join(""):`<p>${esc(advice(node))}</p>`}</div>
            ${jobs("待我处理",node.mine)}${jobs("等待交接",node.waiting)}${node.groups.map(group).join("")}
            <small>仅统计当前食堂和供餐周内可查看的关联记录。没有可见记录时无法判断是否办结。</small></div>
            <footer>${board.class_only?"":'<button type="button" class="mh-row-btn" data-full>供餐全流程</button>'}
            ${first?button(first.label||"立即办理",first,"mh-row-btn mh-primary"):'<button type="button" class="mh-row-btn mh-primary" data-dismiss>返回工作台</button>'}</footer>`;
        panel.append(dialog);
        dialog.addEventListener("close",()=>dialog.remove(),{once:true});
        dialog.onclick=e=>{
            e.stopPropagation();
            const b=e.target.closest("button");
            if(!b)return;
            dialog.close();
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
