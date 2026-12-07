(() => {
	const doctype = "Tongjianyun Meal Term Project";
	const weekType = "Meal Planning Week";
	const dayType = "Meal Kitchen Day";
	const indoor = {
		"编排周食谱": "menu_planner", "食谱审核": "menu_reviewer", "准备采购": "procurement_owner",
		"逐餐供餐与日结": "kitchen_owner", "周核销": "week_close_owner",
	};
	const outdoor = {"供餐方菜单公示": "outside_menu_owner", "到园成品交接": "outside_delivery_owner"};
	const assignmentFields = {...indoor, ...outdoor};

	const basicFields = ["project_title", "company", "canteen", "responsible_user"];
	const stepDetails = [
		["填写项目信息", "输入项目名称，选择园所、食堂和负责人。"],
		["设置关联与时间", "填写执行周期，按需关联班级和管理项目，并安排任务分工。"],
		["完成创建", "创建后在「每周任务」查看供餐周和各岗位的安排。"],
	];
	const sectionIcons = {basics: "notepad-text", dates_section: "calendar-days", advanced_settings: "layout-grid"};
	const fieldDecorations = {
		project_title: [null, "请输入项目名称"],
		company: ["building-2", "选择园所"],
		canteen: ["utensils", "选择食堂"],
		responsible_user: ["user-round", "选择项目负责人"],
		from_date: ["calendar-days", "选择开始日期"],
		to_date: ["calendar-days", "选择结束日期"],
		target_group: ["layers", "选择适用班级"],
		age_band: ["users-round", "填写适用年龄组"],
		management_project: ["link", "选择 ERPNext 项目"],
		remarks: [null, "补充项目说明、供餐安排等信息（可选）"],
	};
	const canEdit = frm => frm.doc.docstatus === 0 && !frm.read_only &&
		(frm.is_new() ? frm.perm?.[0]?.create : frm.perm?.[0]?.write);
	const canSubmit = frm => canEdit(frm) && frm.perm?.[0]?.submit && !frm.toolbar.has_workflow();
	const termIcon = name => $('<span class="tjy-term-icon" aria-hidden="true">').html(frappe.utils.icon(name, "md"));

	function currentAssignments(frm) {
		const assignment = frm.__term_assignment_mode;
		return frm.doc.canteen && assignment?.canteen === frm.doc.canteen ? assignment.fields : null;
	}

	function renderSteps(frm) {
		const pane = frm.$wrapper.find(".tjy-term-details");
		const step = frm.doc.docstatus === 1 ? 2 : basicFields.every(field => frm.doc[field]) ? 1 : 0;
		pane.find("[data-tjy-term-step]").each((_, item) => {
			const index = Number(item.dataset.tjyTermStep);
			const done = frm.doc.docstatus === 1 || (frm.doc.docstatus === 0 && index < step);
			const active = frm.doc.docstatus === 0 && index === step;
			$(item).toggleClass("is-complete", done).attr("aria-current", active ? "step" : null);
			$(item).children(".tjy-term-number").text(done ? "✓" : index + 1);
		});
		const fields = currentAssignments(frm);
		const count = fields?.filter(field => !frm.doc[field]).length;
		pane.find(".tjy-term-assignment-status").text(!frm.doc.canteen ? "请先选择食堂" :
			frm.doc.docstatus !== 0 ? "" : count === undefined ? "" : count ? "待分配 " + count + " 项" : "已分配");
	}

	function saveDraft(frm, btn, done) {
		if (!frm.is_new() && !frm.is_dirty()) {
			if (done) done();
			else frappe.show_alert("草稿已保存");
			return;
		}
		return frm.save("Save", result => {
			if (!result?.exc && done) frappe.after_ajax(() => {
				if (cur_frm === frm && frm.doc.docstatus === 0 && !frm.is_new() && !frm.is_dirty()) done();
			});
		}, btn);
	}

	async function createProject(frm, btn) {
		if (!canSubmit(frm)) return;
		const doc = frm.doc;
		if (basicFields.every(field => doc[field]) && doc.from_date && doc.to_date && doc.from_date <= doc.to_date) {
			if (!currentAssignments(frm)) await showAssignmentFields(frm);
			if (cur_frm !== frm || frm.doc !== doc) return;
			const fields = currentAssignments(frm);
			const missing = fields?.find(field => !doc[field]);
			const sameReviewer = fields?.includes("menu_reviewer") && doc.menu_planner === doc.menu_reviewer;
			if (missing || sameReviewer) {
				frm.$wrapper.find(".tjy-term-tasks").prop("open", true);
				const field = missing || "menu_reviewer";
				frm.scroll_to_field(field);
				frm.fields_dict[field].$input?.trigger("focus");
				frappe.show_alert({message: missing ? "请先完成任务分工。" : "食谱编排与审核须由不同账号负责。", indicator: "orange"});
				return;
			}
		}
		saveDraft(frm, btn, () => frm.savesubmit(btn));
	}

	function renderProjectForm(frm) {
		const sections = frm.layout.sections_dict;
		const $basics = sections.basics?.wrapper;
		if (!$basics?.length) return;
		const $pane = $basics.closest(".tab-pane");
		if (!$pane.length) return;
		frm.$wrapper.addClass("tjy-term-form");

		if (!$pane.hasClass("tjy-term-details")) {
			$pane.addClass("tjy-term-details");
			const header = $('<header class="tjy-term-banner">').prependTo($pane);
			const identity = $('<div class="tjy-term-identity">').appendTo(header);
			$('<span class="tjy-term-art tjy-term-grains" aria-hidden="true">').appendTo(identity);
			const copy = $("<div>").appendTo(identity);
			$("<h2>").appendTo(copy);
			$("<p>").appendTo(copy);
			const steps = $('<ol class="tjy-term-steps" aria-label="创建进度">').appendTo(header);
			const body = $('<div class="tjy-term-body">').insertAfter(header);
			const fields = $('<div class="tjy-term-fields">').appendTo(body);
			const guide = $('<aside class="tjy-term-guide" aria-label="操作指引">').appendTo(body);
			$('<span class="tjy-term-art tjy-term-clipboard" aria-hidden="true">').appendTo(guide);
			$("<h3>").text("操作指引").appendTo(guide);
			const instructions = $("<ol>").appendTo(guide);
			stepDetails.forEach(([title, description], index) => {
				const step = $("<li>").attr("data-tjy-term-step", index).appendTo(steps);
				$('<span class="tjy-term-number" aria-hidden="true">').appendTo(step);
				$("<span>").text(title).appendTo(step);
				const item = $("<li>").attr("data-tjy-term-step", index).appendTo(instructions);
				$('<span class="tjy-term-number" aria-hidden="true">').appendTo(item);
				const detail = $("<div>").appendTo(item);
				$("<strong>").text(title).appendTo(detail);
				$("<p>").text(description).appendTo(detail);
			});

			for (const [field, symbol] of Object.entries(sectionIcons)) {
				sections[field].wrapper.appendTo(fields).children(".section-head").prepend(termIcon(symbol));
			}
			sections.service_details.wrapper.appendTo(fields);
			const tasks = $('<details class="tjy-term-tasks">').appendTo(fields);
			const summary = $("<summary>").appendTo(tasks);
			summary.append(termIcon("list-checks"), $("<strong>").text("任务分工与每周安排"),
				$('<span class="tjy-term-assignment-status">'), termIcon("chevron-down"));
			for (const field of ["task_assignments", "preview_section"]) {
				sections[field].wrapper.appendTo(tasks);
			}
			sections.revision_section.wrapper.appendTo(fields);
			$('<footer class="tjy-term-actions">').appendTo($pane);
		}

		$pane.find(".tjy-term-identity h2").text(frm.is_new() ? "新建学期膳食项目" : "学期膳食项目");
		$pane.find(".tjy-term-identity p").text(frm.doc.docstatus === 1 ? "项目已创建，可在「每周任务」查看办理进度。" :
			frm.doc.docstatus === 2 ? "项目已取消。" : "关联食堂和负责人，设置执行周期与每周任务。");
		for (const [name, [symbol, placeholder]] of Object.entries(fieldDecorations)) {
			const field = frm.fields_dict[name];
			const input = field.$input;
			input?.attr("placeholder", placeholder);
			if (!symbol) continue;
			const wrapper = field.$wrapper.find(".control-input-wrapper").first();
			if (!wrapper.children(".tjy-term-icon").length) wrapper.prepend(termIcon(symbol));
		}
		const remarks = frm.fields_dict.remarks.$input?.filter("textarea");
		if (remarks?.length) {
			let count = remarks.next(".tjy-term-count");
			if (!count.length) count = $('<span class="tjy-term-count">').insertAfter(remarks);
			const update = () => count.text((remarks.val() || "").length + " / 500");
			remarks.attr("maxlength", 500).off("input.tjyTerm").on("input.tjyTerm", update);
			update();
		}
		const actions = $pane.children(".tjy-term-actions").empty();
		const guided = canEdit(frm) && !frm.toolbar.has_workflow();
		actions.toggleClass("is-visible", guided);
		if (guided) {
			button(actions, "保存草稿", e => saveDraft(frm, e.currentTarget), "tjy-term-secondary");
			if (canSubmit(frm)) {
				button(actions, "创建项目", e => createProject(frm, e.currentTarget), "tjy-term-primary").prepend(termIcon("check"));
			}
		}
		renderSteps(frm);
	}

	async function call(method, frm, type = "GET") {
		const response = await frappe.call({
			method: `tongjianyun.canteen_ops.term_projects.${method}`,
			args: { term_project: frm.doc.name }, type, freeze: type === "POST",
		});
		if (response.exc || !response.message) throw new Error("学期项目操作失败。");
		return response.message;
	}

	function openForm(doctype, name) {
		return () => frappe.set_route("Form", doctype, name);
	}

	const weeklyTask = "Tongjianyun Meal Weekly Task";
	const proofs = {"编排周食谱":"编排人安排本周餐次、核对人数并送审。", "食谱审核":"由独立审核人提交周食谱。",
        "准备采购":"采购申请已审核，或本周无需采购。", "逐餐供餐与日结":"各供餐日均已日结。", "周核销":"厨房周核销已完成。",
        "供餐方菜单公示":"本周供餐方菜单已公示。", "到园成品交接":"按餐核对接收份数，拒收或缺餐须补办。"};
	const pageSize = 6;

	function button($parent, label, handler, style = "btn-default") {
		return $("<button>", { type: "button", class: `btn btn-xs ${style} mr-2` })
			.text(label).on("click", handler).appendTo($parent);
	}

	function userQuery(frm, kind) {
		return {
			query: "tongjianyun.canteen_ops.term_assignments.eligible_users",
			filters: {company: frm.doc.company, kind, term_project: frm.is_new() ? null : frm.doc.name},
		};
	}

	function assignedUser(doc, kind) {
		return doc[assignmentFields[kind]] || (doc.docstatus === 1 ? doc.responsible_user : "");
	}

	function refreshAssignees(frm) {
		frm.fields_dict.week_progress?.$wrapper.find("[data-tjy-assignee]").each(function () {
			$(this).text(assignedUser(frm.doc, this.dataset.tjyAssignee) || "待选择责任人");
		});
	}

	async function showAssignmentFields(frm) {
		const {doc} = frm;
		const canteen = doc.canteen;
		renderSteps(frm);
		if (!canteen) {
			frm.toggle_display(Object.values(assignmentFields), false);
			return;
		}
		const {message} = await frappe.db.get_value("Tongjianyun Canteen", canteen, "service_mode");
		if (frm.doc !== doc || doc.canteen !== canteen || !message) return;
		const fields = message.service_mode === "园外供餐" ? outdoor : indoor;
		frm.toggle_display(Object.values(assignmentFields).filter(field => !Object.values(fields).includes(field)), false);
		const visible = Object.values(fields);
		frm.toggle_display(visible, true);
		frm.__term_assignment_mode = {canteen, fields: visible};
		renderSteps(frm);
	}

	function transfer(frm, kinds) {
		const doc = frm.doc;
		const dialog = new frappe.ui.Dialog({
			title: "批量转交每周任务",
			fields: [
				{fieldtype: "HTML", fieldname: "guide"},
				...kinds.map(kind => ({
					fieldtype: "Link", fieldname: assignmentFields[kind], options: "User", label: kind,
					description: "当前安排：" + frappe.utils.escape_html(assignedUser(doc, kind)),
					get_query: () => userQuery(frm, kind),
				})),
			],
			primary_action_label: "确认转交",
			async primary_action(values) {
				const assignments = Object.fromEntries(kinds
					.filter(kind => values[assignmentFields[kind]])
					.map(kind => [kind, values[assignmentFields[kind]]]));
				if (!Object.keys(assignments).length) return frappe.msgprint("至少为一类任务选择新责任人。");
				dialog.disable_primary_action();
				try {
					const {message} = await frappe.call({
						method: "tongjianyun.canteen_ops.term_assignments.transfer", type: "POST",
						args: {term_project: doc.name, modified: doc.modified, assignments: JSON.stringify(assignments)},
					});
					dialog.hide();
					const result = $("<ul>", {class: "pl-4 mb-0"});
					for (const kind of Object.keys(assignments)) {
						$("<li>").text(`${kind} · 转交 ${message.changed[kind]} 项，原责任人保留 ${message.preserved[kind]} 项`).appendTo(result);
					}
					frappe.msgprint({title: "任务分工已更新", message: result.prop("outerHTML"), indicator: "green"});
					await frm.reload_doc();
				} finally {
					dialog.enable_primary_action();
				}
			},
		});
		dialog.fields_dict.guide.$wrapper.append($("<p>", {class: "text-muted"}).text(
			"选择要调整的任务类型。系统更新后续分工，并转交可接手的任务。已办理和已送审的食谱环节保留原责任人。"
		));
		dialog.show();
	}

	function openDays(row) {
		if (row.kitchen_days?.length === 1) return openForm(dayType, row.kitchen_days[0]);
		if (!row.kitchen_days?.length) return null;
		return () => {
			frappe.route_options = { name: ["in", row.kitchen_days] };
			frappe.set_route("List", dayType);
		};
	}

	function drawWeeks(frm, $panel, weeks, draft, page = 0) {
		$panel.empty();
		const first = page * pageSize;
		const pageRows = weeks.slice(first, first + pageSize);
		if (!pageRows.length) {
			$panel.text("所选日期内没有供餐周。");
			return;
		}
		const completed = weeks.filter(row => row.steps.every(step => step.complete)).length;
		$("<p>", { class: "text-muted mb-2" }).text(draft ? "预计截止日" : `已完成 ${completed} / ${weeks.length} 周`).appendTo($panel);
		const $table = $("<table>", { class: "table table-sm", "aria-label": "每周膳食任务" })
			.appendTo($("<div>", { class: "table-responsive" }).appendTo($panel));
		const $head = $("<tr>").appendTo($("<thead>").appendTo($table));
		["供餐周", ...pageRows[0].steps.map(s => s.kind)].forEach(label => {
			const $column = $("<th>", {scope: "col", class: "text-nowrap"}).text(label).appendTo($head);
			if (draft && assignmentFields[label]) {
				$("<div>", {class: "small text-muted font-weight-normal", "data-tjy-assignee": label}).appendTo($column);
			}
		});
		const $body = $("<tbody>").appendTo($table);
		const $detail = $("<div>", { class: "mt-3", role: "status" });
		pageRows.forEach((row, i) => {
			const $line = $("<tr>").appendTo($body);
			const title = `第 ${first + i + 1} 周`;
			const $week = $("<th>", { scope: "row", class: "text-nowrap" }).text(title).appendTo($line);
			$("<div>", { class: "text-muted small" }).text(row.first.slice(5) + " 至 " + row.last.slice(5)).appendTo($week);
			row.steps.forEach(step => {
				const $cell = $("<td>", { class: "align-middle text-nowrap" }).appendTo($line);
				const label = draft ? step.due.slice(5) : step.status;
				const $btn = button($cell, label, () => {
					$detail.empty();
					$("<strong>").text(title + " · " + step.kind).appendTo($detail);
					$("<div>", { class: "my-1" }).text(`责任人　${step.assigned_to || assignedUser(frm.doc, step.kind) || "待选择"}　　截止　${step.due}`).appendTo($detail);
					$("<p>", { class: "text-muted mb-2" }).text(proofs[step.kind]).appendTo($detail);
					if (step.task) button($detail, "打开每周任务", openForm(weeklyTask, step.task));
					if (row.week) button($detail, "打开周食谱", openForm(weekType, row.week));
					if (step.kind === "准备采购" && row.request) button($detail, "打开采购申请", openForm("Material Request", row.request));
					if (step.kind === "逐餐供餐与日结" && openDays(row)) button($detail, "查看日结", openDays(row));
				}, step.complete ? "btn-success" : "btn-default");
				$btn.attr("aria-label", title + " " + step.kind + " " + label);
			});
		});
		if (weeks.length > pageSize) {
			const $pager = $("<div>", { class: "d-flex align-items-center" }).appendTo($panel);
			$("<span>", { class: "text-muted mr-auto" }).text(`第 ${first + 1}–${first + pageRows.length} 周，共 ${weeks.length} 周`).appendTo($pager);
			button($pager, "上一页", () => drawWeeks(frm, $panel, weeks, draft, page - 1)).prop("disabled", !page);
			button($pager, "下一页", () => drawWeeks(frm, $panel, weeks, draft, page + 1)).prop("disabled", first + pageRows.length >= weeks.length);
		}
		$detail.appendTo($panel);
		refreshAssignees(frm);
	}

	async function refresh(frm) {
		const $container = frm.fields_dict.week_progress?.$wrapper;
		const $summary = frm.fields_dict.task_summary?.$wrapper;
		if (!$container?.length || !$summary?.length) return;
		const $panel = $("<div>").appendTo($container.empty());
		const $bar = $("<div>", { class: "d-flex align-items-center flex-wrap my-2" }).appendTo($summary.empty());
		const message = text => { $bar.text(text); $panel.text(text); };
		const doc = frm.doc;
		const draft = doc.docstatus === 0;
		if (draft && !(doc.company && doc.from_date && doc.to_date)) {
			message("选择园所和起止日期后可预览每周任务。");
			return;
		}
		if (draft && doc.from_date > doc.to_date) {
			message("结束日期须晚于或等于起始日期。");
			return;
		}
		message("正在读取每周任务…");
		try {
			const data = draft ? (await frappe.call({ method: "tongjianyun.canteen_ops.term_schedule.preview", type: "GET",
				args: { company: doc.company, from_date: doc.from_date, to_date: doc.to_date, holiday_list: doc.service_holiday_list || null, canteen: doc.canteen || null } })).message :
				await call("progress", frm);
			if (frm.doc !== doc || !$panel.parent().length) return;
			const count = draft ? data.weeks.reduce((n, w) => n + w.steps.length, 0) : data.task_count;
			$bar.empty();
			$("<span>", { class: "mr-3" }).text(`${data.weeks.length} 个供餐周 · ${draft ? "预计生成" : "每周任务"} ${count} 项`).appendTo($bar);
			button($bar, "查看每周安排", () => frm.layout.select_tab("week_progress_section"), "btn-link");
			if (data.may_transfer && frm.perm?.[0]?.write && frm.perm?.[0]?.submit && data.weeks.length) {
				const kinds = data.weeks[0].steps.map(step => step.kind).filter(kind => assignmentFields[kind]);
				frm.remove_custom_button("批量转交任务");
				frm.add_custom_button("批量转交任务", () => transfer(frm, kinds));
			}
			drawWeeks(frm, $panel, data.weeks, draft);
			if (data.project) frm.add_custom_button("打开管理项目", openForm("Project", data.project));
		} catch {
			if (frm.doc !== doc || !$panel.parent().length) return;
			message("读取每周任务失败。");
			button($panel, "重试", () => refresh(frm));
		}
	}

	async function updateProject(frm, method, message) {
		if (frm.is_dirty()) return frappe.msgprint("请先保存表单修改。");
		await call(method, frm, "POST");
		frappe.show_alert(message);
		await frm.reload_doc();
	}

	frappe.ui.form.on(doctype, {
		...Object.fromEntries(Object.values(assignmentFields).map(field => [field, frm => {
			refreshAssignees(frm);
			renderSteps(frm);
		}])),
		project_title: renderSteps,
		responsible_user: renderSteps,
		setup(frm) {
			frm.set_query("management_project", () => ({
				filters: { company: frm.doc.company, status: ["!=", "Cancelled"] },
			}));
			for (const [kind, field] of Object.entries(assignmentFields)) {
				frm.set_query(field, () => userQuery(frm, kind));
			}
		},
		async management_project(frm) {
			if (!frm.is_new() || !frm.doc.management_project) return;
			const { name, management_project: project } = frm.doc;
			const { message } = await frappe.db.get_value("Project", project, [
				"project_name", "expected_start_date", "expected_end_date",
			]);
			if (!message || frm.doc.name !== name || frm.doc.management_project !== project) return;
			const defaults = {};
			if (!frm.doc.project_title && message.project_name) defaults.project_title = message.project_name;
			if (!frm.doc.from_date && message.expected_start_date) defaults.from_date = message.expected_start_date;
			if (!frm.doc.to_date && message.expected_end_date) defaults.to_date = message.expected_end_date;
			await frm.set_value(defaults);
		},
		canteen(frm) {
			return Promise.all([showAssignmentFields(frm), refresh(frm)]);
		},
		company(frm) {
			renderSteps(frm);
			return refresh(frm);
		},
		on_submit(frm) {
			frm.layout.select_tab("week_progress_section");
		},
		from_date: refresh,
		to_date: refresh,
		service_holiday_list: refresh,
		refresh(frm) {
			renderProjectForm(frm);
			showAssignmentFields(frm);
			const state = frm.doc.name + "/" + frm.doc.docstatus;
			if (frm.doc.docstatus === 1 && frm.__term_view !== state && window.location.hash !== "#term_details") {
				frm.layout.select_tab("week_progress_section");
			}
			frm.__term_view = state;
			if (canSubmit(frm) && frm.toolbar.get_action_status() === "Submit") {
				frm.page.set_primary_action("创建项目", () => createProject(frm), "check");
			}
            if (frm.doc.docstatus === 1 && !frm.doc.separate_week_tasks && frm.perm?.[0]?.submit && frm.perm?.[0]?.write) {
                frm.add_custom_button("启用分岗办理", () => frappe.prompt(
                    {fieldname:"reviewer", fieldtype:"Link", options:"User", label:"园内食谱审核人", description:"园内供餐请选择独立审核人；园外供餐可留空。"},
                    async ({reviewer}) => {
                        await frappe.call({method:"tongjianyun.canteen_ops.term_projects.enable_week_handoff",
                            args:{term_project:frm.doc.name,reviewer},freeze:true});
                        await frm.reload_doc();
                    }, "启用分岗办理", "确认启用"));
            }
			if (frm.doc.docstatus === 1 && frm.perm?.[0]?.write) {
				if (frm.doc.management_project) {
					frm.add_custom_button("同步管理项目任务", () => updateProject(frm, "sync_management_tasks", "管理项目任务已同步"));
				} else if (frappe.boot.user.can_create?.includes("Project") || frappe.session.user === "Administrator") {
					frm.add_custom_button("生成并关联管理项目", () => updateProject(frm, "create_project", "管理项目已关联"));
				}
			}
			return refresh(frm);
		},
	});
})();
