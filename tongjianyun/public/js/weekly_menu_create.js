(() => {
	const formState = new WeakMap();
	const monday = day => frappe.datetime.add_days(day, -((new Date(day + "T00:00:00Z").getUTCDay() + 6) % 7));
	const createForm = frm => frm.is_new() && !frm.doc.amended_from;

	function match(names, current) {
		if (!names || names.includes(current)) return current;
		return names.length === 1 ? names[0] : "";
	}

	async function defaults(frm, state) {
		const doc = frm.doc;
		const {company, week_start} = doc;
		const key = JSON.stringify([company, week_start]);
		const sequence = ++state.sequence;
		if (key !== state.key) {
			state.key = key;
			state.options = null;
			state.pending = company ? frappe.call({
				method: "tongjianyun.weekly_menu_editor.creation_options", type: "GET", args: {company, week_start}
			}).then(r => r.message) : Promise.resolve({canteens: [], warehouses: [], years: [], terms: []});
		}
		let options;
		try {
			options = await state.pending;
		} catch {
			if (sequence === state.sequence) state.key = null;
			return;
		}
		if (sequence !== state.sequence || frm.doc !== doc || !createForm(frm) || company !== doc.company || week_start !== doc.week_start) return;
		state.options = options;
		const site = match(options.canteens?.map(row => row.name), doc.custom_tjy_canteen);
		const year = match(options.years?.map(row => row.name), doc.academic_year);
		const terms = options.terms?.filter(row => row.academic_year === year).map(row => row.name);
		const preferred = options.canteens?.find(row => row.name === site)?.raw_warehouse;
		let warehouse = doc.raw_material_warehouse;
		if (state.site !== site && warehouse === state.preferred) warehouse = "";
		if (options.warehouses && !options.warehouses.includes(warehouse)) {
			warehouse = options.warehouses.includes(preferred) ? preferred : match(options.warehouses, warehouse);
		}
		state.site = site;
		state.preferred = preferred;
		const values = {custom_tjy_canteen: site, raw_material_warehouse: warehouse, academic_year: year,
			academic_term: match(terms, doc.academic_term)};
		const changes = Object.fromEntries(Object.entries(values).filter(([key, value]) => (doc[key] || "") !== (value || "")));
		if (Object.keys(changes).length) await frm.set_value(changes);
	}

	function save(frm, button) {
		const required = {company:"请选择园所", week_start:"请选择供餐周", raw_material_warehouse:"请选择原料仓库"};
		let first;
		for (const [name, message] of Object.entries(required)) {
			const field = frm.fields_dict[name];
			field.$wrapper.find(".tgy-create-error").remove();
			if (frm.doc[name]) continue;
			$("<div>", {class:"tgy-create-error", role:"alert"}).text(message).appendTo(field.$wrapper);
			first ??= field;
		}
		if (first) return first.$input?.trigger("focus");
		return frm.save("Save", null, button);
	}

	function actions(frm) {
		if (!createForm(frm) || frm.toolbar.get_action_status() !== "Save" || !frm.perm[0]?.create || frm.save_disabled
			|| frm.page.btn_primary.attr("data-label") === "保存并开始编排") return;
		frm.page.set_primary_action("保存并开始编排", function () { return save(frm, this); });
	}

	function install(frm, state) {
		const dates = frm.fields_dict.week_start;
		const $input = dates.$wrapper.find(".control-input");
		state.$range = $("<span>", {class:"tgy-create-range", "aria-hidden":"true"}).appendTo($input);
		state.$shortcuts = $("<div>", {class:"tgy-create-shortcuts", role:"group", "aria-label":"快捷选择供餐周"})
			.appendTo(dates.$wrapper.find(".control-input-wrapper"));
		for (const [offset, label] of [[0,"本周"], [7,"下周"]]) {
			$("<button>", {type:"button", "data-offset":offset}).text(label).appendTo(state.$shortcuts)
				.on("click", () => frm.set_value("week_start", frappe.datetime.add_days(monday(frappe.datetime.get_today()), offset)));
		}
		$(frm.wrapper).off("dirty.tjyWeekCreate").on("dirty.tjyWeekCreate", () => {
			if (!createForm(frm)) return;
			actions(frm);
			for (const name of ["company","week_start","raw_material_warehouse"]) {
				if (frm.doc[name]) frm.fields_dict[name].$wrapper.find(".tgy-create-error").remove();
			}
		});
	}

	function render(frm) {
		if (!createForm(frm)) return;
		let state = formState.get(frm);
		if (!state?.$range[0]?.isConnected) {
			state = {sequence:0};
			formState.set(frm, state);
			install(frm, state);
		}
		const today = monday(frappe.datetime.get_today());
		if (state.doc !== frm.doc) {
			state.doc = frm.doc;
			state.key = null;
			state.site = state.preferred = null;
			frm.layout.wrapper.find(".tgy-create-error").remove();
			if (!frm.doc.week_start) frm.set_value("week_start", today);
		}
		const start = frm.doc.week_start;
		if (start && monday(start) !== start) {
			frm.set_value("week_start", monday(start));
			return;
		}
		const end = start && frappe.datetime.add_days(start, 6);
		state.$range.text(start ? start.replaceAll("-", ".") + " — " + (end.slice(0,4) === start.slice(0,4) ? end.slice(5) : end).replaceAll("-", ".") : "选择供餐周");
		state.$shortcuts.find("button").each(function () {
			$(this).attr("aria-pressed", String(start === frappe.datetime.add_days(today, Number(this.dataset.offset))));
		});
		const crumbs = frm.page.breadcrumbs || [];
		if (crumbs.length >= 2 && crumbs.at(-1).label !== "新建周食谱") {
			const items = crumbs.map(item => ({...item}));
			items.at(-2).label = "自定义周食谱";
			items.at(-1).label = items.at(-1).title = "新建周食谱";
			frm.page.set_breadcrumbs(items);
		}
		actions(frm);
		state.updating = defaults(frm, state);
		return state.updating;
	}

	function periodQuery(frm, field) {
		const opts = createForm(frm) && formState.get(frm)?.options;
		if (field === "academic_year" && opts?.years) return {filters:{name:["in", opts.years.map(r => r.name)]}};
		if (field === "academic_term") {
			const year = frm.doc.academic_year;
			if (opts?.terms) return {filters:{name:["in", opts.terms.filter(r => !year || r.academic_year === year).map(r => r.name)]}};
			if (year && createForm(frm)) return {filters:{academic_year:year}};
		}
		return {};
	}

	async function settle(frm) {
		const state = formState.get(frm);
		if (!state || !createForm(frm)) return;
		let update;
		do {
			update = state.updating;
			await update;
		} while (update !== state.updating);
	}

	window.tjyWeeklyMenuCreate = {render, periodQuery, settle};
})();
