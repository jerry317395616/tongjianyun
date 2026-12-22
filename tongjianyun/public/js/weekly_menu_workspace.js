(() => {
	const report = "Weekly Recipe Nutrition Analysis";
	const normalized = value => String(value || "").trim().toLocaleLowerCase();
	const metricFor = (value, key) => value?.metrics?.find(row => row.key === key);
	const complete = metric => metric?.total > 0 && metric.covered === metric.total;
	const checks = "tongjianyun.weekly_menu_checks.";
	const batch = "tongjianyun.weekly_menu_batch.";
	const dragType = "application/x-tjy-meal-dish";
	let dishMenuSequence = 0;
	frappe.router?.on?.("change", () => document.body.classList.remove(
		"tgy-week-reference", "tgy-week-reference-send", "tgy-week-reference-intro"
	));

	function el(parent, tag, cls, text = "") {
		return $("<" + tag + ">", {class: cls}).text(text).appendTo(parent);
	}
	function mark(parent, name) {
		return $('<span class="tgy-wb-icon" aria-hidden="true">').html(frappe.utils.icon(name, "sm")).appendTo(parent);
	}
	function button(parent, text, click, symbol, primary = false) {
		const node = el(parent, "button", "tgy-wb-button" + (primary ? " is-primary" : "")).attr("type", "button");
		if (symbol) mark(node, symbol);
		el(node, "span", "", text);
		return node.on("click", click);
	}

	function preparation(frm, hero, valid) {
		const {name, week_end} = frm.doc;
		const root = el(hero, "section", "tgy-preparation").attr("aria-label", "本周供餐准备");
		const header = el(root, "div", "tgy-prep-head");
		mark(header, "clipboard-check");
		el(header, "strong", "", "本周供餐准备");
		const progress = el(header, "span", "tgy-prep-status", "正在核对进度…").attr("aria-live", "polite");
		const reload = button(header, "刷新", load, "refresh-cw");
		const toggle = button(header, "收起", () => expand(!expanded)).hide();
		const list = el(root, "div", "tgy-prep-list");
		let expanded = true, loading = false;
		const handlers = new Map();

		function expand(open) {
			expanded = open;
			list.prop("hidden", !open);
			toggle.show().attr("aria-expanded", String(open)).find("span").text(open ? "收起" : "展开");
		}
		function destination() {
			const target = frappe.tjy_week_task_destination;
			if (!valid() || loading || target?.name !== name || target.section !== "preparation") return;
			delete frappe.tjy_week_task_destination;
			expand(true);
			const handler = handlers.get(target.item);
			if (handler) handler();
			else frappe.show_alert({indicator: "blue", message: "任务状态已更新，请查看本周供餐准备。"});
		}
		frm.layout.wrapper.off("tgy-preparation-open.week").on("tgy-preparation-open.week", destination);

		function draw(row) {
			const card = el(list, "div", "tgy-prep-card").toggleClass("is-done", row.done).attr("data-item", row.key);
			const top = el(card, "div", "tgy-prep-title");
			mark(top, row.done ? "circle-check" : ({purchase:"shopping-cart", inquiry:"tags", public:"megaphone", warehouse:"warehouse"})[row.key]);
			el(top, "strong", "", row.label);
			const caption = el(card, "div", "tgy-prep-caption");
			el(caption, "span", "", row.status);
			if (!row.action || frappe.boot.read_only && !row.done) {
				if (!row.done) el(top, "span", "", row.owner);
				return;
			}
			const btn = button(caption, row.action.label, handle, "chevron-right");
			async function handle() {
				if (loading || !valid() || btn.prop("disabled")) return;
				btn.prop("disabled", true);
				try { await frappe.tjyOpenWeekPreparation(frm, row.action, btn); }
				finally { btn.prop("disabled", false); }
			}
			handlers.set(row.key, handle);
		}
		async function load() {
			if (loading) return;
			loading = true;
			reload.prop("disabled", true);
			root.attr("aria-busy", "true");
			try {
				const {message: cards} = await frappe.call({
					method: "tongjianyun.canteen_ops.week_preparation.get_preparation", type: "GET", args: {name},
				});
				if (!valid()) return;
				if (!cards?.length) return root.remove();
				list.empty();
				handlers.clear();
				for (const row of cards) draw(row);
				const actionable = cards.filter(row => row.action && !row.done).length;
				const done = cards.filter(row => row.done).length;
				progress.text(done === cards.length ? "已全部完成" : actionable ? "可办理 " + actionable + " 项" : "进度 " + done + " / " + cards.length);
				expand(expanded && done < cards.length && week_end >= frappe.datetime.get_today());
			} catch {
				if (!valid()) return;
				handlers.clear();
				list.empty();
				toggle.hide();
				progress.text("暂时无法读取，请刷新重试");
			} finally {
				loading = false;
				root.removeAttr("aria-busy");
				reload.prop("disabled", false);
				destination();
			}
		}
		load();
	}

	function mount(frm, panel, data, entries, counts, actions, dishArt) {
		const tabs = frm.layout.tab_link_container?.closest(".form-tabs-list");
		const pane = panel.closest(".tab-pane");
		if (!tabs?.length || !pane?.length) return;
		const {doc} = frm;
		const name = doc.name;
		const key = name + "/" + doc.modified;
		const previous = frm.__tgy_workspace_state;
		const state = frm.__tgy_workspace_state = previous?.name === name ? previous : {name};
		if (state.key !== key) {
			state.key = key;
			state.nutrition = null;
			state.recommendations = new Map();
		}
		state.catalog ||= new Map();
		const valid = () => window.cur_frm === frm && frm.doc.name === name && frm.doc.modified === doc.modified &&
			frm.__tgy_workspace_state === state && panel[0]?.isConnected;
		const reportLink = () => frappe.set_route("query-report", report, {week_name: name});
		const editing = actions.editing;
		const available = entries.map((entry, index) => ({...entry, index}))
			.filter(({state}) => state === "pending" || state === "scheduled");
		const today = frappe.datetime.get_today();
		state.target = available.some(row => row.index === state.target) ? state.target :
			(available.find(r => r.day === today && r.state === "pending") || available.find(r => r.state === "pending") || available[0])?.index;
		state.tab ||= editing ? "catalog" : "nutrition";
		state.age ||= "3～6岁";

		document.body.classList.add("tgy-week-reference");
		document.body.classList.toggle("tgy-week-reference-intro", Boolean(
			doc.docstatus === 0 && !doc.review_pending && !doc.review_return_note && frm.__tjy_handoff?.state?.planner
		));
		pane.addClass("tgy-week-workbench-pane");
		frm.layout.wrapper.addClass("tgy-week-workbench-layout").find(".tgy-wb-hero").remove();
		const basicTab = tabs.find('[data-fieldname="custom_tjy_week_basic_tab"]').text("编排记录").closest("li");
		const calendarTab = tabs.find('[data-fieldname="custom_tjy_week_calendar_tab"]').closest("li");
		if (basicTab.length && calendarTab.length) calendarTab.insertBefore(basicTab);
		tabs.addClass("tgy-wb-tabbar").find(".tgy-wb-shortcuts").remove();
		panel.addClass("tgy-week-workbench");
		const hero = $('<header class="tgy-wb-hero">').insertBefore(tabs);
		const leaves = el(hero, "div", "tgy-wb-leaves").attr("aria-hidden", "true");
		for (let leaf = 0; leaf < 6; leaf++) el(leaves, "span", "");
		const band = el(hero, "div", "tgy-wb-band");
		const lead = el(band, "div", "tgy-wb-lead");
		el(lead, "span", "tgy-wb-book").attr("aria-hidden", "true");
		const text = el(lead, "div", "");
		el(text, "strong", "tgy-wb-site", data.canteen_title || doc.company || "供餐周历");
		const title = el(text, "div", "tgy-wb-title");
		el(title, "h2", "", doc.title || data.days[0] + " 至 " + data.days.at(-1) + " 周食谱");
		const status = doc.docstatus === 2 ? "已取消" : doc.docstatus === 1 ? "已审核" :
			doc.review_pending ? "待审核" : "草稿";
		el(title, "span", "tgy-wb-pill", status).attr("data-status", status);
		const cards = el(band, "div", "tgy-wb-metrics");
		function stat(label, icon, value) {
			const card = el(cards, "div", "tgy-wb-metric");
			const row = el(card, "div", "tgy-wb-metric-label");
			mark(row, icon);
			el(row, "span", "", label);
			return {card, number: el(card, "strong", "", value)};
		}
		const handled = counts.scheduled + counts.stopped;
		const planned = stat("餐次完成进度", "utensils", handled + " / " + counts.total);
		if (counts.total) {
			const progress = el(planned.card, "div", "tgy-wb-progress-line");
			$("<progress>", {value:handled, max:counts.total, "aria-label":"餐次完成进度"}).appendTo(progress);
			el(progress, "span", "", Math.round(100 * handled / counts.total) + "%");
		}
		el(planned.card, "small", "", "已排 " + counts.scheduled + " · 停供 " + counts.stopped + " · 待排 " + (counts.total - handled));
		const coverage = stat("整周营养达标率", "leaf", "待校验");
		const rateBadge = el(coverage.number.wrap('<div class="tgy-wb-rate-line">').parent(),
			"span", "tgy-wb-rate-badge").hide();
		const standardLink = button(coverage.card, "查看处理说明", () => showStandard(state.nutrition), "chevron-right")
			.addClass("tgy-wb-metric-link").hide();
		const purchase = stat("预计采购品类", "shopping-basket", "读取中");
		purchase.card.attr("title", "按本周已编排菜单涉及的食材编码去重统计");
		const purchaseLink = button(purchase.card, "查看明细", showIngredients, "chevron-right").addClass("tgy-wb-metric-link").hide();
		const meta = el(hero, "div", "tgy-wb-meta");
		for (const [symbol, label, value] of [["building-2", "园所", doc.company], ["utensils", "食堂", data.canteen_title],
			["calendar-days", "学期", (doc.academic_term || doc.academic_year || "").replace(doc.company + " · ", "")]]) {
			if (!value) continue;
			const row = el(meta, "span", "");
			mark(row, symbol);
			el(row, "b", "", label);
			el(row, "span", "", value);
		}

		if (doc.docstatus === 1) preparation(frm, hero, valid);
		const stages = el(meta, "div", "tgy-review-stages").attr("aria-label", "周食谱办理进度");
		const shortcuts = el(tabs, "div", "tgy-wb-shortcuts");
		if (editing) {
			button(shortcuts, "智能试排", () => openRuleEditor("preview"), "wand-sparkles").attr("title", "按规则推荐并对比方案")
				.attr("aria-haspopup", "dialog").prop("disabled", !available.length);
			button(shortcuts, "复制上周", () => batchDialog("previous"), "copy");
		}
		button(shortcuts, "营养校验", () => { choose("nutrition"); checkNutrition(); }, "shield-check");
		const purchasePreview = () => frm.custom_buttons?.[__("采购需求预览")]?.trigger("click");
		const checkPurchase = button(shortcuts, "核对采购需求", purchasePreview, "clipboard-check").hide();
		const submit = button(shortcuts, "提交审核", async () => {
			if (frm.__tjy_handoff?.send && frm.__tjy_handoff.modified === doc.modified) return actions.send();
			if (counts.scheduled && counts.scheduled + counts.stopped === counts.total &&
				(!state.nutrition || state.nutrition.standard_notice)) {
				submit.prop("disabled", true);
				let result;
				try {
					result = await checkNutrition();
				} finally {
					submit.prop("disabled", false);
				}
				if (!valid() || !submit[0].isConnected || !actions.canSend()) return;
				if (result?.meals.length && result.standard_notice && !result.allergies.some(row => row.critical.length)) {
					showStandard(result);
					return;
				}
			}
			actions.send();
		}, "send", true);
		function drawProgress(entry) {
			stages.empty();
			const info = entry?.state;
			const published = doc.docstatus === 1;
			if (doc.docstatus === 2 || (!info && !published)) return;
			const complete = counts.scheduled + counts.stopped === counts.total && counts.total > 0;
			const people = info?.names || info;
			const sent = published || info.pending;
			const ready = published || info.weight && info.stock;
			const steps = [
				["食谱编排", complete || sent, complete || sent ? "编排完成" : "待编排", people?.planner],
				["提交审核", sent, sent ? "已送审" : info?.note ? "退回待修改" : "待送审", people?.planner],
				["审核与采购核对", published || info.reviewed && ready, published ? "已完成" :
					(info?.reviewed ? "食谱已审核" : "食谱待审核") + " · " + (ready ? "采购已核对" : "采购待核对")],
				["园内生效", published, published ? "园内已生效，家长可见范围请在食谱公示中核对" : "待审核人发布", people?.reviewer],
			];
			const active = steps.findIndex(step => !step[1]);
			for (const [i, [label, done, detail, who]] of steps.entries()) {
				const step = button(stages, label, () => {
					const d = new frappe.ui.Dialog({title: label, fields: [{fieldtype: "HTML", fieldname: "progress"}]});
					const body = d.fields_dict.progress.$wrapper;
					el(body, "strong", "", detail);
					if (who) el(body, "p", "text-muted mt-2", "办理人 · " + who);
					if (i === 0) el(body, "p", "mt-2", "已编排 " + counts.scheduled + " 餐，已停供 " + counts.stopped + " 餐");
					if (i === 1 && info?.note) el(body, "p", "mt-2", "退回原因 · " + info.note);
					if (i === 2 && info) {
						el(body, "p", "mt-2", "食谱审核 · " + people.reviewer);
						el(body, "p", "", "采购核对 · " + people.buyer);
						el(body, "p", "", (info.stock ? "库存已核对" : "库存待核对") + " · " +
							(info.automatic ? "已自动识别采购毛重" : info.weight ? "采购毛重已确认" : "采购毛重待确认"));
					}
					if (i === 2 && frm.custom_buttons?.[__("采购需求预览")]) d.set_primary_action("查看采购需求", () => {
						d.hide();
						purchasePreview();
					});
					else if (i > 0 && entry?.send) d.set_primary_action(entry.label, () => {
						d.$wrapper.one("hidden.bs.modal", entry.send);
						d.hide();
					});
					d.show();
				}).attr("title", detail).toggleClass("is-done", done);
				if (active === i) step.attr("aria-current", "step");
			}
		}
		const updateSubmit = () => {
			const visible = Boolean(actions.canSend());
			const entry = frm.__tjy_handoff?.modified === doc.modified && frm.__tjy_handoff.name === name ? frm.__tjy_handoff : null;
			submit.toggle(visible).find("span:last").text(entry?.label || "提交审核");
			if (entry?.state?.pending) {
				const info = entry.state;
				const phase = info.reviewed ? (info.stock && info.weight ? "待发布" : "待采购核对") : "待审核";
				title.find(".tgy-wb-pill").text(phase).attr("data-status", phase);
			}
			checkPurchase.toggle(Boolean(entry?.state?.pending && (entry.state.can_purchase || entry.state.can_review)));
			drawProgress(entry);
			if (!valid()) return;
			document.body.classList.toggle("tgy-week-reference-send", visible);
			document.body.classList.toggle("tgy-week-reference-intro", Boolean(
				doc.docstatus === 0 && !doc.review_pending && !doc.review_return_note && frm.__tjy_handoff?.state?.planner
			));
		};
		frm.layout.wrapper.off("tgy-week-handoff.workbench").on("tgy-week-handoff.workbench", updateSubmit);
		frm.layout.wrapper.off("tgy-review-locate.workbench").on("tgy-review-locate.workbench", (_, issue) => {
			if (!valid()) return;
			frm.layout.select_tab("custom_tjy_week_calendar_tab");
			const item = entries.find(entry => issue.includes(entry.day) && issue.includes(entry.slot))
				|| entries.find(entry => entry.day === issue && entry.state === "scheduled");
			if (item) jump(item.day, item.slot);
			if (item && item.state === "pending" && editing) actions.open(entries.indexOf(item), true);
			else {
				choose("nutrition");
				checkNutrition();
			}
		});
		updateSubmit();

		const workspace = el(panel, "div", "tgy-wb-layout");
		const dishMenuId = "tgy-wb-dish-actions-" + ++dishMenuSequence;
		const dishMenu = el(workspace, "div", "tgy-wb-dish-actions")
			.attr({id:dishMenuId, popover:"auto", role:"group"});
		const board = el(workspace, "section", "tgy-wb-board");
		const matrixHeader = el(board, "header", "tgy-wb-matrix-header");
		leaves.clone().appendTo(matrixHeader);
		const matrixHeading = el(matrixHeader, "div", "tgy-wb-matrix-heading");
		el(matrixHeading, "span", "tgy-wb-book").attr("aria-hidden", "true");
		el(matrixHeading, "h3", "tgy-wb-matrix-title", "周食谱矩阵");
		const range = el(matrixHeading, "span", "tgy-wb-matrix-range");
		mark(range, "calendar-days");
		el(range, "span", "", actions.period);
		const tools = el(matrixHeader, "div", "tgy-wb-toolbar");
		const aside = el(workspace, "aside", "tgy-wb-aside");
		const choices = el(aside, "section", "tgy-wb-side-card tgy-wb-picker");
		const nav = el(choices, "div", "tgy-wb-side-tabs").attr("aria-label", "菜品与营养");
		const targetRow = el(choices, "div", "tgy-wb-target");
		const body = el(choices, "div", "tgy-wb-side-body");
		const announcement = el(choices, "div", "tgy-wb-picker-status").attr("role", "status");
		const nutritionCard = el(aside, "section", "tgy-wb-side-card tgy-wb-nutrition").attr("aria-label", "营养提醒");
		const nutritionHeading = el(nutritionCard, "h3", "tgy-wb-nutrition-title");
		mark(nutritionHeading, "leaf");
		el(nutritionHeading, "span", "", "营养提醒");
		const nutrition = el(nutritionCard, "div", "tgy-wb-side-pane");
		choices.toggle(editing && available.length > 0);
		const panes = {};
		const links = {};
		for (const [id, label] of [["catalog","菜品库"],["recommend","推荐菜品"],["nutrition","营养提醒"]]) {
			links[id] = button(nav, label, () => choose(id));
			if (id !== "nutrition") panes[id] = el(body, "section", "tgy-wb-side-pane");
		}
		function choose(id) {
			state.tab = id;
			for (const name of Object.keys(links)) links[name].attr("aria-pressed", String(name === id));
			for (const name of Object.keys(panes)) panes[name].toggle(id === name);
			body.toggle(id !== "nutrition");
			nutritionCard.toggle(id === "nutrition" || !editing || !available.length);
			if (id === "catalog") catalog();
			if (id === "recommend") recommend();
			if (id === "nutrition") {
				if (state.nutrition) paintNutrition();
				else checkNutrition();
			}
		}

		const days = new Map();
		const dishEnergy = new Map();
		const marked = [];
		let picker, copy, catalogResults;
		let catalogReady = false;
		const labelFor = row => row.day + "（" + weekdays[data.days.indexOf(row.day)] + "） · " + row.slot;
		const weekdays = ["周一", "周二", "周三", "周四", "周五"];
		const selection = () => available.find(row => row.index === state.target);
		const contains = (row, dish) => row?.meal?.dishes?.some(choice =>
			choice.bom === dish.bom || (dish.item && choice.item === dish.item));
		let ticket = 0;
		let saving = false;
		let recommendations;
		let choice = 0;
		let dragged;
		function selectMeal(index, openPicker = false, reloadChoices = true) {
			if (!available.some(row => row.index === index)) return;
			const changed = state.target !== index;
			state.target = index;
			picker?.val(String(index));
			const hasMenu = available.some(row => row.day === selection().day && row.state === "scheduled");
			copy?.prop("disabled", !hasMenu);
			panel.find(".tgy-wb-current-cell").removeClass("tgy-wb-current-cell");
			panel.find('[data-meal-index="' + index + '"]').addClass("tgy-wb-current-cell");
			if (openPicker && state.tab === "nutrition") choose("catalog");
			else if (changed && reloadChoices) choose(state.tab);
			if (openPicker && reloadChoices && aside[0].offsetLeft === board[0].offsetLeft)
				choices[0].scrollIntoView({block:"nearest", behavior:"instant"});
		}

		async function changeDish(index, dish, action) {
			const row = available.find(option => option.index === index);
			if (!row || !dish.bom || !valid() || saving) return;
			selectMeal(index, false, false);
			if (action === "add" && contains(row, dish)) {
				announcement.text("本餐已选 " + dish.name);
				return;
			}
			saving = true;
			choices.attr("aria-busy", "true");
			announcement.text(action === "add" ? "正在添加…" : "正在移除…");
			try {
				await actions.editDish(row, dish.bom, action, result => {
					frappe.show_alert({message: result?.changed
						? (action === "add" ? "已添加" : "已移除") + " · " + dish.name
						: action === "add" ? "本餐已添加该菜品。" : "该菜品已移除。", indicator: "green"});
				});
			} catch {
				// Frappe displays the validation error.
			} finally {
				saving = false;
				if (valid()) {
					choices.attr("aria-busy", "false");
					announcement.empty();
				}
			}
		}

		function resetDrag() {
			dragged = null;
			workspace.removeClass("is-dragging").find(".tgy-wb-drop-hover").removeClass("tgy-wb-drop-hover");
		}

		function bindCell(cell, index) {
			if (!editing || !available.some(row => row.index === index)) return;
			cell.addClass("tgy-wb-drop-cell");
			cell.on("dragover", event => {
				if (!dragged || saving) return;
				event.preventDefault();
				event.originalEvent.dataTransfer.dropEffect = "copy";
				cell.addClass("tgy-wb-drop-hover");
			}).on("dragleave", () => cell.removeClass("tgy-wb-drop-hover"))
				.on("drop", event => {
					if (!dragged || event.originalEvent.dataTransfer.getData(dragType) !== dragged.bom) return;
					event.preventDefault();
					const dish = dragged;
					resetDrag();
					changeDish(index, dish, "add");
				});
		}

		if (editing && available.length) {
			const location = el(targetRow, "div", "tgy-wb-target-location");
			const label = el(location, "label", "").attr("for", "tgy-wb-target-meal");
			mark(label, "map-pin");
			el(label, "span", "", "当前添加位置");
			picker = $('<select id="tgy-wb-target-meal" class="form-control">').appendTo(location);
			available.forEach(row => $("<option>", {value:row.index}).text(labelFor(row)).appendTo(picker));
			picker.on("change", () => selectMeal(Number(picker.val())));
			button(targetRow, "编辑", () => actions.open(state.target), "pencil").attr("aria-label", "编辑本餐");

			const controls = el(panes.catalog, "div", "tgy-wb-catalog-controls");
			const filterBox = el(controls, "div", "tgy-wb-catalog-search");
			mark(filterBox, "search");
			const search = $('<input type="search" class="form-control" placeholder="搜索菜品名称" aria-label="菜品库搜索">').appendTo(filterBox);
			search.val(state.search || "");
			const categories = el(controls, "div", "tgy-wb-categories").attr("aria-label", "菜品分类");
			const categoryLabels = {"荤菜":"主菜", "素菜":"副菜"};
			for (const category of ["", ...(data.catalog_categories || data.categories || [])]) {
				button(categories, categoryLabels[category] || category || "全部", () => {
					state.category = category;
					categories.find("button").attr("aria-pressed", "false");
					categories.find('button[data-category="' + category + '"]').attr("aria-pressed", "true");
					catalog(0, 0);
				}).attr({"data-category":category, "aria-pressed":String(category === (state.category || ""))});
			}
			catalogResults = el(panes.catalog, "div", "tgy-wb-catalog-results")
				.attr({role:"region", "aria-label":"菜品搜索结果", tabindex:0})
				.on("scroll", () => {
					if (catalogReady) state.catalogScroll = catalogResults.scrollTop();
				});
			search.on("input", frappe.utils.debounce(() => {
				state.search = search.val();
				state.catalogStart = 0;
				state.catalogScroll = 0;
				choose("catalog");
			}, 250));
			const batchAction = button(tools, "批量应用", () => {
				const operations = {"填入规则推荐":"recommend"};
				if (counts.scheduled) operations["清空菜品"] = "clear_meal";
				frappe.prompt({
					fieldname:"action", fieldtype:"Select", label:"选择操作", options:Object.keys(operations).join("\n"),
					default:"填入规则推荐", reqd:1,
				}, ({action}) => batchDialog(operations[action]), "批量应用", "继续");
			}, "layers");
			mark(batchAction, "chevron-down").addClass("tgy-wb-chevron");
			copy = button(tools, "复制到其他日期", () => batchDialog("copy_meal"), "copy");
		}
		function batchDialog(operation) {
			const source = selection();
			const copyMode = operation.startsWith("copy");
			const clearMode = operation.startsWith("clear");
			const label = copyMode ? "复制到其他日期" : clearMode ? "清空菜品" : operation === "previous" ? "复制上周" : "按规则批量应用";
			const fields = [];
			if (copyMode || clearMode) {
				fields.push({fieldname:"scope", fieldtype:"Select", label:"操作范围",
					options:copyMode ? "当前餐次\n当前整天" : "当前餐次\n当前整天\n整周", default:"当前餐次"});
			}
			if (copyMode) {
				fields.push({fieldname:"target_slot", fieldtype:"Select", label:"复制到餐别",
					options:data.slots.join("\n"), default:source.slot, depends_on:"eval:doc.scope == '当前餐次'"});
				fields.push({fieldname:"all_dates", fieldtype:"Check", label:"选择整周", default:0,
					onchange() {
						const checked = Number(dialog.get_value("all_dates"));
						data.days.forEach((_day, i) => dialog.set_value("day_" + i, checked));
					}});
				data.days.forEach((day, i) => fields.push({fieldname:"day_" + i, fieldtype:"Check",
					label:day + " " + weekdays[i], default:0}));
			}
			if (copyMode || operation === "previous") fields.push({fieldname:"overwrite", fieldtype:"Check", label:"覆盖目标餐次已有菜品"});
			if (operation === "recommend") fields.push({fieldname:"age", fieldtype:"Select", label:"推荐年龄组",
				options:(data.recommendation_ages || [state.age]).join("\n"), default:state.age, reqd:1});
			const dialog = new frappe.ui.Dialog({title:label, fields, primary_action_label:"预览影响范围", async primary_action(values) {
				if (!valid()) return dialog.hide();
				const op = copyMode ? (values.scope === "当前整天" ? "copy_day" : "copy_meal") :
					clearMode ? ({"当前整天":"clear_day", "整周":"clear_week"}[values.scope] || "clear_meal") : operation;
				const args = {week_name:name, operation:op, day:source?.day, slot:source?.slot,
					target_slot:values.target_slot, overwrite:values.overwrite || 0, age:values.age || state.age,
					dates:JSON.stringify(data.days.filter((_day, i) => values["day_" + i]))};
				dialog.get_primary_btn().prop("disabled", true);
				try {
					const {message} = await frappe.call({method:batch + "preview", args, type:"GET"});
					if (!valid()) return dialog.hide();
					dialog.hide();
					showBatch(label, args, message, clearMode);
				} finally {
					dialog.get_primary_btn().prop("disabled", false);
				}
			}});
			dialog.show();
		}
		function showBatch(label, args, preview, clearing) {
			const modal = new frappe.ui.Dialog({title:label + "预览", size:"large",
				fields:[{fieldname:"summary", fieldtype:"HTML"}], primary_action_label:clearing ? "确认清空" : "确认应用",
				async primary_action() {
					if (!valid()) return modal.hide();
					await actions.applyBatch({...args, stamp:preview.stamp}, result => {
						if (!result) return;
						modal.hide();
						frappe.show_alert({message:"已更新 " + result.count + " 个餐次", indicator:"green"});
					});
				}});
			const summary = $(modal.fields_dict.summary.wrapper);
			el(summary, "p", "", "将更新 " + preview.count + " 个餐次" + (preview.source ? " · 来源 " + preview.source : ""));
			if (clearing) el(summary, "p", "tgy-wb-warning", "清除下列餐次的菜品。已有采购核对会重新进入待核对。");
			if (args.operation.startsWith("copy") || args.operation === "previous")
				el(summary, "p", "", "复制标准配方，带量调整和供餐人数按目标餐次重新核对。");
			const list = el(summary, "div", "tgy-wb-batch-list");
			for (const row of preview.changes) {
				const item = el(list, "article", "tgy-wb-batch-row");
				el(item, "strong", "", row.date + " · " + row.slot);
				const after = row.after.join("、") || "空餐";
				el(item, "span", "", row.reason || (row.before.length ? row.before.join("、") + " → " : "") + after);
			}
			modal.show();
			modal.get_primary_btn().prop("disabled", !preview.count);
		}
		let filterStatus;
		button(tools, "过敏原检查", () => frappe.prompt([
			{fieldname:"query", fieldtype:"Data", label:"配方过敏原标注关键词", default:state.allergens},
			{fieldname:"avoid", fieldtype:"Check", label:"菜品库仅显示未匹配本园当日限制的菜品", default:state.avoid ? 1 : 0},
		], values => { state.allergens = normalized(values.query); state.avoid = Boolean(values.avoid); highlight(); choose("catalog"); },
		"筛选过敏原", "应用"), "shield-check").toggle(editing || counts.scheduled > 0);
		button(tools, "查看食材用量", showIngredients, "chart-no-axes-column").prop("disabled", !counts.scheduled);
		filterStatus = el(tools, "span", "tgy-wb-filter-status").attr("role", "status").hide();

		async function showIngredients() {
			const result = state.nutrition || await checkNutrition();
			if (!result || !valid()) return;
			const modal = new frappe.ui.Dialog({title:"本周食材用量", size:"large", fields:[{fieldname:"list", fieldtype:"HTML"}]});
			const panel = $(modal.fields_dict.list.wrapper);
			el(panel, "p", "", result.ingredient_count + " 种食材 · 按计划供餐人数汇总配方备料量");
			const table = el(panel, "table", "table tgy-wb-ingredient-table");
			const header = el(el(table, "thead", ""), "tr", "");
			for (const label of ["食材名称", "备料总量", "单位"]) el(header, "th", "", label);
			const body = el(table, "tbody", "");
			for (const entry of result.ingredients) {
				const line = el(body, "tr", "");
				el(line, "td", "", entry.name || entry.code);
				el(line, "td", "", Number(entry.qty).toLocaleString("zh-CN", {maximumFractionDigits:6}));
				el(line, "td", "", entry.uom);
			}
			button(panel, "打开食材用量报表", () => { modal.hide(); frappe.set_route("query-report", "Meal Ingredient Requirements", {week_name:name}); });
			modal.show();
		}

		function highlight() {
			let matches = 0;
			for (const [chip, dish] of marked) {
				const match = Boolean(state.allergens && normalized(dish.allergens).includes(state.allergens));
				chip.toggleClass("tgy-wb-allergen", match);
				if (match) matches++;
			}
			filterStatus?.text(state.allergens ? state.allergens + " · " + matches + " 道菜品标注匹配" : "").toggle(Boolean(state.allergens));
		}
		function dishMenuButton(chip, dish, meal, index, writable) {
			el(chip, "button", "tgy-wb-dish-more", "⋯").attr({
				type:"button", title:"菜品操作", "aria-label":dish.name + "的操作",
				popovertarget:dishMenuId, popovertargetaction:"show",
			}).on("click", event => {
				if (!valid()) return event.preventDefault();
				const popover = dishMenu[0];
				if (popover.matches(":popover-open")) popover.hidePopover();
				dishMenu.empty().attr("aria-label", dish.name + "的操作");
				const option = (label, icon, action) => button(dishMenu, label, () => {
					popover.hidePopover();
					if (valid()) action();
				}, icon);
				if (writable) option("编辑食材带量", "pencil", () => {
					selectMeal(index);
					actions.editPortions(index, dish);
				});
				option("查看标准配方", "book-open", () => {
					frappe.route_options = {layout:"标准菜品"};
					frappe.set_route("Form", "BOM", dish.standard_recipe);
				}).prop("disabled", !dish.standard_recipe);
				option("查看营养信息", "leaf", () => dishDetails(dish, meal));
				if (writable) option("删除菜品", "trash-2", () => {
					const name = frappe.utils.escape_html(dish.name);
					frappe.confirm("从本餐删除「" + name + "」？", () => changeDish(index, dish, "remove"));
				}).addClass("tgy-wb-dish-delete");
			});
		}

		function paintDishes(cell, meal, index, writable) {
			const dishes = meal.dishes?.length ? meal.dishes : meal.menu.split("、").map(name => ({name}));
			const block = el(cell, "div", "tgy-wb-dishes");
			let first;
			if (meal.headcount > 0) block.attr("title", "计划供餐 " + meal.headcount + " 人");
			for (const dish of dishes) {
				const chip = el(block, "div", "tgy-wb-dish");
				if (dish.bom) {
					const thumbnail = el(chip, "button", "tgy-wb-photo").attr({
						type:"button", "aria-label":"查看 " + dish.name + " 营养与图片", title:"菜品详情",
					}).on("click", () => dishDetails(dish, meal));
					dishArt(thumbnail, dish, true);
				} else {
					dishArt(chip, dish, true);
				}
				const detail = el(chip, writable ? "button" : "div", "tgy-wb-dish-detail");
				if (writable) detail.attr({type:"button", "aria-label":"选中餐次 · " + dish.name}).on("click", () => selectMeal(index, true));
				const copy = el(detail, "div", "tgy-wb-dish-copy");
				el(copy, "span", "tgy-wb-dish-name", dish.name).attr("title", dish.name);
				dishEnergy.set([meal.date,meal.slot,dish.bom].join("|"), el(copy, "small", "tgy-wb-kcal", "营养待核对"));
				if (dish.bom) dishMenuButton(chip, dish, meal, index, writable);
				marked.push([chip,dish]);
				first ||= detail;
			}
			if (writable) button(block, "继续添加", () => selectMeal(index, true), "plus")
				.addClass("tgy-wb-continue-add").attr("aria-label", meal.date + " " + meal.slot + " 继续添加菜品");
			return first;
		}
		function showOptions(panel, dishes) {
			for (const dish of dishes) {
				const added = contains(selection(), dish);
				const row = el(panel, "div", "tgy-wb-option").toggleClass("is-added", Boolean(added));
				const photo = el(row, "button", "tgy-wb-photo").attr({type:"button", "aria-label":"查看 " + dish.name + " 详情"});
				dishArt(photo, dish, true);
				photo.on("click", () => dishDetails(dish));
				const copy = el(row, "div", "tgy-wb-option-copy");
				const optionName = el(copy, "div", "tgy-wb-option-name");
				el(optionName, "strong", "", dish.name);
				if (dish.category) el(optionName, "span", "tgy-wb-option-category", dish.category);
				const kcal = dish.nutrition?.energy;
				const protein = dish.nutrition?.protein;
				const values = [dish.category, kcal == null ? "热量资料待补" : Math.round(kcal) + " kcal / 份"].filter(Boolean);
				if (protein != null) values.push("蛋白质 " + Number(protein).toFixed(1) + " g");
				el(copy, "small", "tgy-wb-option-energy", values.join(" · "));
				if (dish.reason) el(copy, "small", "", dish.reason);
				const allergens = dish.allergens?.trim();
				if (allergens) el(copy, "small", "tgy-wb-option-allergens", "过敏原 · " + allergens);
				if (dish.flags?.critical?.length) el(copy, "small", "tgy-wb-warning", "禁止共餐 · " + dish.flags.critical.join("、"));
				if (added) {
					const status = el(row, "span", "tgy-wb-option-added");
					mark(status, "check");
					el(status, "span", "", "已添加");
				} else {
					const add = el(row, "button", "tgy-wb-option-add")
						.attr({type:"button", "aria-label":"添加 " + dish.name})
						.prop("disabled", Boolean(dish.flags?.critical?.length))
						.on("click", () => changeDish(state.target, dish, "add"));
					mark(add, "plus");
				}
				row.attr("draggable", "true").on("dragstart", event => {
					if (saving || (dish.flags?.critical?.length && selection()?.day)) { event.preventDefault(); return; }
					dragged = dish;
					const transfer = event.originalEvent.dataTransfer;
					transfer.setData(dragType, dish.bom);
					transfer.effectAllowed = "copy";
					workspace.addClass("is-dragging");
				}).on("dragend", resetDrag);
			}
		}
		async function catalog(start = state.catalogStart || 0, scrollTop = state.catalogScroll || 0) {
			const panel = catalogResults;
			const row = selection();
			if (!panel || !row) return;
			const own = ++ticket;
			state.catalogStart = start;
			state.catalogScroll = scrollTop;
			catalogReady = false;
			el(panel.empty(), "p", "", "正在查找菜品…");
			try {
				const args = {week_name:name, meal_type:row.slot, search:state.search || "",
					category:state.category || "", all_slots:1, selectable:1, start};
				const cacheKey = JSON.stringify([args.search, args.category, start]);
				let list = state.catalog.get(cacheKey);
				if (!list) {
					list = await actions.call("dishes", args);
					if (state.catalog.size >= 40) state.catalog.clear();
					state.catalog.set(cacheKey, list);
				}
				const flags = state.avoid && list.rows.length ? (await frappe.call({method:checks + "diet_flags", type:"GET",
					args:{week_name:name, meal_date:row.day, recipes:JSON.stringify(list.rows.map(dish => dish.bom))}})).message : {};
				const items = list.rows.filter(dish => !(flags[dish.bom]?.critical.length || flags[dish.bom]?.caution.length));
				if (!valid() || own !== ticket) return;
				panel.empty();
				if (!items.length) el(panel, "p", "", list.message || (state.avoid ? "当前页没有符合本园当日限制的菜品。" :
					state.search || state.category ? "没有符合搜索或分类的菜品。" : "本园暂无可选菜品，标准配方发布后会显示在这里。"));
				showOptions(panel, items);
				if (start) button(panel, "上一页", () => catalog(Math.max(0, start - list.page_size), 0));
				if (list.has_more) button(panel, "下一页", () => catalog(start + list.page_size, 0));
				panel.scrollTop(scrollTop);
				state.catalogScroll = panel.scrollTop();
				catalogReady = true;
			} catch {
				if (valid() && own === ticket) el(panel.empty(), "p", "", "菜品库读取失败。");
			}
		}
		function openRuleEditor(tab) {
			const row = selection();
			if (!row || !valid()) return;
			return actions.recommend(row, state.age, () => {
				state.recommendations = new Map();
				recommendations = null;
				if (valid()) choose("recommend");
			}, tab);
		}

		async function recommend(rotate = false) {
			const panel = panes.recommend;
			const row = available.find(entry => entry.index === state.target);
			if (!panel || !row) return;
			const own = ++ticket;
			const age = state.age;
			const bar = el(panel.empty(), "div", "tgy-wb-recommend-head");
			const agePicker = $('<select class="form-control" aria-label="推荐年龄组">').appendTo(bar);
			for (const option of data.recommendation_ages || [age]) $("<option>").val(option).text(option).appendTo(agePicker);
			agePicker.val(age).on("change", () => { state.age = agePicker.val(); choice = 0; recommend(); });
			const results = el(panel, "div", "");
			const openRules = () => openRuleEditor("settings");
			const catalogAction = () => button(results, "从菜品库选菜", () => choose("catalog"));
			el(results, "p", "", "正在读取推荐…");
			try {
				const message = await recommendation(row, age);
				if (!valid() || own !== ticket) return;
				results.empty();
				if (!message?.active) {
					recommendations = null;
					el(results, "p", "", age + "年龄组尚未启用配餐规则。");
					button(results, "设置并启用规则", openRules, "settings", true);
					catalogAction();
					return;
				}
				button(bar, "查看规则", openRules, "settings");
				if (rotate) choice++;
				const cell = message.cell;
				recommendations = {index:row.index, age, cell};
				const suggestions = new Map();
				const extra = cell?.nutrition_candidates || [];
				if (extra.length) {
					for (let i = 0; i < Math.min(extra.length, 4); i++) {
						const dish = extra[(4 * choice + i) % extra.length];
						suggestions.set(dish.bom, {...dish, name:dish.label});
					}
				}
				for (const part of cell?.dishes || []) {
					const alternatives = [part.selected, ...part.choices].filter(Boolean).filter(dish => !suggestions.has(dish.bom));
					const dish = alternatives[choice % alternatives.length];
					if (dish) suggestions.set(dish.bom, {...dish,name:dish.label});
				}
				if (!suggestions.size) {
					const reason = message.catalog_message || (cell?.status === "未选用"
						? "当前规则未选用这个供餐日或餐次。"
						: pairingText(cell) || "可从菜品库选菜，或调整本餐搭配。");
					el(results, "p", "", "本餐暂无推荐菜品。" + reason);
					if (message.catalog_message && frappe.model.can_read("BOM") && frappe.model.can_read("Item")) {
						button(results, "核对分龄配方", () => window.open("/desk/膳食与食堂/item/view/list?layout=标准菜品档案","_blank","noopener"), "book-open");
					}
					catalogAction();
				} else {
					if (extra.length > 4 || cell.dishes.some(dish => dish.choices?.length)) button(bar, "换一批", () => recommend(true), "refresh-cw");
					el(results, "p", "tgy-wb-pick-hint", extra.length ? "本餐搭配已满足规则，可按已配置的营养指标补充。" :
                        pairingText(cell) || "按本餐菜品和已启用的配餐规则推荐。");
					showOptions(results, suggestions.values());
				}
			} catch {
				if (valid() && own === ticket) {
					el(results.empty(), "p", "", "本餐推荐读取失败。");
					button(results, "重试", () => recommend(), "refresh-cw");
					catalogAction();
				}
			}
		}

		async function recommendation(row, age) {
			const id = JSON.stringify([row.day, row.slot, age]);
			const cache = state.recommendations;
			if (!cache.has(id)) {
				const {message} = await frappe.call({method:"tongjianyun.menu_recommendations.meal_options",
					args:{week_name:name, meal_date:row.day, meal_type:row.slot, age}, type:"GET"});
				cache.set(id, message);
			}
			return cache.get(id);
		}

		function pairingText(cell) {
			if (!cell?.missing_parts) return "";
			const gaps = Object.entries(cell.missing_parts).map(([label, count]) => label + " " + count + " 道");
			if (cell.unclassified) return "有 " + cell.unclassified + " 道菜未匹配当前年龄组规则，请核对搭配。";
			return gaps.length ? "规则搭配待补 · " + gaps.join("、") : "当前菜品已满足所选配餐规则的餐次搭配。";
		}
		async function showPairing(panel) {
			const row = selection();
			if (!editing || !row) return;
			const text = el(panel, "p", "tgy-wb-pick-hint", "正在核对本餐搭配…");
			let current = recommendations;
			try {
				if (current?.index !== row.index || current.age !== state.age) {
					const age = state.age;
					const message = await recommendation(row, age);
					current = {index:row.index, age, cell:message?.cell, active:message?.active};
				}
				if (valid() && text[0].isConnected && selection()?.index === row.index)
					text.text(pairingText(current.cell) || (current.active === false ? "本年龄组尚未启用配餐规则。" : "本餐未纳入当前配餐规则。"));
			} catch {
				if (valid() && text[0].isConnected) text.text("配餐规则暂无法核对。");
			}
		}
		function metricCards(panel, metrics, detailed = false) {
			const grid = el(panel, "div", "tgy-wb-nutrient-metrics");
			for (const metric of metrics || []) {
				if (!detailed && !["energy", "protein", "fat", "carbohydrate"].includes(metric.key)) continue;
				const box = el(grid, "div", "");
				el(box, "small", "", metric.label + (metric.estimated ? " · 含估算" : ""));
				const value = complete(metric) ? Number(metric.value).toLocaleString("zh-CN", {maximumFractionDigits:2}) + " " + metric.unit
					: metric.total ? "资料待补" : "待编排";
				el(box, "strong", "", value).attr("title", metric.covered + " / " + metric.total + " 条食材营养资料");
			}
		}
		async function dishDetails(dish, meal) {
			const modal = new frappe.ui.Dialog({title:"菜品与营养", fields:[{fieldname:"detail", fieldtype:"HTML"}]});
			const panel = $(modal.fields_dict.detail.wrapper);
			el(panel, "strong", "", dish.name);
			if (dish.image && /^(https?:\/\/|\/(?!\/))/.test(dish.image)) {
				const art = $("<img>", {class:"tgy-wb-photo-preview", alt:dish.name, src:dish.image}).appendTo(panel);
				art.on("error", () => art.remove());
			}
			if (dish.allergens) el(panel, "p", "", "过敏原标注 · " + dish.allergens);
			modal.show();
			try {
				const matches = meal && state.nutrition?.dishes?.find(row => row.date === meal.date && row.meal === meal.slot && row.bom === dish.bom);
				const {message} = matches ? {message:matches} : await frappe.call({method:"tongjianyun.recipe_nutrition.for_dish",
					args:{recipe:dish.bom}, type:"GET"});
				el(panel, "p", "", matches ? "本餐人均计划营养" : "标准配方每份营养");
				metricCards(panel, message.metrics, true);
			} catch {
				el(panel, "p", "", "暂时无法查看该配方的营养数据。");
			}
		}
		function showStandard(result) {
			frm.layout.select_tab("custom_tjy_week_calendar_tab");
			choose("nutrition");
			if (result?.can_configure && !result.standard.template)
				return result.standard.rows.length ? editStandard(result) : editTemplate();
			const notice = nutrition.find("[data-standard-notice]")[0];
			notice?.focus({preventScroll:true});
			notice?.scrollIntoView({block:"nearest"});
		}
		async function refreshStandard(dialog) {
			dialog.hide();
			frappe.show_alert({message:"供餐营养标准已保存", indicator:"green"});
			await checkingRequest;
			if (!valid()) return;
			state.nutrition = null;
			state.recommendations.clear();
			await checkNutrition();
		}
		function rosterSummary(host, roster) {
			const dates = Object.keys(roster);
			if (!dates.length) return el(host, "p", "text-muted", "本周暂无供餐日。");
			const selector = $("<select>", {class:"form-control input-sm", "aria-label":"查看供餐日学籍人数"}).appendTo(host);
			for (const day of dates) $("<option>", {value:day}).text(day + " · 在册 " + roster[day].total + " 人").appendTo(selector);
			const info = el(host, "div", "tgy-wb-pick-hint");
			function paint() {
				const day = roster[selector.val()];
				info.empty();
				el(info, "p", "", day.groups.filter(g => g.boys + g.girls)
					.map(g => g.age + " 岁 " + (g.boys + g.girls) + " 人（男 " + g.boys + "、女 " + g.girls + "）").join("；") || "暂无可分龄人数");
				if (!day.ready) el(info, "p", "", "缺有效出生日期 " + day.missing_birth + " 人 · 缺适用性别 " +
					day.missing_sex + " 人 · 超出 3–6 周岁 " + day.outside + " 人");
			}
			selector.on("change", paint);
			paint();
		}
		async function editTemplate() {
			const {message:setup} = await frappe.call({method:checks + "template_setup", type:"GET", args:{week_name:name}, freeze:true});
			if (!valid()) return;
			const dialog = new frappe.ui.Dialog({title:"幼儿园供餐营养参考模板", fields:[
				{fieldname:"mode", fieldtype:"Select", label:"办园形式", options:["", ...setup.modes].join("\n"),
					default:setup.standard.mode || "", reqd:1},
				{fieldname:"details", fieldtype:"HTML"},
			], primary_action_label:"确认启用", async primary_action({mode}) {
				await frappe.call({method:checks + "save_standard", args:{week_name:name, source:"", rows:"[]",
					template_mode:mode, expected:JSON.stringify(setup.standard)}, freeze:true});
				await refreshStandard(dialog);
			}});
			const host = dialog.fields_dict.details.$wrapper;
			el(host, "strong", "", setup.canteen + " · 在册幼儿");
			el(host, "p", "text-muted", "按供餐日从本园在册学生的出生日期和性别自动统计。");
			rosterSummary(host, setup.roster);
			el(host, "p", "", "全日制按能量和蛋白质参考量的 80% 设定计划目标，寄宿制按 90%。钙、铁、锌及维生素 A、B1、B2、C 均按 80%。能量采用中等身体活动水平。");
			el(host, "p", "text-muted", "按在册人日核对周平均计划供给量。单日偏低供编排时参考。");
			if (setup.standard.rows.length) el(host, "p", "text-warning", "确认后，本食堂草稿周食谱将采用模板替代当前自定义指标。");
			if (Object.values(setup.roster).some(day => !day.ready)) el(host, "p", "text-warning", "可先启用模板。学生档案补齐后，系统才能计算完整的参考目标。");
			for (const [label, url] of setup.sources) {
				el(host, "div", "").append($("<a>", {href:url, target:"_blank", rel:"noopener noreferrer"}).text(label));
			}
			dialog.show();
		}
		function editStandard(result) {
			const scopes = ["每日", ...data.slots];
			const nutrients = Object.entries(result.nutrients);
			const labels = new Map(nutrients.map(([key, pair]) => [pair.join(" · "), key]));
			const grid = result.standard.rows.map(row => ({...row, nutrient:result.nutrients[row.key].join(" · ")}));
			const dialog = new frappe.ui.Dialog({title:"供餐营养标准", size:"large", fields:[
				{fieldname:"source", fieldtype:"Data", label:"本园采用的标准与来源", default:result.standard.template ? "" : result.standard.source,
					description:result.standard.template ? "保存自定义指标后，本食堂改为逐日或逐餐校验。" : "此标准用于本食堂的周食谱营养校验。"},
				{fieldname:"rows", fieldtype:"Table", label:"人均指标", data:grid, fields:[
					{fieldname:"scope", fieldtype:"Select", label:"适用范围", options:scopes.join("\n"), in_list_view:1, reqd:1},
					{fieldname:"nutrient", fieldtype:"Select", label:"营养指标及单位", options:[...labels.keys()].join("\n"), in_list_view:1, reqd:1},
					{fieldname:"min", fieldtype:"Data", label:"最低值", in_list_view:1},
					{fieldname:"max", fieldtype:"Data", label:"最高值", in_list_view:1},
				]},
			], primary_action_label:"保存标准", async primary_action(values) {
				const rows = (values.rows || []).map(row => ({scope:row.scope, key:labels.get(row.nutrient), min:row.min, max:row.max}));
				if (!rows.length && !result.standard.rows.length) return frappe.msgprint("请至少添加一项适用于本食堂的营养指标。");
				await frappe.call({method:checks + "save_standard", args:{week_name:name, source:values.source || "", rows:JSON.stringify(rows),
					expected:JSON.stringify(result.standard)}, freeze:true});
				await refreshStandard(dialog);
			}});
			dialog.show();
		}
		function jump(date, slot) {
			const index = entries.findIndex(entry => entry.day === date && (slot === "每日" ? entry.state === "scheduled" : entry.slot === slot));
			if (index < 0) return;
			selectMeal(index, false, false);
			panel.find('[data-meal-index="' + index + '"]')[0]?.scrollIntoView({block:"nearest", inline:"nearest"});
			paintNutrition();
		}
		function paintNutrition() {
			const panel = nutrition.empty();
			const result = state.nutrition;
			if (!result) {
				el(panel, "p", "", "正在读取营养和食材数据…");
				return;
			}
			const metric = metricFor(result, "energy");
			const passed = result.compliance.week;
			const template = Boolean(result.standard.template);
			const status = result.historical_standard_missing ? "无历史依据" : template ?
				(result.standard_notice ? "待补学籍" : "待核对") : result.standard.rows.length ? "待校验" : "待配置";
			coverage.number.text(passed.rate != null ? passed.rate + "%" : status);
			standardLink.toggle(Boolean(result.standard_notice)).find("span:last").text(
				result.can_configure && !template ? (result.standard.rows.length ? "配置营养标准" : "使用内置模板") : "查看处理说明");
			const calculation = template ? "按各供餐日分龄人数加权，逐项比较周均供给和目标。每日达标项占比另算。" :
				"按已配置的每日和分餐指标逐项核对。";
			coverage.card.attr("title", calculation + "已核对 " + passed.checked + " / " + passed.expected +
				" 项。估算值参与计算，资料不全时不显示整周达标率。");
			rateBadge.text(passed.rate === 100 ? "达标" : "需关注")
				.toggleClass("is-attention", passed.rate !== 100).toggle(passed.rate != null);
			purchase.number.text(result.ingredient_count + " 种");
			purchaseLink.toggle(result.ingredient_count > 0);
			for (const day of result.days) {
				const value = metricFor(day, "energy");
				const badge = days.get(day.date)?.empty();
				if (!badge || !value?.total) continue;
				const covered = complete(value);
				const compliance = result.compliance.days[day.date];
				const rate = compliance?.rate;
				const passed = covered && rate === 100;
				const attention = !covered || (rate != null && rate < 100);
				badge.toggleClass("is-passed", passed).toggleClass("is-incomplete", attention);
				mark(badge, attention ? "triangle-alert" : passed ? "check" : "flame");
				el(badge, "span", "", covered ? Math.round(value.value).toLocaleString("zh-CN") + " kcal" : "资料待补");
				if (covered && rate != null) el(badge, "small", "", passed ? "达标" : "需关注");
				else if (covered && compliance?.expected) el(badge, "small", "", "待核对");
			}
			for (const dish of result.dishes) {
				dishEnergy.get([dish.date,dish.meal,dish.bom].join("|"))?.text(dish.energy == null
					? "营养资料待补" : Math.round(dish.energy) + " kcal");
			}
			if (result.metrics.some(row => row.estimated)) {
				el(panel, "p", "tgy-wb-pick-hint", "部分指标含相近食材估算值，具体来源见食材营养档案。");
			}
			if (result.standard_notice) {
				el(panel, "p", "tgy-wb-pick-hint", result.standard_notice).attr({"data-standard-notice":"", tabindex:-1});
			}
			if (template || result.standard.rows.length) el(panel, "p", "tgy-wb-pick-hint",
				(template ? result.standard.mode + " · " : "") + result.standard.source);
			if (result.can_configure) {
				button(panel, template ? "调整内置模板" : "使用内置模板", editTemplate, "settings");
				button(panel, "配置营养标准", () => editStandard(result), "settings");
			} else if (!result.has_canteen) {
				button(panel, "查看编排记录", () => frm.layout.select_tab("custom_tjy_week_basic_tab"));
			} else if (result.standard_notice && !result.historical_standard_missing) {
				button(panel, "复制周食谱链接", () => frappe.utils.copy_to_clipboard(window.location.href), "copy");
			}
			if (template) {
				const members = el(panel, "details", "tgy-wb-nutrition-detail");
				el(members, "summary", "", "供餐日分龄人数");
				rosterSummary(members, result.roster);
				el(panel, "strong", "tgy-wb-meal-summary", "周平均 · 人均每日计划供给");
				const table = el(panel, "table", "table table-sm").attr("aria-label", "周平均计划供给和参考目标");
				const header = el(el(table, "thead", ""), "tr", "");
				for (const label of ["指标", "计划", "目标", "差额"]) el(header, "th", "", label);
				const body = el(table, "tbody", "");
				const fmt = n => n == null ? "—" : Number(n.toFixed(2)).toLocaleString("zh-CN");
				for (const row of result.compliance.averages) {
					const tr = el(body, "tr", "");
					el(tr, "th", "", row.label + " (" + row.unit + ")");
					el(tr, "td", "", fmt(row.value) + (row.estimated ? "（含估算）" : ""));
					el(tr, "td", "", fmt(row.min));
					el(tr, "td", row.delta < 0 ? "text-warning" : "", row.delta == null ? row.status : (row.delta > 0 ? "+" : "") + fmt(row.delta));
				}
			}
			const current = selection();
			if (current) {
				el(panel, "strong", "tgy-wb-meal-summary", labelFor(current) + " · 人均");
				const meal = result.meals.find(record => record.date === current.day && record.meal === current.slot);
				if (meal) metricCards(panel, meal.metrics);
				else el(panel, "p", "", "本餐待编排");
				const day = result.days.find(entry => entry.date === current.day);
				if (day && metricFor(day, "energy")?.total) {
					const detail = el(panel, "details", "tgy-wb-nutrition-detail");
					el(detail, "summary", "", "当日营养");
					metricCards(detail, day.metrics, true);
				}
				if (state.tab === "nutrition") showPairing(panel);
			}
			if (metric?.total) {
				const detail = el(panel, "details", "tgy-wb-nutrition-detail");
				el(detail, "summary", "", "整周人均累计 · 能量资料 " + metric.covered + " / " + metric.total);
				metricCards(detail, result.metrics, true);
			}
			const issues = [
				...result.allergies.map(issue => [issue.date, issue.slot, issue.dish + " · " +
					(issue.critical.length ? "禁止共餐 " + issue.critical.join("、") : "需核对忌口 " + issue.caution.join("、"))]),
				...result.compliance.comparisons.filter(issue => !template && issue.status !== "达标").map(issue => {
					const limits = [issue.min == null ? "" : "下限 " + issue.min, issue.max == null ? "" : "上限 " + issue.max].filter(Boolean).join(" / ");
					return [issue.date, issue.scope, issue.label + issue.status +
						(issue.value == null ? "" : " · 计划值 " + Number(issue.value).toFixed(2) + " " + issue.unit) +
						"（" + limits + " " + issue.unit + "）"];
				}),
			];
			const foodIssues = [
				...result.issues.map(row => [row.date, row.meal, row.food + " · " + row.issue]),
				...(result.profile_gaps || []).map(row => [row.date, row.meal, row.food + " · 缺" +
					row.keys.map(k => result.nutrients[k][0]).join("、")]),
			];
			const deviations = template ? result.compliance.comparisons.filter(row => row.status === "低于参考目标")
				.map(row => [row.date, row.scope, row.label + "低于参考目标 " + Number((-row.delta).toFixed(2)) + " " + row.unit]) : [];
			for (const [label, rows] of [["食材资料待补", foodIssues], ["单日计划偏低", deviations], ["其他待核对", issues]]) {
				if (!rows.length) continue;
				const list = el(panel, "details", "tgy-wb-nutrition-detail").prop("open", !template);
				el(list, "summary", "", label + "（" + rows.length + " 项）");
				const body = el(list, "div", "tgy-wb-issues");
				for (const [date, slot, message] of rows)
					button(body, date.slice(5) + " " + slot + " · " + message, () => jump(date, slot), "triangle-alert");
			}
			button(panel, "查看营养分析", reportLink);
		}
		let checkingRequest;
		function checkNutrition() {
			if (checkingRequest) return checkingRequest;
			checkingRequest = Promise.resolve(frappe.call({method:checks + "diagnostics", args:{week_name:name}, type:"GET"}))
				.then(({message}) => {
					if (!valid()) return;
					state.nutrition = message;
					paintNutrition();
					return message;
				}).catch(() => {
					if (valid()) {
						coverage.number.text("读取失败");
						purchase.number.text("读取失败");
						el(nutrition.empty(), "p", "", "营养校验暂不可用。");
						button(nutrition, "重试", () => checkNutrition());
					}
				}).finally(() => {
					checkingRequest = null;
				});
			return checkingRequest;
		}

		return {board, paintDishes, selectMeal, bindCell, dayHeader(cell, day) {
			days.set(day, el(cell,"span","tgy-wb-day-energy").attr("title", "已编排餐次的人均计划能量"));
		}, finish() {
			if (editing && available.length) selectMeal(state.target);
			paintNutrition();
			choose(editing && links[state.tab] ? state.tab : "nutrition");
			highlight();
			if (!state.nutrition) checkNutrition();
		}};
	}

	frappe.tjyWeeklyMenuWorkspace = {mount};
})();
