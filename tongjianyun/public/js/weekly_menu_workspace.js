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
		state.tab ||= editing ? "recommend" : "nutrition";
		state.age ||= "3～6岁";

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

		const shortcuts = el(tabs, "div", "tgy-wb-shortcuts");
		if (editing) {
			button(shortcuts, "按规则推荐", actions.recommend, "wand-sparkles");
			if (!data.initialized) button(shortcuts, "复制上周", actions.copyPrevious, "copy");
		}
		button(shortcuts, "营养校验", () => { choose("nutrition"); checkNutrition(true); }, "shield-check").prop("disabled", !counts.scheduled);
		const submit = button(shortcuts, "提交审核", actions.send, "send", true);
		const updateSubmit = () => submit.toggle(Boolean(actions.canSend()));
		frm.layout.wrapper.off("tgy-week-handoff.workbench").on("tgy-week-handoff.workbench", updateSubmit);
		updateSubmit();

		const workspace = el(panel, "div", "tgy-wb-layout");
		const board = el(workspace, "section", "tgy-wb-board");
		const tools = el(board, "div", "tgy-wb-toolbar");
		const aside = el(workspace, "aside", "tgy-wb-aside");
		const choices = el(aside, "section", "tgy-wb-side-card");
		const nav = el(choices, "div", "tgy-wb-side-tabs").attr("aria-label", "菜品与营养");
		const targetRow = el(choices, "div", "tgy-wb-target");
		const body = el(choices, "div", "tgy-wb-side-body");
		const nutritionCard = el(aside, "section", "tgy-wb-side-card tgy-wb-nutrition").attr("aria-label", "营养提醒");
		const nutritionHeading = el(nutritionCard, "h3", "tgy-wb-nutrition-title");
		mark(nutritionHeading, "leaf");
		el(nutritionHeading, "span", "", "营养提醒");
		const nutrition = el(nutritionCard, "div", "tgy-wb-side-pane");
		choices.toggle(editing && available.length > 0);
		const panes = {};
		const links = {};
		for (const [id, label] of [["catalog","菜品库"],["recommend","推荐菜品"],["nutrition","营养提醒"]]) {
			links[id] = button(nav, label, () => {
				choose(id);
				if (id === "nutrition") nutritionCard[0].scrollIntoView({block:"nearest", behavior:"instant"});
			});
			if (id !== "nutrition") panes[id] = el(body, "section", "tgy-wb-side-pane");
		}
		function choose(id) {
			if (id !== "nutrition") state.tab = id;
			for (const name of Object.keys(links)) links[name].attr("aria-pressed", String(name === id));
			for (const name of Object.keys(panes)) panes[name].toggle(state.tab === name);
			nutritionCard.toggleClass("is-selected", id === "nutrition");
			if (id === "catalog") catalog();
			if (id === "recommend") recommend();
		}

		const days = new Map();
		const dishEnergy = new Map();
		const marked = [];
		let picker, copy, clear, query;
		const labelFor = row => row.day.slice(5) + " " + row.slot;
		const targets = available.filter(row => row.state === "pending");
		const selection = () => available.find(row => row.index === state.target);
		let ticket = 0;
		let checking = false;
		let trial;
		let choice = 0;
		function selectMeal(index) {
			if (!editing || !available.some(row => row.index === index)) return;
			const changed = state.target !== index;
			state.target = index;
			picker.val(String(index));
			const hasMenu = selection().state === "scheduled";
			copy.prop("disabled", !hasMenu || !targets.length);
			clear.prop("disabled", !hasMenu);
			panel.find(".tgy-wb-current-cell").removeClass("tgy-wb-current-cell");
			panel.find('[data-meal-index="' + index + '"]').addClass("tgy-wb-current-cell");
			if (changed) choose(state.tab);
		}

		if (editing && available.length) {
			el(targetRow, "label", "", "当前餐次").attr("for", "tgy-wb-target-meal");
			picker = $('<select id="tgy-wb-target-meal" class="form-control">').appendTo(targetRow);
			available.forEach(row => $("<option>", {value:row.index}).text(labelFor(row)).appendTo(picker));
			picker.on("change", () => selectMeal(Number(picker.val())));
			button(tools, "添加菜品", () => actions.open(state.target), "plus", true);
			query = $('<input type="search" class="form-control tgy-wb-search" placeholder="搜索菜品（如番茄炒蛋、牛奶）" aria-label="搜索菜品">').appendTo(tools);
			query.on("input", frappe.utils.debounce(() => choose("catalog"), 280));
			button(tools, "批量应用", actions.recommend, "layers").attr("title", "打开推荐规则，批量填入可编排餐次");
			copy = button(tools, "复制到餐别", copyMeal, "copy").attr("title", "从当前已编排餐次复制到本周一个空白餐次");
			clear = button(tools, "清空本餐", () => actions.open(state.target, {clear:true}), "trash-2");
		}
		function copyMeal() {
			const source = selection();
			if (source?.state !== "scheduled" || !targets.length) return;
			const options = new Map(targets.map(row => [labelFor(row), row]));
			frappe.prompt({
				fieldname:"target", fieldtype:"Select", label:"目标餐次", options:["", ...options.keys()].join("\n"), reqd:1,
				description:"来源：" + labelFor(source) + "。复制菜品与标准配方，供餐人数按目标餐次计算。",
			}, values => {
				const target = options.get(values.target);
				if (valid() && target) actions.copyMeal(source, target);
			}, "复制到餐别", "复制菜品");
		}
		let filterStatus;
		if (counts.scheduled) {
			button(tools, "筛选过敏原", () => frappe.prompt({
				fieldname:"query", fieldtype:"Data", label:"配方过敏原标注关键词", default:state.allergens,
				description:"高亮含该关键词的配方标注，输入为空时显示全部。",
			}, values => { state.allergens = normalized(values.query); highlight(); }, "筛选过敏原", "应用"), "filter");
			button(tools, "查看食材用量", () => {
				const preview = frm.custom_buttons?.[__("采购需求预览")];
				if (preview?.length) preview.trigger("click");
				else frappe.set_route("query-report", "Meal Ingredient Requirements", {week_name: name});
			}, "chart-no-axes-column");
			filterStatus = el(tools, "span", "tgy-wb-filter-status").attr("role", "status").hide();
		}
		function countPurchase(preview) {
			if (!preview?.rows) return;
			const items = new Set(preview.rows.filter(row => row.status === "purchase" && Number(row.purchase_qty) > 0).map(row => row.item_code));
			purchase.number.text(preview.blockers?.length ? "待核对" : items.size + " 种");
		}
		frm.layout.wrapper.off("tgy-week-purchase.workbench").on("tgy-week-purchase.workbench", (_event, preview) => countPurchase(preview));
		if (frm.__tgy_week_purchase?.key === key) countPurchase(frm.__tgy_week_purchase.preview);

		function highlight() {
			let matches = 0;
			for (const [chip, dish] of marked) {
				const match = Boolean(state.allergens && normalized(dish.allergens).includes(state.allergens));
				chip.toggleClass("tgy-wb-allergen", match);
				if (match) matches++;
			}
			filterStatus?.text(state.allergens ? state.allergens + " · " + matches + " 道菜品标注匹配" : "").toggle(Boolean(state.allergens));
		}
		function paintDishes(cell, meal, index, writable) {
			const dishes = meal.dishes?.length ? meal.dishes : meal.menu.split("、").map(name => ({name}));
			const block = el(cell, "div", "tgy-wb-dishes");
			let first;
			if (meal.headcount > 0) block.attr("title", "计划供餐 " + meal.headcount + " 人");
			for (const dish of dishes) {
				const chip = el(block, "div", "tgy-wb-dish");
				const detail = el(chip, writable ? "button" : "div", "tgy-wb-dish-detail");
				if (writable) detail.attr({type:"button", "aria-label":"编辑 " + dish.name}).on("click", () => { selectMeal(index); actions.open(index); });
				dishArt(detail, dish);
				const copy = el(detail, "div", "tgy-wb-dish-copy");
				el(copy, "span", "tgy-wb-dish-name", dish.name).attr("title", dish.name);
				dishEnergy.set([meal.date,meal.slot,dish.bom].join("|"), el(copy, "small", "tgy-wb-kcal"));
				if (writable && dish.bom) el(chip, "button", "tgy-wb-remove", "×")
					.attr({type:"button", "aria-label":"移除 " + dish.name}).on("click", () => { selectMeal(index); actions.open(index, {remove:dish.bom}); });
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
				const suggestions = new Map();
				for (const part of cell?.dishes || []) {
					const alternatives = [part.selected, ...part.choices].filter(Boolean).filter(dish => !suggestions.has(dish.bom));
					const dish = alternatives[choice % alternatives.length];
					if (dish) suggestions.set(dish.bom, {...dish,name:dish.label});
				}
				if (!suggestions.size) {
					const message = cell?.status === "已编排" ? "本餐已编排，可选择其他空白餐次查看推荐。" :
						"本餐暂无推荐，可从菜品库选菜。";
					el(results, "p", "", message);
				} else {
					if (cell.dishes.some(dish => dish.choices?.length)) button(bar, "换一批", () => recommend(true), "refresh-cw");
					showOptions(results, suggestions.values());
				}
			} catch {
				if (valid() && own === ticket) {
					el(results.empty(), "p", "", "推荐读取失败，可打开规则页核对。");
					button(results, "打开配餐推荐规则", actions.recommend);
				}
			}
		}

		function paintNutrition() {
			const panel = nutrition.empty();
			const result = state.nutrition;
			const metric = energy(result);
			if (!metric?.total) {
				el(panel, "p", "", counts.scheduled ? "运行营养校验，查看能量数据与资料缺项。" : "编排菜品后可校验营养资料。");
				if (counts.scheduled) button(panel, "营养校验", checkNutrition);
				return;
			}
			coverage.number.text(Math.round(100 * metric.covered / metric.total) + "%");
			coverage.card.attr("title", "覆盖 " + metric.covered + " / " + metric.total + " 条食材能量资料");
			for (const day of result.days || []) {
				const value = energy(day);
				const badge = days.get(day.date)?.empty();
				if (!badge || !value?.total) continue;
				const complete = value.covered === value.total;
				badge.toggleClass("is-incomplete", !complete);
				mark(badge, complete ? "flame" : "triangle-alert");
				el(badge, "span", "", complete ? Math.round(value.value).toLocaleString("zh-CN") + " kcal / 人" : "资料待补");
				if (complete) el(badge, "small", "", "资料齐全");
			}
			for (const dish of result.dishes || []) {
				dishEnergy.get([dish.date,dish.meal,dish.bom].join("|"))?.text(Math.round(dish.energy) + " kcal / 人");
			}
			el(panel,"p","","已覆盖 " + metric.covered + " / " + metric.total + " 条食材能量资料。");
			for (const issue of (result.issues || []).slice(0,6)) {
				const row = el(panel, "p", "tgy-wb-warning");
				mark(row, "triangle-alert");
				el(row, "span", "", issue.date.slice(5) + " " + issue.meal + " · " + issue.food + " · " + issue.issue);
			}
			if (result.issues?.length > 6) el(panel,"p","","另有 " + (result.issues.length - 6) + " 项待核对。");
			button(panel,"查看营养分析",reportLink);
		}
		async function checkNutrition(reveal = false) {
			if (!counts.scheduled || checking) return;
			checking = true;
			if (reveal) nutritionCard[0].scrollIntoView({block:"nearest", behavior:"instant"});
			el(nutrition.empty(),"p","","正在按已审核营养档案计算…");
			try {
				const {message} = await frappe.call({method:"tongjianyun.weekly_nutrition_api.calculate_profiles",
					args:{week_name:name}, type:"GET"});
				if (!valid()) return;
				state.nutrition = message;
				paintNutrition();
			} catch {
				if (valid()) {
					el(nutrition.empty(),"p","","营养校验暂不可用。");
					button(nutrition,"查看营养分析",reportLink);
				}
			} finally {
				checking = false;
			}
		}

		return {board, paintDishes, selectMeal, dayHeader(cell, day) {
			days.set(day, el(cell,"span","tgy-wb-day-energy").attr("title", "已编排餐次的人均计划能量"));
		}, finish() {
			if (editing && available.length) selectMeal(state.target);
			choose(panes[state.tab] ? state.tab : "nutrition");
			highlight();
			paintNutrition();
		}};
	}

	frappe.tjyWeeklyMenuWorkspace = {mount};
})();
