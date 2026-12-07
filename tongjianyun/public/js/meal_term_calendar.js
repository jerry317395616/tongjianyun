(() => {
	const dayLength = 86400000;
	const weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];
	const phases = {unplanned: "待编排", review: "待审核", active: "进行中", complete: "已完成"};
	const taskIcons = {
		"编排周食谱": "utensils", "食谱审核": "shield-check", "准备采购": "shopping-cart",
		"逐餐供餐与日结": "clipboard-list", "周核销": "list-checks", "供餐方菜单公示": "book-open",
		"到园成品交接": "package-check",
	};
	const proofs = {
		"编排周食谱": "安排本周餐次、核对人数并送审。", "食谱审核": "由独立审核人提交周食谱。",
		"准备采购": "采购申请已审核，或本周无需采购。", "逐餐供餐与日结": "各供餐日均已日结。",
		"周核销": "厨房周核销已完成。", "供餐方菜单公示": "本周供餐方菜单已公示。",
		"到园成品交接": "按餐核对接收份数，拒收或缺餐须补办。",
	};
	const weeklyTask = "Tongjianyun Meal Weekly Task";
	const weekType = "Meal Planning Week";
	const dayType = "Meal Kitchen Day";

	const date = iso => new Date(iso + "T00:00:00Z");
	const iso = stamp => new Date(stamp).toISOString().slice(0, 10);
	const mondayOffset = day => (date(day).getUTCDay() + 6) % 7;
	const wkLabel = row => "第 " + row.number + " 周";
	const open = (doctype, name) => () => frappe.set_route("Form", doctype, name);
	const icon = name => $('<span class="tjy-term-icon" aria-hidden="true">').html(frappe.utils.icon(name, "md"));

	function label(parent, tag, cls, content) {
		return $("<" + tag + ">", {class: cls}).text(content).appendTo(parent);
	}

	function action(parent, text, click, cls) {
		return $("<button>", {type: "button", class: cls}).text(text).on("click", click).appendTo(parent);
	}

	function monthLabel(month) {
		const [year, number] = month.split("-");
		return year + "年" + Number(number) + "月";
	}

	function monthsBetween(start, end) {
		const months = [];
		const cursor = date(start.slice(0, 7) + "-01");
		while (iso(cursor).slice(0, 7) <= end.slice(0, 7)) {
			months.push(iso(cursor).slice(0, 7));
			cursor.setUTCMonth(cursor.getUTCMonth() + 1);
		}
		return months;
	}

	function phase(row, draft) {
		if (!draft && row.steps.length && row.steps.every(step => step.complete)) return "complete";
		return draft ? "unplanned" : row.phase || "unplanned";
	}

	function chooseWeek(rows, month, today, selected) {
		const visible = rows.filter(row => row.days.some(day => day.startsWith(month)));
		const currentMonday = iso(+date(today) - mondayOffset(today) * dayLength);
		return visible.find(row => row.monday === selected) || visible.find(row => row.monday === currentMonday) ||
			visible.find(row => row.monday > currentMonday) || visible.at(-1);
	}

	function layout(frm, panel) {
		$(panel).closest(".tab-pane").addClass("tjy-term-week-pane");
		frm.layout.tab_link_container.closest(".form-tabs-list").addClass("tjy-term-week-tabs");
	}

	function prepare(frm, container) {
		layout(frm, container);
		frm.layout.wrapper.find(".tjy-term-week-hero").remove();
	}

	function hero(frm, data, rows, today) {
		const tabs = frm.layout.tab_link_container.closest(".form-tabs-list");
		const panel = $('<header class="tjy-term-week-hero">').insertBefore(tabs);
		const title = $('<div class="tjy-term-week-identity">').appendTo(panel);
		$('<span class="tjy-term-art tjy-term-grains" aria-hidden="true">').appendTo(title);
		const copy = $("<div>").appendTo(title);
		const completed = rows.filter(row => row.phase === "complete").length;
		const active = rows.length && completed === rows.length;
		const doc = frm.doc;
		const status = doc.docstatus === 0 ? "草稿预览" : doc.docstatus === 2 ? "已取消" :
			active ? "已完成" : today < doc.from_date ? "待开始" : today > doc.to_date ? "待收尾" : "进行中";
		label(copy, "span", "tjy-term-week-badge", status).attr("data-phase", active ? "complete" :
			status === "进行中" ? "active" : "unplanned");
		label(copy, "h2", "", doc.project_title || "学期膳食项目");
		const info = $('<div class="tjy-term-week-meta">').appendTo(copy);
		for (const [symbol, value] of [["calendar-days", doc.from_date + " 至 " + doc.to_date],
			["map-pin", doc.company], ["utensils", data.canteen_title || doc.canteen]]) {
			if (value) $("<span>").append(icon(symbol), $("<span>").text(value)).appendTo(info);
		}

		const meter = $('<div class="tjy-term-week-meter">').appendTo(panel);
		const top = $('<div class="tjy-term-week-meter-top">').appendTo(meter);
		label(top, "strong", "", doc.docstatus === 0 ? "计划安排" : "项目进度");
		const count = label(top, "span", "", "");
		if (doc.docstatus !== 0 && rows.length) {
			$("<progress>", {max: rows.length, value: completed, "aria-label": "已完成供餐周"}).appendTo(meter);
			label(meter, "span", "tjy-term-week-meter-caption", "已完成 " + completed + " / " + rows.length +
				" 周（" + Math.round(completed * 100 / rows.length) + "%）");
		}

		return row => {
			count.text(row ? wkLabel(row) + " / 共 " + rows.length + " 周" : "共 " + rows.length + " 个供餐周");
		};
	}

	function renderCalendar(grid, month, rows, selected, today, select) {
		grid.empty();
		const start = month + "-01";
		const first = +date(start) - mondayOffset(start) * dayLength;
		const byMonday = new Map(rows.map(row => [row.monday, row]));
		const [year, number] = month.split("-").map(Number);
		const daysInMonth = new Date(Date.UTC(year, number, 0)).getUTCDate();
		const rowCount = Math.ceil((mondayOffset(start) + daysInMonth) / 7);
		const dayHead = $('<div class="tjy-term-week-grid tjy-term-week-day-head" aria-hidden="true">').appendTo(grid);
		weekdays.forEach(day => label(dayHead, "span", "", day));

		for (let index = 0; index < rowCount; index++) {
			const monday = first + index * 7 * dayLength;
			const row = byMonday.get(iso(monday));
			const dates = Array.from({length: 7}, (_, day) => iso(monday + day * dayLength));
			const planned = row?.days.filter(day => day.startsWith(month)) || [];
			const service = new Set((row?.active_days ?? row?.days ?? []).filter(day => day.startsWith(month)));
			const inactive = !service.size && planned.length > 0;
			if (inactive) service.add(planned[0]);
			const line = $('<div class="tjy-term-week-grid tjy-term-week-dates">').appendTo(grid);
			let showWeek = true;
			for (let col = 0; col < dates.length;) {
				const day = dates[col];
				if (!service.has(day)) {
					const cell = label(line, "span", "tjy-term-week-day", Number(day.slice(8)));
					cell.attr("aria-label", day).toggleClass("is-outside", !day.startsWith(month));
					cell.toggleClass("is-today", today === day);
					col++;
					continue;
				}
				let end = col + 1;
				while (end < dates.length && service.has(dates[end])) end++;
				const range = dates.slice(col, end);
				const pressed = selected?.monday === row.monday;
				const run = action(line, "", () => select(row), "tjy-term-week-run");
				run.attr({"aria-pressed": String(pressed), "data-monday": row.monday,
					"data-phase": inactive ? "unplanned" : row.phase,
					"aria-label": wkLabel(row) + "，" + range[0] + " 至 " + range.at(-1) + "，" +
						(inactive ? "无执行日" : phases[row.phase])});
				run.css("grid-column", "span " + range.length);
				const numbers = $('<span class="tjy-term-week-run-days" aria-hidden="true">').appendTo(run);
				numbers.css("grid-template-columns", "repeat(" + range.length + ", minmax(0, 1fr))");
				range.forEach(value => label(numbers, "span", today === value ? "is-today" : "", Number(value.slice(8))));
				if (showWeek) {
					const title = label(run, "span", "tjy-term-week-run-label", wkLabel(row));
					if (!inactive && row.phase === "complete") title.append(icon("check"));
					showWeek = false;
				}
				col = end;
			}
		}
	}

	function primaryTask(row) {
		return row.steps.find(step => {
			if (!step.task || step.complete || step.assigned_to !== frappe.session.user) return false;
			if (step.kind === "编排周食谱" || step.kind === "供餐方菜单公示") return true;
			if (step.kind === "食谱审核") return row.phase === "review";
			return row.phase === "active";
		});
	}

	function detailLinks(parent, row, step) {
		const type = "tjy-term-week-link";
		if (step.task) action(parent, "打开每周任务", open(weeklyTask, step.task), type);
		if (row.week) action(parent, "打开周食谱", open(weekType, row.week), type);
		if (step.kind === "准备采购" && row.request) {
			action(parent, "打开采购申请", open("Material Request", row.request), type);
		}
		if (step.kind === "逐餐供餐与日结" && row.kitchen_days?.length) {
			const days = row.kitchen_days;
			action(parent, "查看日结", days.length === 1 ? open(dayType, days[0]) : () => {
				frappe.route_options = {name: ["in", days]};
				return frappe.set_route("List", dayType);
			}, type);
		}
	}

	function renderDetail(panel, row, draft, frm, assignedUser) {
		panel.empty();
		const header = $('<header class="tjy-term-week-card-head">').appendTo(panel);
		const title = $('<div class="tjy-term-week-card-title" aria-live="polite">').appendTo(header);
		title.append(icon("calendar-check"));
		label(title, "h3", "", row ? wkLabel(row) : "本月无供餐周");
		if (!row) {
			label(header, "p", "", "可切换月份查看学期内的供餐安排。");
			return;
		}
		label(title, "span", "tjy-term-week-badge", draft ? "计划预览" : phases[row.phase]).attr("data-phase", row.phase);
		const days = row.active_days ?? row.days;
		const span = days.length ? (days.length === 1 ? days[0] : days[0] + " 至 " + days.at(-1)) : "本周无执行日";
		label(header, "p", "", span).prepend(icon("calendar-days"));
		const list = $('<ul class="tjy-term-week-task-list">').appendTo(panel);
		const next = !draft && frm.doc.docstatus === 1 ? primaryTask(row) : null;
		for (const step of row.steps) {
			const name = step.kind === "编排周食谱" ? "供餐周食谱" : step.kind;
			const line = $("<li>").appendTo(list);
			const detail = $("<details>").appendTo(line);
			const summary = $("<summary>").appendTo(detail);
			summary.append(icon(taskIcons[step.kind] || "list-checks").addClass("tjy-term-week-task-mark"));
			label(summary, "strong", "tjy-term-week-task-name", name);
			const status = draft ? "截止 " + step.due : step.status || phases[row.phase];
			label(summary, "span", "tjy-term-week-task-status", status)
				.attr("data-tone", step.complete ? "done" : /审核|送审|退回/.test(status) ? "review" : "pending");
			summary.append(icon("chevron-right").addClass("tjy-term-week-disclosure"));
			const body = $('<div class="tjy-term-week-task-body">').appendTo(detail);
			const assignee = label(body, "span", "", step.assigned_to || assignedUser(frm.doc, step.kind) || "待选择");
			if (draft) assignee.attr("data-tjy-assignee", step.kind);
			assignee.before(document.createTextNode("责任人 "));
			if (!draft) label(body, "span", "", " · 截止 " + step.due);
			if (proofs[step.kind]) label(body, "p", "", proofs[step.kind]);
			detailLinks($('<div class="tjy-term-week-task-links">').appendTo(body), row, step);

			if (step === next) {
				const text = step.kind === "编排周食谱" ? "去编排" : step.kind === "食谱审核" ? "去审核" : "去办理";
				action(line, text, open(weeklyTask, step.task), "tjy-term-week-start").append(icon("arrow-right"));
				line.addClass("has-action");
			}
		}
	}

	function render(frm, panel, data, draft, assignedUser) {
		const doc = frm.doc;
		const rows = data.weeks.map((row, index) => ({...row, number: index + 1, phase: phase(row, draft),
			days: row.days || [row.first, row.last]}));
		const today = frappe.datetime.get_today();
		const months = monthsBetween(doc.from_date, doc.to_date);
		const saved = frm.__tjy_term_calendar;
		const previous = saved?.name === doc.name ? saved : null;
		const todayMonth = today.slice(0, 7);
		const month = previous && months.includes(previous.month) ? previous.month :
			todayMonth < months[0] ? months[0] : todayMonth > months.at(-1) ? months.at(-1) : todayMonth;
		const state = {name: doc.name, month, selected: previous?.selected};
		frm.__tjy_term_calendar = state;
		const updateMeter = hero(frm, data, rows, today);
		panel.empty().addClass("tjy-term-week-layout");
		const card = $('<section class="tjy-term-week-calendar" aria-label="供餐月历">').appendTo(panel);
		const heading = $('<div class="tjy-term-week-calendar-head">').appendTo(card);
		const control = $('<div class="tjy-term-week-month-control">').appendTo(heading);
		const prev = action(control, "", () => changeMonth(-1), "tjy-term-week-nav").attr("aria-label", "上个月")
			.append(icon("chevron-left"));
		const next = action(control, "", () => changeMonth(1), "tjy-term-week-nav").attr("aria-label", "下个月")
			.append(icon("chevron-right"));
		const picker = $('<select class="tjy-term-week-picker" aria-label="选择月份">').appendTo(control);
		months.forEach(key => $("<option>", {value: key}).text(monthLabel(key)).appendTo(picker));
		picker.on("change", () => { state.month = picker.val(); draw(); });
		const legend = $('<ul class="tjy-term-week-legend" aria-label="供餐周状态">').appendTo(heading);
		for (const [key, text] of Object.entries(phases)) {
			label(legend, "li", "", text).attr("data-phase", key);
		}
		const grid = $('<div class="tjy-term-week-calendar-grid">').appendTo(card);
		const detail = $('<section class="tjy-term-week-card" aria-label="所选供餐周任务">').appendTo(panel);

		function changeMonth(offset) {
			const key = months[months.indexOf(state.month) + offset];
			if (!key) return;
			state.month = key;
			draw();
		}

		function draw(focus) {
			const selected = chooseWeek(rows, state.month, today, state.selected);
			state.selected = selected?.monday;
			const index = months.indexOf(state.month);
			prev.prop("disabled", index === 0);
			next.prop("disabled", index === months.length - 1);
			picker.val(state.month);
			renderCalendar(grid, state.month, rows, selected, today, row => {
				state.selected = row.monday;
				draw(true);
			});
			renderDetail(detail, selected, draft, frm, assignedUser);
			updateMeter(selected);
			if (focus) grid.find(".tjy-term-week-run[aria-pressed=true]").first()[0]?.focus({preventScroll: true});
		}

		draw();
	}

	frappe.tjyMealTermCalendar = {prepare, render};
})();
