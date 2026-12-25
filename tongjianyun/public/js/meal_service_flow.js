/* One weekly view for the meal workspace. Existing forms own edits and approvals. */
(() => {
    const api = "tongjianyun.canteen_ops.service_flow.";
    const esc = v => frappe.utils.escape_html(String(v ?? ""));
    async function read(method, args) {
        return (await frappe.call({method: api + method, args, type: "GET"})).message;
    }
    function form(dt, name) {
        if (dt === "Purchase Order") return frappe.set_route(frappe.tjyMealDesk.purchaseOrderLink(name));
        return frappe.set_route("Form", dt, name);
    }
    function resource(item) {
        if (item.kind === "Report") return frappe.set_route("query-report", item.key);
        if (item.kind === "URL" || item.kind === "Page") return frappe.set_route(item.key);
        if (item.key === "Purchase Order") return frappe.set_route(frappe.tjyMealDesk.purchaseOrderLink());
        return item.filters ? frappe.set_route("List", item.key, item.filters) : frappe.set_route("List", item.key);
    }
    async function checklist(args, container, workflow) {
        const request = {};
        container.data("archiveRequest", request);
        const result = (await frappe.call({method: "tongjianyun.canteen_ops.weekly_obligations.checklist",
            args, type: "GET", freeze: true})).message;
        if (container.data("archiveRequest") !== request) return;
        const pending = result.rows.filter(row => row.missing);
        const panel = $("<section>", {class: "tjy-archive-checklist", "aria-label": "本周办结清单"}).appendTo(container.empty());
        const header = $("<div>", {class: "tjy-archive-heading"}).appendTo(panel);
        $("<h4>", {tabindex: -1}).text(result.changed ? "归档依据已变化，请复查" :
            pending.length ? pending.length + " 组业务待办理" : "本周适用业务已核实").appendTo(header);
        if (workflow?.state === "待全部办结" && workflow.returnReason) {
            $("<p>", {class: "tjy-archive-next"}).text("归档退回原因　" + workflow.returnReason).appendTo(panel);
        }
        if (workflow && result.ready && workflow.state === "待全部办结" && workflow.canPrepare) {
            if (workflow.savedReady) $("<p>", {class: "tjy-archive-next"}).text("从周单「操作」送交归档复核，由另一位园方负责人核实并归档。").appendTo(panel);
            else $("<button>", {type: "button", class: "btn btn-primary btn-sm", text: "刷新依据，准备送核"})
                .on("click", workflow.refresh).appendTo(header);
        }
        const ordered = [...pending, ...result.rows.filter(row => !row.missing)];
        let onlyPending = pending.length > 0;
        const toggle = pending.length && pending.length < ordered.length
            ? $("<button>", {type: "button", class: "btn btn-default btn-sm"}).appendTo(header) : null;
        const list = $("<div>", {class: "tjy-archive-rows"}).appendTo(panel);
        function render() {
            if (toggle) toggle.text(onlyPending ? "显示全部 " + ordered.length + " 组" : "只看待办 " + pending.length + " 组");
            list.empty();
            (onlyPending ? pending : ordered).forEach((row, index) => {
                const item = $("<details>", {class: "tjy-archive-row"}).appendTo(list);
                if (row.missing && index === 0) item.prop("open", true);
                const summary = $("<summary>").appendTo(item);
                $("<strong>").text(row.features[0]).appendTo(summary);
                $("<span>", {class: "tjy-archive-role"}).text(row.role).appendTo(summary);
                $("<span>", {class: "tjy-archive-state", "data-pending": !!row.missing})
                    .text(row.missing ? row.missing + " 项待办" : row.status).appendTo(summary);
                const body = $("<div>", {class: "tjy-archive-body"}).appendTo(item);
                $("<p>").text(row.rule).appendTo(body);
                row.detail.forEach(note => $("<p>").text(note).appendTo(body));
                const actions = $("<div>", {class: "tjy-archive-actions"}).appendTo(body);
                if (row.create) $("<button>", {type: "button", class: "btn btn-primary btn-sm", text: row.create.label})
                    .on("click", () => frappe.new_doc(row.create.doctype, row.create.defaults)).appendTo(actions);
                (row.records || []).forEach(ref => $("<button>", {type: "button", class: "btn btn-default btn-sm",
                    text: ref.label}).on("click", () => form(ref.doctype, ref.name)).appendTo(actions));
                row.links.forEach(link => $("<button>", {type: "button", class: "btn btn-default btn-sm",
                    text: link.label}).on("click", () => resource(link)).appendTo(actions));
            });
        }
        if (toggle) toggle.on("click", () => { onlyPending = !onlyPending; render(); });
        render();
    }

    async function previewChecklist(data) {
        const dialog = new frappe.ui.Dialog({title: "本周业务核验清单", size: "large",
            fields: [{fieldname: "checks", fieldtype: "HTML"}]});
        dialog.show();
        const box = dialog.fields_dict.checks.$wrapper;
        const terms = data.preview_terms || [];
        const render = name => checklist({canteen: data.canteen, week: data.week, term_project: name}, body);
        if (terms.length > 1) {
            const selector = $("<select>").addClass("form-control").attr("aria-label", "学期膳食项目").appendTo(box);
            terms.forEach(t => $("<option>").val(t.name).text(t.title).appendTo(selector));
            selector.on("change", () => render(selector.val()));
        }
        const body = $("<div>").appendTo(box);
        return render(terms[0]?.name);
    }

    async function perform(a, context, act) {
        if (a.kind === "prepare") {
            const result = await frappe.call({method:api+"prepare_week",args:{canteen:context.canteen, week:context.week, term_project:a.term},freeze:true});
            return form("Tongjianyun Weekly Meal Service",result.message);
        }
        if (a.kind === "menu") {
            const {message} = await frappe.call({method:"tongjianyun.canteen_ops.menu_workflow.open_menu",args:{task:a.task},freeze:true});
            return form("Meal Planning Week", message);
        }
        if (a.kind === "new") return frappe.new_doc(a.doctype, a.defaults);
        if (act) return act({...a, canteen:context.canteen, company:context.company});
        if (a.kind === "form") {
            if (a.doctype === "Payment Entry" && a.view === "payment-review") {
                await frappe.require("/assets/tongjianyun/js/payment_review.js");
                return frappe.tjyPaymentReview(a.name);
            }
            if (a.doctype === "Meal Kitchen Day" && a.view) frappe.tjyKitchenOpen = {...a};
            return form(a.doctype, a.name);
        }
        if (a.kind === "kitchen") {
            const result = await frappe.call({method:"tongjianyun.meal_kitchen.get_kitchen_day",args:{week_name:a.week,meal_date:a.date}});
            frappe.tjyKitchenOpen = {...a,name:result.message.name};
            return form("Meal Kitchen Day", result.message.name);
        }
        if (a.kind === "sample") return frappe.new_doc("Tongjianyun Food Sample", {canteen:context.canteen,company:context.company,meal_day:a.day,meal_type:a.slot});
        if (a.kind === "handover") return frappe.new_doc("Tongjianyun Meal Delivery Handover", {company:context.company,canteen:context.canteen,publication:a.publication,service_date:a.date,meal_type:a.slot});
        if (a.kind === "receive") return form("Tongjianyun Canteen Delivery", a.delivery);
    }
    const trackerStyles = `
        .tjy-flow-board .tjy-track-chips{display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin:10px 0}
        .tjy-flow-board .tjy-track-chips button{border:1px solid var(--border-color);background:var(--card-bg);color:var(--text-color);padding:6px 12px;border-radius:14px;font-size:13px}
        .tjy-flow-board .tjy-track-chips button[aria-pressed=true]{background:#24543f;color:white}
        .tjy-flow-board .tjy-track-chips button[data-track-filter=late]:not([aria-pressed=true]){color:var(--red-600,#ab4631)}
        .tjy-flow-board .tjy-track-search{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin-top:16px}
        .tjy-flow-board .tjy-track-search input{width:min(360px,100%);border:1px solid var(--border-color)}
        .tjy-flow-board .tjy-track-search small{flex:1;min-width:12em}
        .tjy-flow-board .tjy-flow-step{padding:0;border:1px solid var(--border-color);border-radius:10px;margin:9px 0;overflow:hidden}
        .tjy-flow-board .tjy-flow-step>summary{padding:12px 14px}
        .tjy-flow-board .tjy-flow-step[open]>summary{background:var(--subtle-fg)}
        .tjy-flow-board .tjy-flow-step>summary strong{font-size:15px}
        .tjy-flow-board .tjy-flow-step>summary em{font-size:12px;font-style:normal;color:var(--orange-700,#935f13);margin-left:9px}
        .tjy-flow-board .tjy-flow-step[data-late=true]>summary em{color:var(--red-600,#ab4631)}
        .tjy-flow-board .tjy-flow-step>summary dl{display:grid;grid-template-columns:1.4fr 1fr 1fr;gap:6px 12px;margin:9px 0 0}
        .tjy-flow-board .tjy-flow-step dt{font-size:12px;font-weight:400;color:var(--text-muted)}
        .tjy-flow-board .tjy-flow-step dd{font-size:13px;margin:3px 0 0;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
        .tjy-flow-board .tjy-flow-step .tjy-track-body{padding:9px 14px 12px;overflow-wrap:anywhere}
        .tjy-flow-board .tjy-track-body .tjy-track-alert{border-left:3px solid var(--orange-500,#c58222);padding-left:9px;color:var(--text-color)}
        .tjy-flow-board .tjy-track-body li{display:grid;grid-template-columns:minmax(12em,32%) 1fr;gap:10px;border-top:1px solid var(--border-color);padding:8px 0}
        .tjy-flow-board .tjy-track-body li button{height:auto;justify-content:flex-start;text-align:left;overflow-wrap:anywhere}
        .tjy-flow-board .tjy-track-body li small{display:block;margin:2px 0}
        .tjy-flow-board .tjy-track-body li p{margin:3px 0;color:var(--text-color);font-size:13px}
        @media(max-width:650px){
            .tjy-flow-board .tjy-flow-step>summary dl{grid-template-columns:1fr 1fr}
            .tjy-flow-board .tjy-flow-step>summary dl div:first-child{grid-column:1/-1}
            .tjy-flow-board .tjy-track-body li{grid-template-columns:1fr;gap:2px}
        }`;

    function trackingPanel(data, action, act) {
        const steps = data.steps;
        const groups = [["all","全部环节",steps.length],
            ["attention","待跟进",steps.filter(s => s.tracking?.attention).length],
            ["late","周任务逾期",steps.filter(s => s.tracking?.overdue).length]];
        const filters = `<div class="tjy-track-chips" role="group" aria-label="跟踪范围">${groups.map(([id,label,n]) =>
            `<button type="button" data-track-filter="${id}" aria-pressed="false">${label} · ${n}</button>`).join("")}
            <small>只统计可见环节，点选即可查看原单</small></div>`;
        const firstLate = steps.findIndex(s => s.tracking?.overdue);
        const first = firstLate >= 0 ? firstLate : Math.max(0,steps.findIndex(s => s.tracking?.attention));
        const metric = (label, value) => `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`;
        const markup = steps.map((s,i) => {
            const t = s.tracking || {};
            const refs = s.records;
            const records = refs.map(r => {
                const details = [r.person && r.person_label+" · "+r.person, r.planned && r.plan_label+" · "+r.planned,
                    r.actual && r.event+" · "+r.actual].filter(Boolean);
                return `<li>${action(r.label+" · "+r.name,()=>form(r.doctype,r.name))}<div>
                    <p>${esc([r.status,r.detail].filter(Boolean).join(" · "))}</p>
                    ${details.length ? `<small>${esc(details.join("　"))}</small>` : ""}
                    ${r.reason ? `<small class="tjy-track-alert">${esc(r.reason)}</small>` : ""}</div></li>`;
            }).join("");
            const focus = refs.find(r => t.focus === r.name && t.focus_type === r.doctype);
            const next = (s.actions||[]).map(a=>action(a.label,()=>perform(a,data,act),"btn-primary")).join(" ");
            const owner = t.people?.length ? metric("责任人",t.people.join("、")) : metric("经办岗位",s.role);
            const plan = t.task_count ? metric(t.task_count > 1 ? "最近任务计划日" : "任务计划完成",t.planned || "未记录")
                +metric("任务实际完成",t.actual || "暂无办结时间") : "";
            return `<details class="tjy-flow-step" data-step-index="${i}" data-late="${Boolean(t.overdue)}" ${i===first?"open":""}>
                <summary><strong>${esc(s.title)}</strong><span>${esc(s.status)}</span>
                    ${t.attention ? `<em>${t.overdue ? "周任务逾期" : "待跟进"}</em>` : ""}
                    <dl>${owner}${plan}</dl></summary>
                <div class="tjy-track-body">
                ${t.reason ? `<p class="${t.attention?"tjy-track-alert":""}">${esc(t.reason)}</p>` : ""}
                <p><b>下一步</b>　${esc(t.next_step || s.instruction)}</p>
                ${t.people?.length ? `<small>相关岗位　${esc(s.role)}</small><br>` : ""}
                ${focus ? action("查看待跟进原单",()=>form(focus.doctype,focus.name),"btn-primary") : ""} ${next}
                ${records ? `<ul aria-label="关联原单">${records}</ul>` : ""}</div></details>`;
        }).join("");
        const search = `<div class="tjy-track-search"><input class="form-control" type="search" data-track-query
            aria-label="搜索办理环节" placeholder="搜索环节、责任人、岗位或单号">
            <small>任务日期取自周任务。到货、验收和日结时间分别来自原单，不代表整周办结。</small></div>
            <small role="status" data-track-count></small>`;
        return {filters, markup:search+markup};
    }

    async function open({doctype, name, canteen, week, act, view = "map"}) {
        if (doctype) {
            const options = await read("sources", {doctype,name});
            if (!options.length) return frappe.msgprint("这份记录尚未关联到可查看的供餐周。");
            if (options.length > 1) {
                const chooser = new frappe.ui.Dialog({title:"查看关联供餐周", fields:[{fieldname:"weeks",fieldtype:"HTML"}]});
                const box = chooser.fields_dict.weeks.$wrapper;
                options.forEach(row => {
                    $("<button>", {type:"button",class:"btn btn-default btn-sm",text:row.label+" · "+row.week})
                        .css("margin","4px").on("click",()=>{chooser.hide();open({...row,act,view});}).appendTo(box);
                });
                return chooser.show();
            }
            ({canteen,week} = options[0]);
        }
        const data = await read("overview", {canteen,week});
        const dialog = new frappe.ui.Dialog({title:"供餐全流程跟踪中心",size:"extra-large",fields:[{fieldtype:"HTML",fieldname:"flow"}]});
        const box = dialog.fields_dict.flow.$wrapper;
        let callbacks = [];
        const action = (label, fn, className="btn-default") => {
            const id = callbacks.push(fn)-1;
            return '<button type="button" class="btn btn-xs '+className+'" data-flow="'+id+'">'+esc(label)+'</button>';
        };
        const preview = data.can_design ? action("查看业务核验清单", () => previewChecklist(data)) : "";
        const nativeFlow = data.can_design ? action("原生流程设计器", () => frappe.set_route("workflow-builder", "本周供餐")) : "";
        const weeklyActions = (data.weekly_actions || []).map(a => action(a.label, () => perform(a, data, act))).join(" ");
        const work = data.mine.map(t => action(t.title, () => perform(t.action,data,act), "btn-primary")).join(" ");
        const waiting = data.waiting.map(t => action(t.title, () => perform(t.action,data,act))).join(" ");
        const {filters,markup} = trackingPanel(data, action, act);
        const duties = (data.role_duties || []).map(({role, duty}) =>
            '<tr><th scope="row">'+esc(role)+'</th><td>'+esc(duty)+'</td></tr>').join("");
        const groups = data.resources.map(g => '<div><strong>'+esc(g.title)+'</strong> '+g.items.map(x=>action(x.label,()=>resource(x))).join(" ")+'</div>').join("");
        box.html('<style>.tjy-flow-board{color:var(--text-color)}.tjy-flow-summary{padding:16px;background:var(--subtle-fg);border-radius:10px;margin-bottom:12px}.tjy-flow-summary strong{font-size:18px}.tjy-flow-board p,.tjy-flow-board small{color:var(--text-muted);margin:6px 0}.tjy-flow-work{margin:10px 0}.tjy-flow-step{border-bottom:1px solid var(--border-color);padding:10px 3px}.tjy-flow-step summary{cursor:pointer;padding:3px}.tjy-flow-step summary span{color:var(--text-muted);margin-left:12px;font-size:12px}.tjy-flow-step ul{list-style:none;margin:8px 0;padding:0}.tjy-flow-step li{display:flex;align-items:center;gap:9px;flex-wrap:wrap;padding:3px 0}.tjy-flow-board button{white-space:normal;margin:2px}.tjy-flow-board .tjy-flow-tools{margin-top:15px}.tjy-flow-tools div{margin:8px 0}.tjy-flow-views{margin:8px 0 12px}.tjy-flow-views [aria-pressed=true]{background:#24543f;border-color:#24543f;color:#fff}.tjy-flow-board [hidden]{display:none!important}</style>'+
            '<style>'+trackerStyles+'</style><section class="tjy-flow-board"><header class="tjy-flow-summary"><strong>'+esc(data.label)+'</strong><p>'+esc(data.week)+' 至 '+esc(data.end)+' · '+esc(data.mode)+'</p>'+weeklyActions+' '+preview+nativeFlow+filters+'</header>'+
            '<div role="group" aria-label="流程视图" class="tjy-flow-views"><button type="button" class="btn btn-default btn-sm" data-view="map" aria-pressed="true">业务流程图</button> <button type="button" class="btn btn-default btn-sm" data-view="work" aria-pressed="false">本周办理</button> <button type="button" class="btn btn-default btn-sm" data-view="roles" aria-pressed="false">岗位分工</button></div><div data-week-map></div><div data-week-work hidden><div class="tjy-flow-work"><b>本周我的待办</b> '+(work||'<small>当前没有待我办理的已关联事项</small>')+'</div>'+
            (waiting?'<div class="tjy-flow-work"><b>等待他人</b> '+waiting+'</div>':'')+markup+
            '<details class="tjy-flow-tools"><summary>业务入口与报表</summary>'+groups+'</details>'+
            (!data.approvals?'<p>周总审批暂未启用。各岗位可继续办理上方原单。</p>':'')+'</div><div data-week-roles hidden><table class="table"><thead><tr><th scope="col">角色</th><th scope="col">办理事项</th></tr></thead><tbody>'+duties+'</tbody></table></div></section>');
        const map = box.find("[data-week-map]")[0];
        const workPanel = box.find("[data-week-work]")[0];
        const rolesPanel = box.find("[data-week-roles]")[0];
        const query = workPanel.querySelector("[data-track-query]");
        const panels = Array.from(workPanel.querySelectorAll("[data-step-index]"));
        const scopes = Array.from(box[0].querySelectorAll("[data-track-filter]"));
        let filter = "all";
        function narrow(reset = false) {
            const term = query.value.trim().toLowerCase();
            let count = 0;
            for (const chip of scopes) chip.setAttribute("aria-pressed", String(!workPanel.hidden && filter === chip.dataset.trackFilter));
            for (const [i,panel] of panels.entries()) {
                const t = data.steps[i].tracking || {};
                const match = filter === "all" || (filter === "late" ? t.overdue : t.attention);
                panel.hidden = !match || !panel.textContent.toLowerCase().includes(term);
                if (panel.hidden) continue;
                if (reset) panel.open = count === 0;
                count++;
            }
            workPanel.querySelector("[data-track-count]").textContent = count ? `显示 ${count} 个环节` : "没有匹配的可见环节，请调整搜索条件或查看全部。";
        }
        function showView(view) {
            map.hidden = view !== "map";
            workPanel.hidden = view !== "work";
            rolesPanel.hidden = view !== "roles";
            for (const tab of box[0].querySelectorAll("[data-view]")) {
                tab.setAttribute("aria-pressed", String(tab.dataset.view === view));
            }
            narrow();
        }
        box.on("click","[data-view]", e => showView(e.currentTarget.dataset.view));
        box.on("input","[data-track-query]", () => narrow(true));
        box.on("click","[data-track-filter]", e => {
            filter = e.currentTarget.dataset.trackFilter;
            query.value = "";
            showView("work");
            narrow(true);
        });
        const targets = {
            A:"学期安排与本周任务", W:"学期安排与本周任务", P:"编排周食谱", PUB:"审核食谱与公示",
            I:"库存核对与采购申请", O:"下单与供应商报价", D:"分批配送与验收入库", R:"分批配送与验收入库",
            K:"厨房执行与日结", S:"厨房执行与日结", J:"厨房执行与日结", H:"本周核验",
            E:"登记并公示供餐方菜单", T:"到园成品交接", X:"到园成品交接", U:"到园成品交接",
            C:"随餐登记", END:"本周核验", F:"对账与财务", Q:"安全检查与整改"
        };
        const outside = data.mode === "园外供餐";
        function selectNode(id) {
            if (["ALL", "REVIEW", "ARCHIVE"].includes(id)) {
                if (data.can_design) return previewChecklist(data);
                const target = (data.weekly_actions || [])[0];
                if (target) return perform(target, data, act);
                frappe.show_alert({message: "本周业务归档由财务经办员送审，园务负责人复核", indicator: "blue"});
                return;
            }
            if ((outside && ["P","PUB","I","O","D","R","K","S","J","H"].includes(id))
                || (!outside && ["E","T","X","U"].includes(id))) {
                frappe.show_alert({message:"当前食堂采用"+data.mode+"，此节点属于另一条供餐路径。",indicator:"blue"});
                return;
            }
            const resources = id === "B" || id === "L";
            const title = id === "M" ? (outside ? targets.E : targets.P) : targets[id];
            const index = data.steps.findIndex(step => step.title === title);
            const detail = resources ? workPanel.querySelector(".tjy-flow-tools") : workPanel.querySelector('[data-step-index="'+index+'"]');
            if (!detail) return;
            filter = "all";
            query.value = "";
            showView("work");
            detail.open = true;
            const summary = detail.querySelector("summary");
            summary.focus({preventScroll:true});
            const group = resources && Array.from(detail.querySelectorAll("strong")).find(el => el.textContent === (id === "B" ? "基础设置" : "台账分析"));
            (group || summary).scrollIntoView({block:"nearest"});
        }
        box.on("click","[data-flow]", async e => {
            const button = e.currentTarget;
            if(button.disabled) return;
            button.disabled = true;
            try {await callbacks[Number(button.dataset.flow)]();dialog.hide();}
            finally {button.disabled=false;}
        });
        dialog.set_secondary_action(()=>{dialog.hide();return open({canteen,week,act,view:box.find("[data-view][aria-pressed=true]").data("view")});});
        dialog.set_secondary_action_label("刷新进度");
        showView(view);
        dialog.show();
        await frappe.require("/assets/tongjianyun/js/meal_flow_map.js");
        const detach = await frappe.tjyMealMap.mount(map, selectNode);
        if (detach) dialog.$wrapper.one("hidden.bs.modal", detach);
    }
    frappe.tjyMealFlow = {open};
    frappe.tjyWeeklyChecklist = checklist;
})();
