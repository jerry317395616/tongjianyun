(() => {
	const type = "Tongjianyun Meal Weekly Task";
	const settings = frappe.listview_settings[type] ||= {};
	const previous = settings.refresh;
	const purposes = {
		"食谱审核": ["book-open", "核对本周供餐菜单"],
		"准备采购": ["shopping-cart", "按食谱核对采购需求"],
		"逐餐供餐与日结": ["calendar-days", "跟进供餐执行记录"],
		"周核销": ["clipboard-check", "汇总一周厨房收支"]
	};
	settings.add_fields = [...new Set([...(settings.add_fields || []), "week_start", "task_kind", "assigned_to", "canteen"])];
	const css = "/assets/tongjianyun/css/weekly_tasks.css";

	function monday() {
		const today = frappe.datetime.get_today();
		const weekday = new Date(today + "T12:00:00Z").getUTCDay();
		return frappe.datetime.add_days(today, -((weekday + 6) % 7));
	}

	function filtersFor(list, field) {
		return list.filter_area.get().filter(f => f[0] === type && f[1] === field);
	}

	function shortcut(bar, list, label, icon, field, value) {
		const filters = filtersFor(list, field);
		const active = filters.length === 1 && filters[0][2] === "=" && filters[0][3] === value;
		const locked = filters.some(f => f[4] || f[2] !== "=") || filters.length > 1;
		const btn = $("<button>", {type:"button", class:"twt-shortcut", "aria-pressed":String(active)})
			.prop("disabled", locked).append(frappe.utils.icon(icon, "sm"), document.createTextNode(label)).appendTo(bar);
		if (locked) btn.attr("title", "请在筛选与排序中调整已设置的条件");
		btn.on("click", async () => {
			if (list._twtFiltering) return;
			list._twtFiltering = true;
			btn.prop("disabled", true);
			try {
				if (filters.length) await list.filter_area.remove(field);
				if (!active) await list.filter_area.add([[type, field, "=", value]], false);
				list.start = 0;
				await list.refresh();
			} finally {
				list._twtFiltering = false;
				btn.prop("disabled", false);
			}
		});
	}

	function metric(panel, label, value) {
		const cell = $("<div>").appendTo(panel);
		$("<dt>").text(label).appendTo(cell);
		$("<dd>").text(value).appendTo(cell);
	}

	function render(list) {
		const main = list.page.main;
		main.addClass("twt-list-page");
		let hero = main.children(".twt-list-head");
		if (!hero.length) hero = $("<section>", {class:"twt-list-head", "aria-label":"每周任务概览"}).prependTo(main);
		hero.empty();
		const lead = $("<div>", {class:"twt-list-lead"}).appendTo(hero);
		const range = filtersFor(list,"week_start");
		if (range.length === 1 && range[0][2] === "=" && /^\d{4}-\d{2}-\d{2}$/.test(range[0][3])) {
			$("<div>", {class:"twt-period"}).text("供餐周 · " + range[0][3] + " 起").appendTo(lead);
		}
		$("<h2>").text("每周膳食任务").appendTo(lead);
		$("<p>").text("按供餐周查看责任人和截止日，打开任务办理食谱、采购或供餐复核。").appendTo(lead);
		const bar = $("<div>", {class:"twt-shortcuts", role:"group", "aria-label":"任务快捷筛选"}).appendTo(lead);
		shortcut(bar, list, "本周", "calendar-days", "week_start", monday());
		shortcut(bar, list, "我负责的", "user", "assigned_to", frappe.session.user);
		const rows = list.data || [];
		const stats = $("<dl>", {class:"twt-list-stats", "aria-label":"本页统计"}).appendTo(hero);
		metric(stats, "本页任务", rows.length);
		metric(stats, "涉及食堂", new Set(rows.map(r => r.canteen).filter(Boolean)).size);
		metric(stats, "责任人", new Set(rows.map(r => r.assigned_to).filter(Boolean)).size);

		const byName = new Map(rows.map(r => [r.name, r]));
		list.$result.find(".list-subject a[data-name]").each((_, a) => {
			const info = purposes[byName.get(a.dataset.name)?.task_kind];
			const subject = a.closest(".list-subject");
			if (!info || !subject || subject.querySelector(".twt-row-mark")) return;
			const title = Array.from(subject.children).find(child => child.contains(a));
			$("<span>", {class:"twt-row-mark", "aria-hidden":"true"}).append(frappe.utils.icon(info[0], "sm")).insertBefore(title);
			a.setAttribute("aria-label", a.textContent.trim() + "，" + info[1]);
		});
	}
	settings.refresh = function(list) {
		previous?.call(this, list);
		frappe.require(css);
		render(list);
	};
})();
