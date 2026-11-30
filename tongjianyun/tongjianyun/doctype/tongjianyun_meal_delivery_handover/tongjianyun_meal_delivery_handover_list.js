(() => {
	const type = "Tongjianyun Meal Delivery Handover";
	const settings = frappe.listview_settings[type] ||= {};
	settings.add_fields = [...new Set([...(settings.add_fields || []), "service_date", "result", "portions", "docstatus"])];
	const previousRefresh = settings.refresh;

	function filterButton(group, list, label, field, value) {
		const currentFilters = () => list.filter_area.get().filter(f => f[0] === type && f[1] === field);
		const filters = currentFilters();
		const active = filters.length === 1 && filters[0][2] === "=" && String(filters[0][3]) === String(value);
		const locked = filters.length > 1 || filters.some(f => f[2] !== "=" || f[4]);
		const control = $("<button>", {type: "button", class: "th-button", "aria-pressed": String(active)})
			.text(label).prop("disabled", locked).appendTo(group);
		if (locked) control.attr("title", "请在筛选与排序中调整已有条件");
		control.on("click", async () => {
			if (list._handoverFiltering) return;
			list._handoverFiltering = true;
			try {
				const selected = currentFilters();
				if (selected.length > 1 || selected.some(f => f[2] !== "=" || f[4])) return;
				const matches = selected.some(f => String(f[3]) === String(value));
				if (selected.length) await list.filter_area.remove(field);
				if (!matches) await list.filter_area.add([[type, field, "=", value]], false);
				list.start = 0;
				await list.refresh();
			} finally {
				list._handoverFiltering = false;
			}
		});
	}

	settings.refresh = function(list) {
		previousRefresh?.call(this, list);
		frappe.require("/assets/tongjianyun/css/finished_meal_handover.css");
		const main = list.page.main.addClass("th-list-page");
		let hero = main.children(".th-list-hero");
		if (!hero.length) hero = $("<section>", {class: "th-hero th-list-hero", "aria-label": "到园交接概览"}).prependTo(main);
		hero.empty();
		const lead = $("<div>", {class: "th-lead"}).appendTo(hero);
		$("<h2>").text("到园成品交接").appendTo(lead);
		$("<p>").text("园外做好的餐食送到园后，按批次核对菜单、份数和时间，登记接收或拒收。").appendTo(lead);
		const controls = $("<div>", {class: "th-filters", role: "group", "aria-label": "交接快捷筛选"}).appendTo(lead);
		filterButton(controls,list,"今天到园","service_date",frappe.datetime.get_today());
		filterButton(controls,list,"待提交","docstatus","0");
		const rows = list.data || [];
		const accepted = rows.filter(r => r.docstatus === 1 && r.result === "接收");
		const metrics = $("<dl>", {class: "th-metrics"}).appendTo(hero);
		for (const [label, number, unit] of [["本页已接收",accepted.reduce((n,r)=>n+(Number(r.portions)||0),0),"份"],["本页待提交",rows.filter(r=>r.docstatus===0).length,"批"]]) {
			const item = $("<div>").appendTo(metrics);
			$("<dt>").text(label).appendTo(item);
			const value = $("<dd>").text(number.toLocaleString()).appendTo(item);
			$("<small>").text(unit).appendTo(value);
		}
		const byName = new Map(rows.map(r => [r.name,r]));
		list.$result.find(".list-row").each((_,row) => {
			const doc = byName.get(row.querySelector(".list-subject a[data-name]")?.dataset.name);
			const cell = row.querySelector('[data-fieldname="result"] .filterable');
			if (!cell || !doc?.result) return;
			cell.classList.add("th-pill");
			cell.classList.toggle("th-accepted", doc.docstatus === 1 && doc.result === "接收");
			cell.classList.toggle("th-refused", doc.docstatus === 1 && doc.result === "拒收");
		});
	};
})();
