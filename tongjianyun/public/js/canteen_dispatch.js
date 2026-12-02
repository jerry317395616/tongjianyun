(() => {
	const dispatch = "Tongjianyun Canteen Purchase Dispatch";
	const request = "Material Request";
	const rfq = "Request for Quotation";
	const prefix = "tongjianyun.canteen_ops.ui.";
	const open = (type, name) => type === rfq ? frappe.set_route(frappe.tjyMealDesk.inquiryLink(name)) : frappe.set_route("Form", type, name);
	const text = (parent, tag, css, value) =>
		$("<" + tag + ">", {class: css}).text(value).appendTo(parent);
	const button = (parent, css, label, click) =>
		$("<button>", {type: "button", class: css}).text(label).on("click", click).appendTo(parent);

	function link(parent, type, name, title, css) {
		return $("<a>", {class: css, href: frappe.utils.get_form_link(type, name)})
			.text(title).on("click", function (event) {
				if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
				event.preventDefault();
				return open(type, name);
			}).appendTo(parent);
	}

	function dateLabel(value) {
		if (!value) return "—";
		const [, month, day] = value.split("-");
		return Number(month) + " 月 " + Number(day) + " 日";
	}

	function timeLabel(value) {
		if (!value) return "—";
		return dateLabel(value.split(" ")[0]) + " " + value.slice(11, 16);
	}

	function showInquiries(rows) {
		if (rows.length === 1) return open(rfq, rows[0].name);
		const choices = rows.map(row => ({
			value: row.name, label: row.name + (row.docstatus ? " · 已提交" : " · 草稿")
		}));
		const dialog = new frappe.ui.Dialog({
			title: "本次采购的询价单",
			fields: [{fieldname: "inquiry", label: "询价单", fieldtype: "Select",
				options: choices, default: rows[0].name, reqd: 1}],
			primary_action_label: "打开询价单",
			primary_action({inquiry}) {
				dialog.hide();
				return open(rfq, inquiry);
			}
		});
		dialog.show();
	}

	async function startInquiry(frm, separate = false) {
		if (frm.tjyStartingInquiry) return;
		const name = frm.doc.name;
		frm.tjyStartingInquiry = true;
		try {
			if (!separate) {
				const existing = await frappe.xcall(prefix + "dispatch_quotations", {name}, "GET");
				if (frappe.get_route().at(-1) !== name) return;
				if (existing.length) return showInquiries(existing);
			}
			if (!frappe.model.can_create(rfq) || frappe.boot.read_only) {
				return frappe.msgprint("当前账号无法新建询价，请由采购受理人办理。");
			}
			const result = await frappe.call({
				method: "erpnext.stock.doctype.material_request.mapper.make_request_for_quotation",
				args: {source_name: frm.doc.material_request}, freeze: true
			});
			if (frappe.get_route().at(-1) !== name) return;
			if (!result.message?.items?.length) return frappe.msgprint("这张采购申请已没有剩余的待订货明细。");
			const [draft] = frappe.model.sync(result.message);
			return open(rfq, draft.name);
		} finally {
			frm.tjyStartingInquiry = false;
		}
	}

	function hero(panel, doc, data) {
		const head = $("<header>", {class: "tjy-dispatch-hero"}).appendTo(panel);
		text(head, "div", "tjy-dispatch-place", data.links.canteen?.title || doc.canteen || doc.company);
		const title = $("<div>", {class: "tjy-dispatch-title"}).appendTo(head);
		text(title, "h2", "", "采购申请下发");
		text(title, "span", "tjy-dispatch-status", ["待下发", "已下发", "已取消"][doc.docstatus]);
		text(head, "p", "", "把已审核的食材需求交给采购受理人，由受理人安排询价和下单。");
	}

	function progress(panel, state, hasInquiry) {
		const list = $("<ol>", {class: "tjy-dispatch-progress", "aria-label": "采购办理进度"}).appendTo(panel);
		const stages = [
			["申请审核", "采购申请已提交", "done"],
			["采购下发", ["待采购审核员确认", "已交给采购受理人", "下发已取消"][state],
				["current", "done", "cancelled"][state]],
			["询价与下单", state === 1 ? (hasInquiry ? "已生成询价单" : "采购受理人接手") : "下发后由受理人办理",
				state === 1 ? "current" : ""]
		];
		for (const [title, detail, position] of stages) {
			const step = $("<li>", {class: position}).appendTo(list);
			if (position === "current") step.attr("aria-current", "step");
			text(step, "span", "tjy-dispatch-step-mark", {done: "✓", current: "→", cancelled: "×"}[position] || "·")
				.attr("aria-hidden", "true");
			const words = $("<div>").appendTo(step);
			text(words, "strong", "", title);
			text(words, "small", "", detail);
		}
	}

	function card(parent, title) {
		const section = $("<section>", {class: "tjy-dispatch-card"}).appendTo(parent);
		const head = $("<header>", {class: "tjy-dispatch-card-head"}).appendTo(section);
		text(head, "h3", "", title);
		return {section, head};
	}

	function overview(parent, doc, detail, duePassed) {
		const {section, head} = card(parent, "本次采购");
		if (detail) link(head, request, doc.material_request, "查看采购申请 ›", "tjy-dispatch-link");
		const metrics = $("<dl>", {class: "tjy-dispatch-metrics"}).appendTo(section);
		for (const [label, value, extra, overdue] of [
			["采购明细", detail ? detail.row_count + " 行" : "—", detail ? detail.item_count + " 种食材" : ""],
			["建议下单", dateLabel(doc.order_by)],
			["最早到货需求", dateLabel(doc.needed_by), "", duePassed]
		]) {
			const cell = $("<div>").appendTo(metrics);
			text(cell, "dt", "", label);
			const total = text(cell, "dd", overdue ? "is-overdue" : "", value);
			if (extra) text(total, "small", "", extra);
		}
		if (!detail) {
			text(section, "p", "tjy-dispatch-limited", "当前账号可查看下发信息，采购明细由有权限的岗位核对。");
			return;
		}
		if (!detail.preview.length) return;
		const table = $("<table>", {"aria-label": "采购明细预览"}).appendTo(section);
		const headings = $("<tr>").appendTo($("<thead>").appendTo(table));
		for (const name of ["食材", "申请量", "需求日期"]) text(headings, "th", "", name).attr("scope", "col");
		const rows = $("<tbody>").appendTo(table);
		for (const line of detail.preview) {
			const row = $("<tr>").appendTo(rows);
			text(row, "td", "", line.title);
			const qty = Number(line.quantity).toLocaleString("zh-CN", {
				minimumFractionDigits: line.precision, maximumFractionDigits: line.precision
			});
			text(row, "td", "", qty + (line.unit ? " " + __(line.unit) : ""));
			text(row, "td", "", dateLabel(line.date));
		}
	}

	function basis(parent, frm, data) {
		const doc = frm.doc;
		const {section, head} = card(parent, "下发依据");
		const details = frm.layout.wrapper;
		const fieldsOpen = frm.tjyDispatchDetails === doc.name;
		details.toggleClass("tjy-dispatch-details-open", fieldsOpen);
		const toggle = button(head, "tjy-dispatch-link", fieldsOpen ? "收起单据详情" : "查看单据详情", function () {
			const visible = !details.hasClass("tjy-dispatch-details-open");
			frm.tjyDispatchDetails = visible ? doc.name : null;
			details.toggleClass("tjy-dispatch-details-open", visible);
			toggle.attr("aria-expanded", String(visible)).text(visible ? "收起单据详情" : "查看单据详情");
			if (visible) frm.layout.page[0]?.scrollIntoView({block: "start"});
		});
		toggle.attr("aria-expanded", String(fieldsOpen));
		const facts = $("<dl>", {class: "tjy-dispatch-facts"}).appendTo(section);
		const entries = [
			["周食谱", doc.meal_week, "Meal Planning Week", data.links.meal_week],
			["来源采购申请", doc.material_request, request, {readable: !!data.request}],
			["执行规则", doc.policy, "Tongjianyun Canteen Policy", data.links.policy],
			["采购模式", doc.procurement_mode],
		];
		if (doc.meal_adjustment) entries.push(["来源单餐变更", doc.meal_adjustment, "Meal Plan Adjustment", data.links.meal_adjustment]);
		for (const [label, value, doctype, item] of entries) {
			const wrap = $("<div>").appendTo(facts);
			text(wrap, "dt", "", label);
			const [from, to] = item?.period || [];
			const title = from && to ? dateLabel(from) + " – " + dateLabel(to) : item?.title || value || "—";
			const val = $("<dd>").appendTo(wrap);
			if (item?.readable && value) link(val, doctype, value, title).attr("title", value);
			else val.text(title);
		}
	}

	function nextAction(frm, data, inquiries) {
		const state = frm.doc.docstatus;
		if (state === 2) return ["下发已取消", "请从采购申请查看后续下发记录。"];
		if (state === 0) {
			const canSubmit = frm.toolbar.get_action_status() === "Submit";
			if (canSubmit && data.request && !data.request.order_closed) return [
				"确认采购下发", "核对采购明细和受理人。确认后，受理人将在工作台收到采购待办。",
				"确认下发", event => {
					if (frm.is_dirty()) return frappe.msgprint("请先保存单据中的修改，再确认下发。");
					return frm.savesubmit(event.currentTarget);
				}
			];
			return ["等待采购审核员下发", "采购审核员核对明细并确认后，采购受理人就能接手。"];
		}
		if (inquiries.length) return [
			"下一步 · 核对询价", "查看已建立的询价单，继续跟进供应商报价。",
			"查看食材询价单", () => startInquiry(frm)
		];
		if (data.request?.order_closed) return ["采购申请已办结或停止", "从采购申请查看订单和处理情况。"];
		if (data.request && frappe.model.can_create(rfq) && !frappe.boot.read_only) return [
			"下一步 · 食材询价", "按这批食材生成询价单，向供应商询价。收到报价后，再确认采购订单。",
			"生成食材询价单", () => startInquiry(frm)
		];
		return ["下一步 · 食材询价", "由采购受理人从工作台办理询价。"];
	}

	function handoff(parent, frm, data, inquiries) {
		const doc = frm.doc;
		const [title, explanation, action, execute] = nextAction(frm, data, inquiries);
		const section = $("<section>", {class: "tjy-dispatch-card tjy-dispatch-handoff"}).appendTo(parent);
		const intro = $("<header>").appendTo(section);
		text(intro, "h3", "", title);
		text(intro, "p", "", explanation);
		const body = $("<div>", {class: "tjy-dispatch-handoff-body"}).appendTo(section);
		const owner = $("<div>", {class: "tjy-dispatch-owner"}).appendTo(body);
		const ownerName = data.assignee || doc.assigned_to;
		text(owner, "span", "tjy-dispatch-avatar", ownerName?.trim()?.[0] || "—").attr("aria-hidden", "true");
		const person = $("<div>").appendTo(owner);
		text(person, "small", "", "采购受理人");
		text(person, "strong", "", ownerName || "待执行规则确定");
		if (action) {
			const primary = button(body, "btn tjy-dispatch-primary", action, execute);
			$("<span>", {"aria-hidden": "true", text: "→"}).prependTo(primary);
		}
		if (inquiries.length && data.request && !data.request.order_closed && frappe.model.can_create(rfq)
			&& !frappe.boot.read_only && doc.docstatus === 1) {
			button(body, "tjy-dispatch-link tjy-dispatch-alternate", "另建询价单", () => startInquiry(frm, true));
		}
		const footer = $("<div>", {class: "tjy-dispatch-handoff-footer"}).appendTo(body);
		text(footer, "span", "", doc.docstatus ? "下发时间" : "受理人来源");
		text(footer, "strong", "", doc.docstatus ? timeLabel(doc.dispatched_at) : "按本园采购规则带入");
		if (!data.due_passed || data.request?.order_closed || doc.docstatus === 2) return;
		const note = $("<aside>", {class: "tjy-dispatch-note"}).appendTo(parent);
		text(note, "strong", "", "到货时间需确认");
		text(note, "p", "", "最早到货需求为 " + dateLabel(doc.needed_by) + "，询价时请与供应商确认实际到货时间。");
	}

	frappe.ui.form.on(dispatch, {
		async refresh(frm) {
			const wrapper = frm.layout.wrapper;
			wrapper.removeClass("tjy-dispatch-layout tjy-dispatch-details-open").children(".tjy-dispatch-panel").remove();
			if (frm.is_new()) return;
			const doc = frm.doc;
			const [data] = await Promise.all([
				frappe.xcall(prefix + "dispatch_overview", {name: doc.name}, "GET"),
				frappe.require("/assets/tongjianyun/css/canteen_dispatch.css")
			]);
			if (frm.doc !== doc || frappe.get_route().at(-1) !== doc.name) return;
			const inquiries = data.inquiries || [];
			const panel = $("<section>", {class: "tjy-dispatch-panel", "aria-label": "采购申请下发"})
				.addClass("tjy-dispatch-state-" + doc.docstatus)
				.insertBefore(wrapper.children(".form-page").first());
			wrapper.addClass("tjy-dispatch-layout");
			hero(panel, doc, data);
			progress(panel, doc.docstatus, inquiries.length > 0);
			const grid = $("<div>", {class: "tjy-dispatch-grid"}).appendTo(panel);
			const work = $("<div>", {class: "tjy-dispatch-work"}).appendTo(grid);
			const next = $("<div>", {class: "tjy-dispatch-next"}).appendTo(grid);
			overview(work, doc, data.request, data.due_passed);
			basis(work, frm, data);
			handoff(next, frm, data, inquiries);
		}
	});
})();
