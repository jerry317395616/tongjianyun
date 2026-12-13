(() => {
	const taskType = "Tongjianyun Meal Weekly Task";
	const weekType = "Meal Planning Week";
	const dayType = "Meal Kitchen Day";
	const pubType = "Tongjianyun Meal Publication";
	const handoverType = "Tongjianyun Meal Delivery Handover";
	const menuLabels = ["草稿", "已提交", "已取消"];
	const purposes = {
		"编排周食谱":"确定各餐菜品和计划人数，核对采购需求后送交独立审核人。",
		"供餐方菜单公示":"登记供餐方提供的菜单，核对餐次并公示。",
		"到园成品交接":"按公示餐次核对实际接收份数，跟进拒收和补送。",
		"食谱审核": "核对本周菜单、餐次和供餐安排。",
		"准备采购": "根据已审核的食谱核对需求，跟进本周采购申请。",
		"逐餐供餐与日结": "逐日查看实际供餐和厨房记录，完成各供餐日的日结。",
		"周核销": "核齐每日供餐与库存流水，在周食谱中办理厨房周核销。"
	};
	const open = (type, name) => frappe.set_route("Form", type, name);
	const dayNames = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];

	function text(parent, tag, cls, label) {
		return $("<" + tag + ">", {class:cls}).text(label).appendTo(parent);
	}
	function button(parent, label, handler, secondary = false) {
		return $("<button>", {type:"button", class:secondary ? "twt-action twt-secondary" : "twt-action"})
			.text(label).on("click", handler).appendTo(parent);
	}
	function link(parent, type, name, title) {
		return $("<a>", {href:frappe.utils.get_form_link(type, name)}).text(title || name).appendTo(parent);
	}
	function dateParts(iso) {
		const date = new Date(iso + "T12:00:00Z");
		return {month:date.getUTCMonth()+1, day:date.getUTCDate(), weekday:dayNames[date.getUTCDay()]};
	}

	function showScope(frm, data) {
		const doc = frm.doc;
		const scope = frm.fields_dict.scope_summary.$wrapper.empty();
		const idField = frm.fields_dict.task_id.$wrapper.empty();
		if (frm.is_new()) return;
		const hero = $("<header>", {class:"twt-form-head"}).appendTo(scope);
		if (doc.week_start) {
			const date = dateParts(doc.week_start);
			const tile = $("<div>", {class:"twt-date-tile", "aria-label":"供餐周起始日 " + doc.week_start}).appendTo(hero);
			text(tile, "small", "", date.month+"月");
			text(tile, "strong", "", date.day);
			text(tile, "span", "", "供餐周起");
		}
		const lead = $("<div>", {class:"twt-form-lead"}).appendTo(hero);
		const context = $("<div>", {class:"twt-context"}).appendTo(lead);
		text(context, "span", "", doc.company || "每周膳食任务");
		if (data?.canteen_title) link(context, "Tongjianyun Canteen", doc.canteen, data.canteen_title);
		const handover = data?.external && doc.task_kind === "逐餐供餐与日结";
		text(lead, "h2", "", handover ? "到园供餐交接" : (doc.task_kind || "每周膳食任务"));
		const purpose = handover ? "按本周园外菜单核对各餐的到园接收记录。" :
			data?.external && doc.task_kind === "食谱审核" ? "审核供餐方提供的本周菜单，确认各餐的供餐安排。" : purposes[doc.task_kind];
		if (purpose) text(lead, "p", "", purpose);
		if (doc.due_date) {
			const deadline = $("<div>", {class:"twt-deadline"}).appendTo(hero);
			text(deadline, "span", "", "办理截止日");
			const due = dateParts(doc.due_date);
			text(deadline, "strong", "", due.month + "月" + due.day + "日");
			text(deadline, "small", "", due.weekday);
		}
		text(idField, "div", "control-label", "任务编号");
		text(idField, "div", "text-muted", doc.name);
		const field = frm.fields_dict.term_project.$wrapper;
		field.find(".tjy-task-term").remove();
		if (data?.term_title) {
			const title = $("<div>", {class:"tjy-task-term small mb-1"}).prependTo(field.find(".control-input-wrapper"));
			link(title, "Tongjianyun Meal Term Project", doc.term_project, data.term_title);
		}
	}

	function confirmMenu(frm, menu) {
		const dialog = new frappe.ui.Dialog({
			title: "确认本周食谱",
			fields: [{ fieldname: "menu", label: "本周食谱", fieldtype: "Select",
				options: [{ label: "", value: "" }, ...menu.options], reqd: 1,
				description: "同一食堂本周的待办任务将同时关联这份食谱。" }],
			primary_action_label: "确认关联",
			async primary_action(values) {
				if (frm.is_dirty()) await frm.save();
				await frappe.call({ method: "tongjianyun.canteen_ops.task_menus.confirm_menu",
					args: { task: frm.doc.name, meal_week: values.menu } });
				dialog.hide();
				await frm.reload_doc();
			}
		});
		dialog.show();
	}

    async function openPlanningTask(task) {
        const {message} = await frappe.call({method:"tongjianyun.canteen_ops.menu_workflow.open_menu",
            args:{task}, freeze:true});
        return open(weekType, message);
    }

	function weekSection(menu, section) {
		frappe.tjy_week_task_destination = {name:menu.menu, section};
		return open(weekType, menu.menu);
	}

	function progress(parent, done, total, label) {
		if (!total) return;
		$("<progress>", {class:"twt-progress", "aria-label":label, max:total, value:done}).appendTo(parent);
	}

	function showDays(parent, service) {
		if (service.restricted || !service.days?.length) {
			text(parent, "p", "twt-note", service.restricted ? "当前账号无法查看学期供餐安排。" : "本周没有计划供餐日。");
			return;
		}
		const grid = $("<div>", {class:"twt-days", role:"group", "aria-label":"每日供餐记录"}).appendTo(parent);
		for (const day of service.days) {
			const date = dateParts(day.date);
			const tile = day.record ? link(grid, dayType, day.record).empty() : $("<div>").appendTo(grid);
			tile.addClass("twt-day").attr("title", day.date + " · " + day.status);
			text(tile, "span", "twt-day-weekday", date.weekday);
			text(tile, "strong", "", date.month+"月"+date.day+"日");
			text(tile, "small", day.status === "已日结" ? "twt-state twt-done" : "twt-state", day.status);
		}
	}

	function render(frm, panel, data) {
		const doc = frm.doc, kind = doc.task_kind, menu = data.menu;
		const card = $("<section>", {class:"twt-work", "aria-label":"办理进度"}).appendTo(panel);
		const line = $("<div>", {class:"twt-work-line"}).appendTo(card);
		const body = $("<div>", {class:"twt-work-body"}).appendTo(line);
		const workLabel = text(body, "div", "twt-work-label", "当前进度");
		const status = text(body, "h3", "", "");
		const actions = $("<div>", {class:"twt-actions"}).appendTo(line);
		let completed = false;
		if (data.external) {
			const isMenu = ["食谱审核","供餐方菜单公示"].includes(kind);
			completed = isMenu ? data.published : data.total > 0 && data.accepted === data.total;
			status.text(isMenu ? (data.published ? "园外菜单已审核" : "待审核园外菜单") :
				data.total ? "已交接 " + data.accepted + " / " + data.total + " 餐" : "待确定供餐菜单");
			if (!isMenu) progress(body, data.accepted, data.total, "到园交接进度");
			if (!isMenu && data.publication && frappe.model.can_read(handoverType)) {
				button(actions, "查看到园交接", () => frappe.set_route("List", handoverType, {company:doc.company, canteen:doc.canteen, publication:data.publication}));
			}
			if (data.publication) button(actions, "查看供餐菜单", () => open(pubType, data.publication), !isMenu);
			else if (!data.published && (data.can_publish || frappe.model.can_read(pubType))) {
				button(actions, "前往供餐菜单", () => frappe.set_route("List", pubType, {company:doc.company, canteen:doc.canteen, week_start:doc.week_start}));
			}
		} else if (menu.state !== "linked") {
			const labels = {empty:"待编排本周食谱", ambiguous:"待确认食谱归属", unavailable:"园所本周已有其他食堂的食谱",
				restricted:"当前账号无权查看本周食谱", historical:"这项任务没有关联食谱"};
			status.text(labels[menu.state] || "待核对本周食谱");
			if (data.separate && menu.state === "empty" && kind !== "编排周食谱") status.text("等待编排人创建本周食谱");
            if (!doc.docstatus && menu.state === "empty" && menu.can_create &&
                (!data.separate || (kind === "编排周食谱" && doc.assigned_to === frappe.session.user))) {
				button(actions, "编排周食谱", () => data.separate ? openPlanningTask(doc.name) : frappe.new_doc(weekType, menu.defaults));
			} else if (!doc.docstatus && menu.state === "ambiguous" && menu.can_confirm && menu.options.length) {
				button(actions, "确认食谱归属", () => confirmMenu(frm, menu));
			}
		} else {
			const approved = menu.docstatus === 1;
			const source = $("<div>", {class:"twt-source"}).appendTo(body);
			link(source, weekType, menu.menu, menu.title || menu.menu);
			text(source, "span", "twt-state", menuLabels[menu.docstatus]);
			const handoff = data.handoff;
            if (!approved && handoff?.pending && kind === "准备采购") {
                const ready = handoff.weight && handoff.stock;
                status.text(ready ? "已核对，待食谱发布" : "待核对采购需求");
                text(body, "p", "twt-note", (handoff.stock ? "库存已核对" : "库存待核对") +
                    " · " + (handoff.weight ? "采购毛重已确认" : "采购毛重待确认"));
                button(actions, ready ? "查看采购需求" : "核对采购需求", () => weekSection(menu, "procurement"));
            } else if (!approved && handoff) {
                const planning = kind === "编排周食谱";
                const reviewing = kind === "食谱审核";
                completed = planning && handoff.pending;
                status.text(handoff.pending ? (planning ? "已送审，等待审核人" : reviewing ? "待审核本周食谱" : "等待食谱审核通过") :
                    planning ? (handoff.note ? "已退回，请修改后重新送审" : "待完成编排并送审") : "等待编排人送审");
                if (reviewing && handoff.reviewed) status.text(handoff.stock && handoff.weight ? "待发布" : "已审核，待采购核对");
                if (handoff.note) text(body, "p", "twt-note", "退回原因 · " + handoff.note);
                const reviewLabel = handoff.reviewed ? (handoff.stock && handoff.weight ? "确认发布" : "查看审核进度") : "审核本周食谱";
                button(actions, planning && handoff.can_send ? "继续编排" : reviewing && handoff.can_review ? reviewLabel : "查看周食谱",
                    () => planning && handoff.can_send ? openPlanningTask(doc.name) : open(weekType, menu.menu));
            } else if (!approved || ["食谱审核","编排周食谱"].includes(kind)) {
				completed = approved;
				status.text(menu.docstatus === 2 ? "关联食谱已取消" : approved ? "本周食谱已审核" : "待审核本周食谱");
				button(actions, approved ? "查看周食谱" : "打开周食谱", () => open(weekType, menu.menu));
			} else if (kind === "准备采购" && data.procurement) {
				const purchase = data.procurement;
				status.text(purchase.status);
				if (purchase.pending_rows) text(body, "small", "twt-note", purchase.pending_rows + " 行待下单 · " + purchase.next_step);
				completed = Boolean(purchase.complete);
				if (purchase.inquiry) button(actions, "跟进询价", () => frappe.set_route(frappe.tjyMealDesk.inquiryLink(purchase.inquiry)));
				if (purchase.request) button(actions, "打开采购申请", () => open("Material Request", purchase.request));
				else button(actions, "查看采购需求", () => weekSection(menu, "procurement"));
			} else if (kind === "周核销") {
				completed = Boolean(data.reconciled_at);
				status.text(completed ? "本周已核销" : "待办理周核销");
				if (completed) text(body, "small", "twt-note", "核销时间 " + frappe.datetime.str_to_user(data.reconciled_at));
				button(actions, completed ? "查看核销记录" : "前往周核销", () => weekSection(menu, "kitchen"));
			} else if (data.service) {
				const days = data.service.days || [];
				const closed = days.filter(d => d.status === "已日结").length;
				const known = days.length && !days.some(d => d.status === "无查看权限");
				completed = known && closed === days.length;
				status.text(known ? "已日结 " + closed + " / " + days.length + " 天" : "本周供餐安排");
				if (known) progress(body, closed, days.length, "日结进度");
				const today = frappe.datetime.get_today();
				const unfinished = days.filter(d => d.status === "待日结" || d.status === "待建档");
				const next = unfinished.find(d => d.date === today) || unfinished.find(d => d.date < today);
				if (next?.record) button(actions, next.date === today ? "办理今日供餐" : "补办" + dateParts(next.date).weekday + "日结", () => open(dayType, next.record));
				else button(actions, "查看厨房执行", () => weekSection(menu, "kitchen"));
			}
		}
        if (frappe.tjyMealDesk?.openServiceFlow) {
            button(actions, "查看本周供餐总流程", () => frappe.tjyMealDesk.openServiceFlow({doctype:taskType,name:doc.name}), true);
        }
		card.toggleClass("twt-work-complete", Boolean(completed));
		if (completed) workLabel.text("办理结果");
		if (data.service) showDays(card, data.service);
		if (doc.generated_by_term && !doc.docstatus && !frm.is_dirty() && (data.separate || ["食谱审核","准备采购"].includes(kind))) {
			frm.page.set_indicator(completed ? "已办理" : "待办理", completed ? "green" : "orange");
			frm.page.clear_primary_action();
		}
	}

	async function refresh(frm) {
		frappe.require("/assets/tongjianyun/css/weekly_tasks.css");
		const name = frm.doc.name;
		const token = frm.__tjy_menu_token = Symbol();
		const current = () => frm.__tjy_menu_token === token && frm.doc.name === name;
		const panel = frm.fields_dict.menu_panel.$wrapper.empty();
		frm.page.main.toggleClass("twt-form-page", !frm.is_new());
		showScope(frm);
		if (frm.is_new()) return;
		// Keep native fields and their handlers while putting the next action above assignment details.
		const work = panel.closest(".form-section")[0];
		const assignment = frm.fields_dict.assigned_to.$wrapper.closest(".form-section")[0];
		if (work?.parentElement && work.parentElement === assignment?.parentElement && work.nextElementSibling !== assignment) {
			assignment.before(work);
		}
		if (frm.is_dirty()) { text(panel, "p", "twt-note", "保存任务后更新办理信息。"); return; }
		text(panel, "p", "twt-note", "正在读取办理进度…");
		try {
			const {message} = await frappe.call({method:"tongjianyun.canteen_ops.weekly_task_form.get_context", type:"GET", args:{task:name}});
			if (!current()) return;
			showScope(frm, message);
			render(frm, panel.empty(), message);
		} catch {
			if (!current()) return;
			text(panel.empty(), "p", "twt-note", "办理进度暂时无法读取。");
			button(panel, "重新加载", () => refresh(frm));
		}
	}
	frappe.ui.form.on(taskType, {setup(frm) {
		frm.set_query("canteen", () => ({filters:{company:frm.doc.company, disabled:0}}));
		frm.set_query("term_project", () => ({filters:{company:frm.doc.company, canteen:frm.doc.canteen, docstatus:1}}));
	}, refresh, company:refresh, canteen:refresh, week_start:refresh, term_project:refresh, task_kind:refresh});
})();
