(() => {
	const report = "Weekly Recipe Nutrition Analysis";
	const normalized = value => String(value || "").trim().toLocaleLowerCase();
	const energy = value => value?.metrics?.find(row => row.key === "energy");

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

	function mount(frm, panel, data, entries, counts, actions, dishArt) {
		const tabs = frm.layout.tab_link_container?.closest(".form-tabs-list");
		const pane = panel.closest(".tab-pane");
		if (!tabs?.length || !pane?.length) return;
		const {doc} = frm;
		const name = doc.name;
		const key = name + "/" + doc.modified;
		const previous = frm.__tgy_workspace_state;
		const state = frm.__tgy_workspace_state = previous?.key === key ? previous : {key};
		const valid = () => window.cur_frm === frm && frm.doc.name === name &&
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

		pane.addClass("tgy-week-workbench-pane");
		frm.layout.wrapper.addClass("tgy-week-workbench-layout").find(".tgy-wb-hero").remove();
		tabs.find('[data-fieldname="custom_tjy_week_basic_tab"]').text("编排记录");
		panel.addClass("tgy-week-workbench");
		const hero = $('<header class="tgy-wb-hero">').insertBefore(tabs);
		const band = el(hero, "div", "tgy-wb-band");
		const lead = el(band, "div", "tgy-wb-lead");
		el(lead, "span", "tgy-wb-book").attr("aria-hidden", "true");
		const text = el(lead, "div", "");
		el(text, "strong", "tgy-wb-site", data.canteen_title || doc.company || "供餐周历");
		const title = el(text, "div", "tgy-wb-title");
		el(title, "h2", "", doc.title || data.days[0] + " 至 " + data.days.at(-1) + " 周食谱");
		el(title, "span", "tgy-wb-pill", doc.docstatus === 2 ? "已取消" : doc.docstatus === 1 ? "已审核" :
			doc.review_pending ? "待审核" : "草稿");
		const cards = el(band, "div", "tgy-wb-metrics");
		function stat(label, icon, value) {
			const card = el(cards, "div", "tgy-wb-metric");
			const row = el(card, "div", "tgy-wb-metric-label");
			mark(row, icon);
			el(row, "span", "", label);
			return {card, number: el(card, "strong", "", value)};
		}
		const planned = stat("已编排餐次", "utensils", counts.scheduled + " / " + counts.total);
		if (counts.total) $("<progress>", {value:counts.scheduled, max:counts.total, "aria-label":"已编排餐次"}).appendTo(planned.card);
		if (counts.stopped) el(planned.card, "small", "", "停餐 " + counts.stopped + " 餐");
		const coverage = stat("能量资料覆盖", "leaf", "待校验");
		const purchase = stat("预计采购品类", "shopping-basket", "待核对");
		const meta = el(hero, "div", "tgy-wb-meta");
		for (const [symbol, value] of [["building-2", doc.company], ["utensils", data.canteen_title],
			["calendar-days", (doc.academic_term || doc.academic_year || "").replace(doc.company + " · ", "")],
			["calendar-range", data.days[0] + " 至 " + data.days.at(-1)]]) {
			if (!value) continue;
			const row = el(meta, "span", "");
			mark(row, symbol);
			el(row, "span", "", value);
		}

		const shortcuts = el(panel, "div", "tgy-wb-shortcuts");
		if (editing) {
			button(shortcuts, "按规则推荐", actions.recommend, "wand-sparkles");
			if (!data.initialized) button(shortcuts, "复制上周", actions.copyPrevious, "copy");
		}
		button(shortcuts, "营养校验", () => { choose("nutrition"); checkNutrition(); }, "shield-check").prop("disabled", !counts.scheduled);
		const submit = button(shortcuts, "提交审核", actions.send, "send", true);
		const updateSubmit = () => submit.toggle(Boolean(actions.canSend()));
		frm.layout.wrapper.off("tgy-week-handoff.workbench").on("tgy-week-handoff.workbench", updateSubmit);
		updateSubmit();

		const workspace = el(panel, "div", "tgy-wb-layout");
		const board = el(workspace, "section", "tgy-wb-board");
		const tools = el(board, "div", "tgy-wb-toolbar");
		const aside = el(workspace, "aside", "tgy-wb-aside");
		const nav = el(aside, "div", "tgy-wb-side-tabs").attr("aria-label", "菜品与营养");
		const targetRow = el(aside, "div", "tgy-wb-target");
		const body = el(aside, "div", "tgy-wb-side-body");
		const panes = {};
		const links = {};
		const labels = editing ? [["catalog","菜品库"],["recommend","推荐菜品"],["nutrition","营养提醒"]] : [["nutrition","营养提醒"]];
		for (const [id, label] of labels) {
			links[id] = button(nav, label, () => { choose(id); if (id === "recommend") recommend(); });
			panes[id] = el(body, "section", "tgy-wb-side-pane");
		}
		function choose(id) {
			state.tab = id;
			for (const name of Object.keys(panes)) {
				panes[name].toggle(name === id);
				links[name].attr("aria-pressed", String(name === id));
			}
			targetRow.toggle(Boolean(editing && id !== "nutrition" && available.length));
		}

		const days = new Map();
		const dishEnergy = new Map();
		const marked = [];
		let query;
		let ticket = 0;
		let checking = false;
		let trial;
		let choice = 0;
		if (editing && available.length) {
			const picker = $('<select class="form-control" aria-label="选菜餐次">').appendTo(targetRow);
			available.forEach(row => $("<option>", {value:row.index}).text(row.day.slice(5) + " " + row.slot).appendTo(picker));
			picker.val(String(state.target)).on("change", () => {
				state.target = Number(picker.val());
				if (state.tab === "recommend") recommend();
				else catalog();
			});
			button(tools, "添加菜品", () => actions.open(state.target), "plus", true);
			query = $('<input type="search" class="form-control tgy-wb-search" placeholder="搜索菜品" aria-label="搜索菜品">').appendTo(tools);
			query.on("input", frappe.utils.debounce(() => { choose("catalog"); catalog(); }, 280));
			button(tools, "批量推荐", actions.recommend, "layers");
			button(tools, "清空本餐", () => actions.open(state.target, {clear:true}), "trash-2");
		}
		if (counts.scheduled) {
			button(tools, "标记过敏原", () => frappe.prompt({
				fieldname:"query", fieldtype:"Data", label:"配方过敏原标注关键词", default:state.allergens,
				description:"按现有配方标注查找。清空关键词可取消标记。",
			}, values => { state.allergens = normalized(values.query); highlight(); }, "标记过敏原", "应用"), "filter");
			button(tools, "查看食材用量", () => {
				const preview = frm.custom_buttons?.[__("采购需求预览")];
				if (preview?.length) preview.trigger("click");
				else frappe.set_route("query-report", "Meal Ingredient Requirements", {week_name: name});
			}, "chart-no-axes-column");
		}
		function countPurchase(preview) {
			if (!preview?.rows) return;
			const items = new Set(preview.rows.filter(row => row.status === "purchase" && Number(row.purchase_qty) > 0).map(row => row.item_code));
			purchase.number.text(preview.blockers?.length ? "待核对" : items.size + " 种");
		}
		frm.layout.wrapper.off("tgy-week-purchase.workbench").on("tgy-week-purchase.workbench", (_event, preview) => countPurchase(preview));
		if (frm.__tgy_week_purchase?.key === key) countPurchase(frm.__tgy_week_purchase.preview);

		function highlight() {
			for (const [chip, dish] of marked) chip.toggleClass("tgy-wb-allergen",
				Boolean(state.allergens && normalized(dish.allergens).includes(state.allergens)));
		}
		function paintDishes(cell, meal, index, writable) {
			const dishes = meal.dishes?.length ? meal.dishes : meal.menu.split("、").map(name => ({name}));
			const block = el(cell, "div", "tgy-wb-dishes");
			let first;
			for (const dish of dishes) {
				const chip = el(block, "div", "tgy-wb-dish");
				const detail = el(chip, writable ? "button" : "div", "tgy-wb-dish-detail");
				if (writable) detail.attr({type:"button", "aria-label":"编辑 " + dish.name}).on("click", () => actions.open(index));
				dishArt(detail, dish);
				const copy = el(detail, "div", "tgy-wb-dish-copy");
				el(copy, "span", "tgy-wb-dish-name", dish.name).attr("title", dish.name);
				dishEnergy.set([meal.date,meal.slot,dish.bom].join("|"), el(copy, "small", "tgy-wb-kcal"));
				if (writable && dish.bom) el(chip, "button", "tgy-wb-remove", "×")
					.attr({type:"button", "aria-label":"移除 " + dish.name}).on("click", () => actions.open(index, {remove:dish.bom}));
				marked.push([chip,dish]);
				first ||= detail;
			}
			return first;
		}
		function showOptions(panel, dishes) {
			for (const dish of dishes) {
				const row = el(panel, "div", "tgy-wb-option");
				dishArt(row, dish);
				const copy = el(row, "div", "");
				el(copy, "strong", "", dish.name);
				const subtitle = dish.reason || (dish.bom ? dish.category : dish.status);
				if (subtitle) el(copy, "small", "", subtitle);
				if (dish.bom) el(row, "button", "tgy-wb-option-add", "+").attr({type:"button", "aria-label":"添加 " + dish.name})
					.on("click", () => actions.open(state.target, {add:dish}));
			}
		}
		async function catalog(start = 0) {
			const panel = panes.catalog;
			const row = available.find(entry => entry.index === state.target);
			if (!panel || !row) return;
			const own = ++ticket;
			el(panel.empty(), "p", "", "正在查找菜品…");
			try {
				const list = await actions.call("dishes", {week_name:name, meal_type:row.slot, search:query?.val() || "", start});
				if (!valid() || own !== ticket) return;
				panel.empty();
				if (!list.rows.length) el(panel, "p", "", list.message || "暂无匹配菜品。");
				showOptions(panel, list.rows);
				if (start) button(panel, "上一页", () => catalog(Math.max(0, start - list.page_size)));
				if (list.has_more) button(panel, "下一页", () => catalog(start + list.page_size));
			} catch {
				if (valid() && own === ticket) el(panel.empty(), "p", "", "菜品库读取失败。");
			}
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
			agePicker.val(age).on("change", () => { state.age = agePicker.val(); trial = null; choice = 0; recommend(); });
			const results = el(panel, "div", "");
			el(results, "p", "", "正在读取推荐…");
			try {
				if (!trial) {
					const args = {company:doc.company, age};
					const {message:settings} = await frappe.call({method:"tongjianyun.menu_recommendations.settings", args, type:"GET"});
					if (!valid() || own !== ticket) return;
					if (!settings?.active) {
						el(results.empty(), "p", "", age + "年龄组尚未启用配餐规则。");
						button(results, "打开配餐推荐规则", actions.recommend);
						return;
					}
					const {message} = await frappe.call({method:"tongjianyun.menu_recommendations.preview",
						args:{...args, week_name:name}, type:"POST"});
					if (!valid() || own !== ticket) return;
					trial = message;
				}
				if (!valid() || own !== ticket) return;
				results.empty();
				if (rotate) choice++;
				const cell = trial.cells.find(c => c.day === row.day && c.slot === row.slot);
				const suggestions = (cell?.dishes || []).flatMap(part => {
					const choices = part.choices?.length ? part.choices : part.selected ? [part.selected] : [];
					const dish = choices[choice % choices.length];
					return dish ? [{...dish,name:dish.label}] : [];
				});
				if (!suggestions.length) el(results, "p", "", "本餐暂无推荐，可从菜品库选菜。");
				else {
					if (cell.dishes.some(dish => dish.choices?.length > 1)) button(bar, "换一批", () => recommend(true), "refresh-cw");
					showOptions(results, suggestions);
				}
			} catch {
				if (valid() && own === ticket) {
					el(results.empty(), "p", "", "推荐读取失败，可打开规则页核对。");
					button(results, "打开配餐推荐规则", actions.recommend);
				}
			}
		}

		function paintNutrition() {
			const panel = panes.nutrition.empty();
			const result = state.nutrition;
			const metric = energy(result);
			if (!metric?.total) {
				el(panel, "p", "", counts.scheduled ? "运行营养校验，查看能量数据与资料缺项。" : "编排菜品后可校验营养资料。");
				if (counts.scheduled) button(panel, "营养校验", checkNutrition);
				return;
			}
			coverage.number.text(metric.covered + " / " + metric.total);
			for (const day of result.days || []) {
				const value = energy(day);
				days.get(day.date)?.text(value?.total ? (value.covered === value.total
					? Math.round(value.value) + " kcal / 人" : "能量资料待补") : "");
			}
			for (const dish of result.dishes || []) {
				dishEnergy.get([dish.date,dish.meal,dish.bom].join("|"))?.text(Math.round(dish.energy) + " kcal / 人");
			}
			el(panel,"p","","已覆盖 " + metric.covered + " / " + metric.total + " 条食材能量资料。");
			for (const issue of (result.issues || []).slice(0,6)) {
				el(panel,"p","tgy-wb-warning", issue.date.slice(5) + " " + issue.meal + " · " + issue.food + " · " + issue.issue);
			}
			if (result.issues?.length > 6) el(panel,"p","","另有 " + (result.issues.length - 6) + " 项待核对。");
			button(panel,"查看营养分析",reportLink);
		}
		async function checkNutrition() {
			if (!counts.scheduled || checking) return;
			checking = true;
			el(panes.nutrition.empty(),"p","","正在按已审核营养档案计算…");
			try {
				const {message} = await frappe.call({method:"tongjianyun.weekly_nutrition_api.calculate_profiles",
					args:{week_name:name}, type:"GET"});
				if (!valid()) return;
				state.nutrition = message;
				paintNutrition();
			} catch {
				if (valid()) {
					el(panes.nutrition.empty(),"p","","营养校验暂不可用。");
					button(panes.nutrition,"查看营养分析",reportLink);
				}
			} finally {
				checking = false;
			}
		}

		return {board, paintDishes, dayHeader(cell, day) {
			days.set(day, el(cell,"span","tgy-wb-day-energy").attr("title", "已编排餐次的人均计划能量"));
		}, finish() {
			choose(panes[state.tab] ? state.tab : "nutrition");
			highlight();
			paintNutrition();
			if (state.tab === "catalog") catalog();
			if (state.tab === "recommend") recommend();
		}};
	}

	frappe.tjyWeeklyMenuWorkspace = {mount};
})();
