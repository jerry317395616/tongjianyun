(() => {
	const type = "Tongjianyun Meal Weekly Task";
	const projectType = "Tongjianyun Meal Term Project";
	const settings = frappe.listview_settings[type] ||= {};
	const previous = settings.refresh;
	const stages = [
		["编排周食谱", "edit", "编排菜品并送审", "menu"],
		["食谱审核", "book-open", "核对本周菜单", "menu"],
		["准备采购", "shopping-cart", "跟进食材需求", "buy"],
		["逐餐供餐与日结", "calendar-days", "查看每日供餐记录", "serve"],
		["周核销", "clipboard-check", "复核一周厨房收支", "close"],
		["供餐方菜单公示", "book-open", "登记园外菜单", "menu"],
		["到园成品交接", "clipboard-check", "核对到园餐次", "serve"]
	];
	settings.add_fields = [...new Set([...(settings.add_fields || []), "week_start", "task_kind", "assigned_to", "due_date", "canteen"])];
	const css = "/assets/tongjianyun/css/weekly_tasks.css";

	function filtersFor(list, field) {
		return list.filter_area.get().filter(f => f[0] === type && f[1] === field);
	}

	function filterButton(list, field, value, label, icon, cls, note) {
		const filters = filtersFor(list, field);
		const active = filters.length === 1 && filters[0][2] === "=" && filters[0][3] === value;
		const locked = filters.length > 1 || filters.some(f => f[4] || f[2] !== "=");
		const btn = $("<button>", {type:"button", class:cls, "aria-pressed":String(active)}).prop("disabled", locked);
		$("<span>", {class:"twt-icon", "aria-hidden":"true"}).append(frappe.utils.icon(icon, "sm")).appendTo(btn);
		const copy = $("<span>", {class:"twt-filter-copy"}).appendTo(btn);
		$("<span>").text(label).appendTo(copy);
		if (note) $("<small>").text(note).appendTo(copy);
		if (locked) btn.attr("title", "请在高级筛选中调整此条件");
		btn.on("click", async () => {
			if (list._twtFiltering) return;
			list._twtFiltering = true;
			btn.prop("disabled", true);
			const key = btn.attr("data-filter-key");
			try {
				const control = list.page.fields_dict[field];
				const toolbarFilter = list.filter_area.get_standard_filters().some(f => f[0] === type && f[1] === field);
				if (control && toolbarFilter) {
					await control.set_value(active ? "" : value);
				} else {
					if (filters.length) await list.filter_area.remove(field);
					if (!active) await list.filter_area.add([[type, field, "=", value]], false);
				}
				list.start = 0;
				await list.refresh();
				if (!document.activeElement || document.activeElement === document.body) {
					list.page.main.find(".twt-list-head button").filter((_, el) => el.dataset.filterKey === key).first().trigger("focus");
				}
			} finally {
				list._twtFiltering = false;
				btn.prop("disabled", locked);
			}
		});
		return btn.attr("data-filter-key", field + "/" + value);
	}

	function setEmpty(list) {
		if (list.data?.length || !list.$no_result?.length) return;
		const filtered = list.filter_area.get().length > 0;
		const box = $("<div>", {class:"twt-empty"});
		$("<span>", {class:"twt-empty-icon", "aria-hidden":"true"}).append(frappe.utils.icon("calendar-days","md")).appendTo(box);
		$("<h3>").text(filtered ? "没有符合条件的任务" : "暂无可查看的每周任务").appendTo(box);
		$("<p>").text(filtered ? "可以取消上方已选条件，或在列表筛选中调整范围。" : "学期膳食项目提交后，系统会按供餐周生成任务并分配责任人。").appendTo(box);
		if (!filtered && frappe.model.can_read(projectType)) {
			$("<button>", {type:"button", class:"twt-action"}).text("查看学期膳食项目").on("click", () => frappe.set_route("List", projectType)).appendTo(box);
		}
		// Keep native actions with their handlers (including create/import when permitted).
		const actions = list.$no_result.find(".btn-new-doc, .btn-import-doc, a[href]").detach();
		if (actions.length) $("<div>", {class:"twt-empty-actions"}).append(actions).appendTo(box);
		list.$no_result.empty().append(box);
	}

	function render(list) {
		const main = list.page.main.addClass("twt-list-page");
		let head = main.children(".twt-list-head");
		if (!head.length) head = $("<section>", {class:"twt-list-head", "aria-label":"每周任务概览"}).prependTo(main);
		head.empty();
		const today = frappe.datetime.get_today();
		const weekday = new Date(today + "T12:00:00Z").getUTCDay();
		const monday = frappe.datetime.add_days(today, -((weekday + 6) % 7));
		const banner = $("<header>", {class:"twt-banner"}).appendTo(head);
		const week = filtersFor(list, "week_start");
		const weekDate = week.length === 1 && week[0][2] === "=" && /^\d{4}-\d{2}-\d{2}$/.test(week[0][3]) && week[0][3];
		const period = weekDate ? "供餐周 · " + weekDate + " 至 " + frappe.datetime.add_days(weekDate, 6) : "今日 · " + today;
		$("<div>", {class:"twt-period"}).append(frappe.utils.icon("calendar-days", "sm"), document.createTextNode(period)).appendTo(banner);
		$("<h2>").text("每周膳食任务").appendTo(banner);
		$("<p>").text("园内供餐从编排食谱开始，园外供餐从登记供餐方菜单开始。").appendTo(banner);

		const stagesBar = $("<div>", {class:"twt-stages", role:"group", "aria-label":"按办理环节筛选"}).appendTo(head);
		for (const [name, icon, note, tone] of stages) {
			filterButton(list, "task_kind", name, name, icon, "twt-stage", note).attr("data-tone",tone).appendTo(stagesBar);
		}
		const line = $("<div>", {class:"twt-list-tools"}).appendTo(head);
		const title = $("<div>", {class:"twt-list-title"}).appendTo(line);
		$("<h3>").text("任务清单").appendTo(title);
		$("<small>").text("已加载 " + (list.data || []).length + " 项").appendTo(title);
		const bar = $("<div>", {class:"twt-shortcuts", role:"group", "aria-label":"快捷筛选"}).appendTo(line);
		filterButton(list, "week_start", monday, "本周", "calendar-days", "twt-shortcut").appendTo(bar);
		filterButton(list, "assigned_to", frappe.session.user, "我负责的", "user", "twt-shortcut").appendTo(bar);
		filterButton(list, "due_date", today, "今日到期", "clock", "twt-shortcut").appendTo(bar);
		setEmpty(list);
	}

	settings.refresh = function(list) {
		previous?.call(this, list);
		frappe.require(css);
		render(list);
	};
})();
