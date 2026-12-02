(() => {
	const type = "Request for Quotation";
	const layoutName = "膳食食材询价";
	const comparison = "Tongjianyun Canteen Quotation Comparison";
	const supplierType = "Request for Quotation Supplier";
	const itemType = "Request for Quotation Item";
	const text = (parent, tag, css, value) => $("<" + tag + ">", {class: css, text: value}).appendTo(parent);
	const button = (parent, css, label, action) =>
		$("<button>", {type: "button", class: css, text: label}).on("click", action).appendTo(parent);
	const day = value => value?.slice(0, 10) || "";

	function makeCard(parent, title, hint) {
		const card = $("<section>", {class: "tjy-inquiry-card"}).appendTo(parent);
		const head = $("<header>", {class: "tjy-inquiry-card-head"}).appendTo(card);
		const heading = $("<div>").appendTo(head);
		text(heading, "h3", "", title);
		if (hint) text(heading, "p", "", hint);
		return {card, head};
	}

	function toggle(button, target, open, showLabel, hideLabel) {
		target.prop("hidden", !open);
		button.attr("aria-expanded", String(open)).text(open ? hideLabel : showLabel);
	}

	function makeProgress(panel) {
		const bar = $("<ol>", {class: "tjy-inquiry-stepper", "aria-label": "询价办理进度"}).appendTo(panel);
		return ["选择供应商", "核对食材", "提交询价"].map(title => {
			const item = $("<li>").appendTo(bar);
			const mark = text(item, "span", "tjy-inquiry-mark", "·").attr("aria-hidden", "true");
			const labels = $("<div>").appendTo(item);
			text(labels, "strong", "", title);
			return {item, mark, detail: text(labels, "small", "", "")};
		});
	}

	function clear(frm) {
		const view = frm.tjyInquiry;
		if (!view) return;
		for (const {control, anchor} of view.moved) {
			if (anchor[0].isConnected) anchor.after(control.$wrapper.detach());
			anchor.remove();
		}
		frm.layout.wrapper.removeClass("tjy-inquiry-layout tjy-inquiry-settings-open");
		view.panel.remove();
		frm.$wrapper.off("dirty.tjyInquiry");
		frm.tjyInquiry = null;
	}

	function move(view, control, parent) {
		const anchor = $("<span>", {hidden: true}).insertBefore(control.$wrapper);
		view.moved.push({control, anchor});
		control.$wrapper.detach().appendTo(parent);
	}

	function setSettings(frm, view, open) {
		frm.layout.wrapper.toggleClass("tjy-inquiry-settings-open", open);
		view.settings.attr("aria-expanded", String(open)).text(open ? "收起更多设置" : "更多设置");
	}

	function build(frm) {
		const panel = $("<section>", {class: "tjy-inquiry", "aria-label": "食材询价"}).insertBefore(frm.layout.page);
		frm.layout.wrapper.addClass("tjy-inquiry-layout");
		const view = {panel, moved: []};

		const hero = $("<header>", {class: "tjy-inquiry-hero"}).appendTo(panel);
		view.company = text(hero, "div", "tjy-inquiry-company", "");
		const title = $("<div>", {class: "tjy-inquiry-title"}).appendTo(hero);
		text(title, "h2", "", "食材询价");
		view.status = text(title, "span", "tjy-inquiry-status", "");
		view.purpose = text(hero, "p", "", "");
		view.steps = makeProgress(panel);

		const grid = $("<div>", {class: "tjy-inquiry-grid"}).appendTo(panel);
		const work = $("<div>", {class: "tjy-inquiry-work"}).appendTo(grid);
		const mainSupplier = makeCard(work, "选择供应商", "选择参与本次询价的供应商，核对联系人及邮箱。");
		mainSupplier.card.addClass("tjy-inquiry-suppliers");
		view.supplierCount = text(mainSupplier.head, "span", "tjy-inquiry-count", "");
		view.supplierCard = mainSupplier.card;
		move(view, frm.fields_dict.suppliers, $("<div>", {class: "tjy-inquiry-supplier-grid"}).appendTo(mainSupplier.card));

		const itemCard = makeCard(work, "核对询价明细", "可按需求日期筛选，或搜索食材名称与物料编码。");
		itemCard.card.addClass("tjy-inquiry-items");
		view.itemCount = text(itemCard.head, "span", "tjy-inquiry-count", "");
		const filters = $("<div>", {class: "tjy-inquiry-filters"}).appendTo(itemCard.card);
		view.search = $("<input>", {type: "search", class: "form-control", placeholder: "搜索食材名称或物料编码",
			"aria-label": "搜索询价食材"}).on("input", () => drawItems(frm, view)).appendTo(filters);
		view.days = $("<select>", {class: "form-control", "aria-label": "按需求日期筛选"})
			.on("change", () => drawItems(frm, view)).appendTo(filters);
		const scroll = $("<div>", {class: "tjy-inquiry-scroll", tabindex: "0", role: "region", "aria-label": "询价食材明细"}).appendTo(itemCard.card);
		const table = $("<table>", {class: "tjy-inquiry-table"}).appendTo(scroll);
		const header = $("<tr>").appendTo($("<thead>").appendTo(table));
		for (const name of ["食材", "需求日期", "询价数量", "单位", "仓库"]) {
			text(header, "th", "", name).attr("scope", "col");
		}
		view.rows = $("<tbody>").appendTo(table);
		view.results = text(itemCard.card, "div", "tjy-inquiry-results", "").attr("aria-live", "polite");
		const itemTools = $("<div>", {class: "tjy-inquiry-item-tools"}).appendTo(itemCard.card);
		const editor = $("<div>", {class: "tjy-inquiry-item-grid"}).appendTo(itemCard.card);
		const editLabel = frm.doc.docstatus === 0 && frm.has_perm("write") ? "编辑食材明细" : "查看明细字段";
		const editorButton = button(itemTools, "tjy-inquiry-link", "", () => toggle(
			editorButton, editor, editor.prop("hidden"), editLabel, "收起明细表"));
		toggle(editorButton, editor, !frm.doc.items?.length && frm.doc.docstatus === 0, editLabel, "收起明细表");
		move(view, frm.fields_dict.items, editor);

		const extra = $("<footer>", {class: "tjy-inquiry-extra"}).appendTo(work);
		view.settings = button(extra, "btn tjy-inquiry-link", "更多设置", () => {
			const open = !frm.layout.wrapper.hasClass("tjy-inquiry-settings-open");
			setSettings(frm, view, open);
			if (open) frm.layout.page[0]?.scrollIntoView({block: "start"});
		}).attr("aria-expanded", "false");
		text(extra, "span", "", "编号规则、地址、邮件内容与条款");

		const next = $("<aside>", {class: "tjy-inquiry-work"}).appendTo(grid);
		const workCard = makeCard(next, "本次询价");
		workCard.card.addClass("tjy-inquiry-summary");
		const body = $("<div>", {class: "tjy-inquiry-action-body"}).appendTo(workCard.card);
		view.facts = $("<dl>", {class: "tjy-inquiry-facts"}).appendTo(body);
		view.action = $("<div>", {class: "tjy-inquiry-action"}).appendTo(body);
		view.warning = $("<aside>", {class: "tjy-inquiry-warning", hidden: true}).appendTo(next);
		return view;
	}

	function drawItems(frm, view) {
		const items = frm.doc.items || [];
		const date = view.days.val();
		const query = view.search.val().trim().toLowerCase();
		const results = items.filter(row => (!date || day(row.schedule_date) === date) &&
			(!query || [row.item_name, row.item_code].some(value => String(value || "").toLowerCase().includes(query))));
		view.rows.empty();
		for (const item of results) {
			const row = $("<tr>").appendTo(view.rows);
			const name = $("<td>").appendTo(row);
			text(name, "strong", "", item.item_name || item.item_code || "待选择食材");
			if (item.item_name && item.item_code && item.item_name !== item.item_code) {
				text(name, "small", "", item.item_code);
			}
			text(row, "td", "", day(item.schedule_date) || "—");
			text(row, "td", "tjy-inquiry-qty", item.qty == null ? "—" : format_number(item.qty, null, precision("qty", item)));
			text(row, "td", "", item.uom ? __(item.uom) : "—");
			text(row, "td", "", item.warehouse || "—");
		}
		if (!results.length) {
			$("<td>", {colspan: 5, class: "tjy-inquiry-empty", text: items.length ? "没有符合条件的食材" : "请在明细表中添加询价食材"})
				.appendTo($("<tr>").appendTo(view.rows));
		}
		view.results.text(results.length === items.length ? "共 " + items.length + " 行询价明细" :
			"显示 " + results.length + " / " + items.length + " 行");
	}

	function dateChoices(view, dateList) {
		const before = view.days.val();
		const dates = [...new Set(dateList.filter(Boolean))].sort();
		const signature = dates.join("|");
		if (view.dateSignature === signature) return;
		view.dateSignature = signature;
		view.days.empty();
		for (const date of ["", ...dates]) $("<option>", {value: date, text: date || "全部需求日期"}).appendTo(view.days);
		view.days.val(dates.includes(before) ? before : "");
	}

	function paintSteps(view, docstatus, selected, count) {
		const current = docstatus === 1 ? 2 : !selected ? 0 : !count ? 1 : 2;
		const labels = [selected ? selected + " 家已选择" : "添加参与询价的供应商",
			count ? count + " 行食材" : "添加询价食材", docstatus === 1 ? "跟进供应商报价" : "保存草稿后提交"];
		view.steps.forEach(({item, mark, detail}, index) => {
			const active = index === current && docstatus !== 2;
			item.toggleClass("current", active).toggleClass("done", index < current && docstatus !== 2);
			if (active) item.attr("aria-current", "step");
			else item.removeAttr("aria-current");
			mark.text(active ? "→" : index < current && docstatus !== 2 ? "✓" : "·");
			detail.text(labels[index]);
		});
	}

	function showAction(frm, view, suppliers, items) {
		view.action.empty();
		const primary = (label, callback) => button(view.action, "btn tjy-inquiry-primary", label, callback);
		const doc = frm.doc;
		if (doc.docstatus === 1) {
			const received = suppliers.filter(row => row.quote_status === "Received").length;
			text(view.action, "strong", "tjy-inquiry-response", received + " / " + suppliers.length + " 家已报价");
			if (frappe.model.can_read("Supplier Quotation")) primary("查看食材报价对比", () => {
				frappe.route_options = {quotation_request: doc.name, company: doc.company};
				return frappe.set_route("query-report", comparison);
			});
			return;
		}
		if (doc.docstatus === 2) {
			text(view.action, "p", "", "本询价单已取消。可查阅供应商和食材记录。");
			return;
		}
		const native = frm.toolbar.get_action_status();
		if (!["Save", "Submit"].includes(native) || frappe.boot.read_only) {
			text(view.action, "p", "", "由有权限的采购人员保存并提交询价。");
			return;
		}
		if (!suppliers.length) {
			text(view.action, "p", "", "先在左侧添加至少一家供应商。");
		} else if (!items.length) {
			text(view.action, "p", "", "请先添加询价食材。");
		}
		primary(native === "Submit" ? "提交询价" : "保存草稿", function () {
			if (!doc.company || !doc.transaction_date) {
				setSettings(frm, view, true);
				frm.layout.page[0]?.scrollIntoView({block: "start"});
			}
			const action = frm.toolbar.get_action_status();
			if (action === "Submit") return frm.savesubmit(this);
			if (action === "Save") return frm.save();
		});
	}

	function paint(frm, view) {
		if (frm.tjyInquiry !== view || window.cur_frm !== frm) return;
		const doc = frm.doc;
		const items = doc.items || [];
		const suppliers = (doc.suppliers || []).filter(row => row.supplier);
		view.company.text(doc.company || "采购验收");
		view.status.text(doc.docstatus === 2 ? "已取消" : doc.docstatus === 1 ? "已提交" : frm.is_new() ? "未保存" : frm.is_dirty() ? "待保存" : "草稿");
		view.panel.attr("data-state", doc.docstatus);
		view.purpose.text(doc.docstatus === 1 ? "跟进供应商报价，核对单价与供货条件。" :
			"选好供应商，核对食材和到货时间，再提交询价。");
		view.supplierCount.text(suppliers.length + " 家");
		view.supplierCard.find(".grid-add-row").first().text("添加供应商");
		view.itemCount.text(items.length + " 行");
		paintSteps(view, doc.docstatus, suppliers.length, items.length);

		const dates = items.map(row => day(row.schedule_date));
		dateChoices(view, dates);
		drawItems(frm, view);
		view.facts.empty();
		const sources = [...new Set(items.map(row => row.material_request).filter(Boolean))];
		const facts = [["询价日期", day(doc.transaction_date) || "待填写"],
			["最早需求日期", dates.filter(Boolean).sort()[0] || "—"],
			["已选供应商", suppliers.length + " 家"]];
		if (doc.docstatus === 0) facts.push(["勾选发送邮件", suppliers.filter(row => Number(row.send_email)).length + " 家"]);
		if (sources.length) facts.unshift(["采购申请", sources.join("、"), "Material Request", sources]);
		if (doc.custom_tjy_source_order) facts.unshift(["来源采购订单", doc.custom_tjy_source_order, "Purchase Order", [doc.custom_tjy_source_order]]);
		for (const [label, value, sourceType, names] of facts) {
			const row = $("<div>").appendTo(view.facts);
			text(row, "dt", "", label);
			const dd = $("<dd>").appendTo(row);
			if (sourceType && frappe.model.can_read(sourceType)) {
				names.forEach((name, index) => {
					if (index) dd.append("、");
					const href = sourceType === "Purchase Order" ? frappe.tjyMealDesk.purchaseOrderLink(name) :
						"/desk/膳食与食堂/material-request/" + encodeURIComponent(name);
					$("<a>", {href, text: name}).on("click", event => {
						if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
						event.preventDefault();
						return frappe.set_route(href);
					}).appendTo(dd);
				});
			} else dd.text(value);
		}
		showAction(frm, view, suppliers, items);
		view.warning.empty();
		const prior = dates.filter(date => date && doc.transaction_date && date < doc.transaction_date).length;
		const missingEmails = suppliers.filter(row => Number(row.send_email) && !row.email_id).length;
		if (prior && doc.docstatus === 0) {
			text(view.warning, "strong", "", "请核对到货时间");
			text(view.warning, "p", "", prior + " 行需求日期早于询价日期，请向供应商确认实际到货安排。");
		}
		if (missingEmails && doc.docstatus === 0) {
			text(view.warning, "strong", "", "请核对供应商邮箱");
			text(view.warning, "p", "", missingEmails + " 家供应商已勾选发送邮件，尚未填写邮箱。");
		}
		view.warning.prop("hidden", !view.warning.children().length);
	}

	function queuePaint(frm) {
		const view = frm.tjyInquiry;
		if (!view || view.pending) return;
		view.pending = requestAnimationFrame(() => {
			view.pending = null;
			paint(frm, view);
		});
	}

	frappe.ui.form.on(type, {
		setup(frm) {
			if (frm.doctype_layout_name !== layoutName) return;
			const rename = frm.rename_notify;
			// Frappe replaces the temporary ID after the first save. Carry this form's layout into that route.
			frm.rename_notify = function (doctype, oldName, newName) {
				if (window.cur_frm === this && this.docname === oldName && doctype === type &&
					frappe.get_route().at(-1) === oldName && !frappe._from_link?.field_obj?.frm) {
					frappe.route_options = {...frappe.route_options, layout: layoutName};
				}
				return rename.call(this, doctype, oldName, newName);
			};
		},
		async refresh(frm) {
			if (frm.doctype_layout_name !== layoutName) return;
			const doc = frm.doc;
			await frappe.require("/assets/tongjianyun/css/meal_inquiry_layout.css");
			if (frm.doc !== doc || window.cur_frm !== frm) return;
			clear(frm);
			const view = frm.tjyInquiry = build(frm);
			frm.$wrapper.on("dirty.tjyInquiry", () => queuePaint(frm));
			paint(frm, view);
		},
		company: queuePaint,
		transaction_date: queuePaint,
		schedule_date: queuePaint,
		after_save: queuePaint
	});

	frappe.ui.form.on(supplierType, {
		suppliers_add: queuePaint, suppliers_remove: queuePaint, supplier: queuePaint,
		contact: queuePaint, email_id: queuePaint, send_email: queuePaint, quote_status: queuePaint
	});
	frappe.ui.form.on(itemType, {
		items_add: queuePaint, items_remove: queuePaint, item_code: queuePaint, item_name: queuePaint,
		qty: queuePaint, schedule_date: queuePaint, warehouse: queuePaint, uom: queuePaint
	});
})();
