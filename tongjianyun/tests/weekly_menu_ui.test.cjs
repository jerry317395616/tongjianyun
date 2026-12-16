const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const test = require("node:test");
const { runInNewContext } = require("node:vm");

function element(tag, attrs = {}) {
	return {
		tag, attrs, length: 1, children: [], events: {}, content: "",
		text(text) { this.content = text; return this; },
		html(markup) { this.content = markup; return this; },
		empty() { for (const child of this.children) child.host = null; this.children = []; this.content = ""; return this; },
		css() { return this; }, hide() { this.hidden = true; return this; }, show() { this.hidden = false; return this; },
		addClass(name) { this.attrs.class = `${this.attrs.class || ""} ${name}`.trim(); return this; },
		toggleClass(name, enabled) {
			const classes = new Set((this.attrs.class || "").split(/\s+/).filter(Boolean));
			if (typeof enabled !== "boolean") enabled = !classes.has(name);
			if (enabled) classes.add(name);
			else classes.delete(name);
			this.attrs.class = [...classes].join(" ");
			return this;
		},
		prop(key, value) { this.attrs[key] = value; return this; },
		attr(key, value) {
			Object.assign(this.attrs, typeof key === "string" ? { [key]: value } : key);
			return this;
		},
		find() { return this; }, on(type, action) { this.events[type] = action; return this; },
		first() { return this; },
		val(value) { if (value === undefined) return this.inputValue; this.inputValue = value; return this; },
		one(type, action) { return this.on(type, action); },
		trigger(type) { this.events[type]?.(); return this; },
		scrollTop(value) { if (value === undefined) return this.scroll || 0; this.scroll = value; return this; },
		scrollLeft(value) { return this.scrollTop(value); },
		closest() { return this.host; },
		appendTo(host) { this.host = host; host.children.push(this); return this; },
		remove() {
			if (this.host) this.host.children.splice(this.host.children.indexOf(this), 1);
			this.host = null;
		},
		insertBefore(anchor) { this.host = anchor.host; this.host.children.splice(this.host.children.indexOf(anchor), 0, this); return this; },
		parent() { return this.host || { length: 0 }; },
		prev() { return this.host.children[this.host.children.indexOf(this) - 1] || { length: 0, remove() {} }; },
		all(type) { return this.children.flatMap((child) => [...(child.tag === type ? [child] : []), ...child.all(type)]); },
	};
}

test("week handoff checks before sending and separates review from final submission", async () => {
	let dialog, hooks, primary, state, checks;
	const actions = [];
	class Dialog {
		constructor(options) {
			this.options = options;
			this.$wrapper = element("<div>");
			this.fields_dict = {checks: {$wrapper: element("<div>")}};
			this.primary = element("<button>");
			this.primary.toggle = (visible) => visible ? this.primary.show() : this.primary.hide();
		}
		get_primary_btn() { return this.primary; }
		show() { dialog = this; }
		hide() { this.$wrapper.trigger("hidden.bs.modal"); }
	}
	const frappe = {
		utils: {escape_html: String}, user: {has_role: () => false},
		ui: {Dialog, form: {on: (name, events) => { if (name === "Meal Planning Week") hooks = events; }}},
		show_alert() {},
		async call({method, args}) {
			if (method.endsWith(".get_handoff")) return {message: state};
			if (method.endsWith(".review_checks")) return {message: checks};
			assert.ok(method.endsWith(".handoff"));
			actions.push(args.action);
			return {message: args.name};
		},
	};
	const frm = {
		doc: {name: "WEEK", modified: "v1", docstatus: 0, meals: [], company: "园所"},
		fields_dict: {}, layout: {wrapper: element("<div>")}, perm: [{}],
		is_dirty: () => false, is_new: () => false, set_intro() {}, add_custom_button: () => element("<button>"),
		page: {set_primary_action: (label, callback) => { primary = {label, callback}; }},
		reload_doc() {}, savesubmit: () => actions.push("publish"),
	};
	runInNewContext(readFileSync(resolve(__dirname, "../tongjianyun/doctype/meal_planning_week/meal_planning_week.js"), "utf8"),
		{frappe, window: {cur_frm: frm}, $: element, __: String});
	async function open(next, label) {
		state = next;
		hooks.refresh(frm);
		await frm.__tjy_handoff_loading;
		assert.equal(primary.label, label);
		primary.callback();
		await new Promise(resolve => setImmediate(resolve));
	}
	const planner = {can_send: true};
	const reviewer = {can_review: true, pending: true, weight: true};
	checks = {blocker: "2026-12-14 早餐尚未编排"};
	await open(planner, "提交审核");
	assert.equal(dialog.primary.attrs.disabled, true);
	await dialog.options.primary_action();
	dialog.hide();
	checks = {meals: 25, foods: 45, automatic: true, rate: 89, estimated: true,
		deviations: [{status: "低于下限"}], purchase: {demand: 45, issues: 0}};
	await open(planner, "提交审核");
	assert.equal(dialog.primary.attrs.disabled, false);
	await dialog.options.primary_action();
	await open(reviewer, "审核食谱");
	await dialog.options.primary_action();
	await open({...reviewer, reviewed: true}, "查看审核进度");
	assert.equal(dialog.primary.attrs.disabled, true);
	dialog.hide();
	const ready = {...reviewer, reviewed: true, stock: true};
	checks.purchase.stale = true;
	await open(ready, "确认发布");
	assert.equal(dialog.primary.attrs.disabled, true);
	dialog.hide();
	checks.purchase.stale = false;
	await open(ready, "确认发布");
	await dialog.options.primary_action();
	assert.deepEqual(actions, ["send", "review", "publish"]);
});

test("native week shows the calendar and supports editing meals in order", async () => {
	let hooks, dialog, initialized = false, saved, creating = true, intro, rejectSave = false, revision = 0;
	const page = element("<div>");
	const section = element("<div>").appendTo(page);
	const grid = element("<div>").appendTo(section);
	const calendar = element("<div>").appendTo(element("<section>").appendTo(page));
	const days = ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27"];
	const slots = ["早餐", "早点", "午餐", "午点", "晚餐"];
	const dishes = [
		{ item: "A", bom: "BOM-A-2", name: "原菜", category: "素菜", meal_slots: ["早餐", "午餐"] },
		{ item: "D", bom: "BOM-D", name: "原菜", category: "主食", meal_slots: ["午餐"] },
		{ item: "B", bom: "BOM-B", name: "新菜", category: "素菜", meal_slots: [] },
		{ item: "C", name: "待审菜", status: "配方待审核", meal_slots: [] },
		{ item: "E", bom: "BOM-E", name: "晚餐菜", category: "荤菜", meal_slots: ["晚餐"] },
	];
	const calls = [];
	const assets = [];
	const tabsOpened = [];
	const alerts = [];
	let confirmLeave;
	let primaryFormAction, submitted = 0, ready = false;
	class Dialog {
		constructor(options) {
			this.options = options;
			this.$wrapper = element("<div>");
			this.header = element("<header>");
			this.custom_actions = element("<footer>");
			this.primary = element("<button>");
			this.secondary = element("<button>");
			this.values = Object.fromEntries(options.fields.map((field) => [field.fieldname, field.default]));
			this.fields_dict = Object.fromEntries(options.fields.map((field) => [field.fieldname,
				{ $wrapper: element("<div>"), $input: element("<input>") }]));
			options.fields.find((field) => field.fieldname === "category")?.onchange();
			dialog = this;
		}
		show() {}
		hide() {
			this.hidden = true;
			this.options.onhide?.();
			return this.$wrapper.events["hidden.bs.modal"]();
		}
		get_value(name) { return this.values[name]; }
		get_values() { return this.values; }
		get_primary_btn() { return this.primary; }
		get_secondary_btn() { return this.secondary; }
	}
	const frappe = {
		ui: { Dialog, form: { on(doctype, events) { assert.equal(doctype, "Meal Planning Week"); hooks = events; } } },
		utils: { debounce: (fn) => fn },
		datetime: { get_today: () => days[1] },
		require: async (path) => assets.push(path),
		show_alert: (alert) => alerts.push(alert),
		confirm: (message, yes) => { assert.match(message, /未保存/); confirmLeave = yes; },
		msgprint(message) { assert.fail(message); },
		async call({ method, type, args }) {
			const operation = method.split(".").at(-1);
			calls.push([operation, type, args]);
			if (operation === "calendar") return { message: { days, slots, categories: ["素菜"], initialized, meals: initialized ?
					days.flatMap((date) => slots.flatMap((slot) => {
						if (date === days[1] && slot === "早餐") return [{ date, slot, stopped: true, reason: "园所活动" }];
						return ready ? [{ date, slot, menu: "米饭、青菜", headcount: 40 }] : [];
					})) : [] } };
			if (operation === "initialize") { initialized = true; return { message: { skipped_recipes: 0 } }; }
			if (operation === "get_meal") return { message: { modified: `revision-${revision}`, base_headcount: initialized ? 40 : null, on_leave: initialized ? 2 : 0, dishes: initialized ? [
				{ item: "A", bom: "BOM-A-1", name: "原菜", category: "素菜" },
			] : [] } };
			if (operation === "dishes") return { message: { page_size: 15, has_more: false, rows: dishes.filter((dish) =>
				(args.all_slots || !dish.meal_slots.length || dish.meal_slots.includes(args.meal_type))
				&& (!args.category || args.category === (dish.category || "未分类"))
				&& (!args.search || dish.name.includes(args.search) || dish.item.includes(args.search)),
			) } };
			if (method === "tongjianyun.meal_portions.details") return { message: { adjustable: true, rows: [
				{ row: "ING-1", name: "小白菜", standard_gross: 60, standard_net: null, gross: 60, net: null, uom: "克" },
				{ row: "ING-2", name: "胡萝卜", standard_gross: 10, standard_net: 8, gross: 10, net: 8, uom: "克" },
			] } };
			if (operation === "save_meal") {
				if (rejectSave) return { exc: true };
				saved = args;
				revision += 1;
				return { message: {} };
			}
			throw new Error(operation);
		},
	};
	const form = {
		doc: { name: "MEAL-WEEK-QA", docstatus: 0 }, perm: [{ write: 1, submit: 1 }],
		toolbar: { get_action_status: () => "Submit" },
		page: { set_primary_action(label, action) { assert.equal(label, "Submit"); primaryFormAction = action; } },
		savesubmit() { submitted += 1; },
		layout: { wrapper: page, tabs: [{ df: { fieldname: "custom_tjy_week_calendar_tab" }, is_hidden: () => creating }],
			select_tab(name) { tabsOpened.push(name); } },
		fields_dict: { meals: { $wrapper: grid }, custom_tjy_week_calendar: { $wrapper: calendar } },
		is_new: () => creating ? 1 : undefined, is_dirty: () => false,
		set_intro(text) { intro = text; },
		remove_custom_button() {}, reload_doc: async () => hooks.refresh(form),
	};
	const context = { frappe, $: element, __: (label) => label, window: { location: { hash: "" } } };
	for (const file of ["meal_portions.js", "weekly_menu_editor.js"]) {
		runInNewContext(readFileSync(resolve(__dirname, "../public/js", file), "utf8"), context);
	}
	await hooks.refresh(form);
	assert.equal(page.attrs.class, "tgy-week-create");
	assert.equal(intro, "");
	assert.equal(calls.length, 0);
	hooks.before_save(form);
	creating = false;
	page.attrs.class = "";
	hooks.after_save(form);
	await hooks.refresh(form);
	assert.equal(page.attrs.class, "");
	assert.deepEqual(tabsOpened, ["custom_tjy_week_calendar_tab"]);
	assert.equal(calendar.all("<td>").length, 25);
	assert.equal(section.hidden, true);
	assert.equal(page.all("<button>").filter((node) => node.attrs["aria-haspopup"] === "dialog").length, 25);
	assert.ok(!page.all("<button>").some((node) => node.content === "空白编排"));
	const icons = (wrapper) => wrapper.all("<span>").filter((node) => node.attrs["aria-hidden"] === "true");
	assert.deepEqual(icons(calendar).map((node) => node.attrs.class.split(" ").at(-1)),
		["tgy-slot-sunrise", "tgy-slot-apple", "tgy-slot-sun", "tgy-slot-cup", "tgy-slot-moon"]);
	await calendar.all("<button>").find((node) => node.attrs["aria-label"] === `${days[0]} 早餐 未编排`).events.click();
	assert.equal(dialog.options.title, "编排早餐");
	assert.ok(dialog.header.all("<span>").some((node) => node.content === "2026年11月23日 · 周一"));
	assert.equal(icons(dialog.fields_dict.day_meals.$wrapper).length, 5);
	const planned = () => dialog.header.all("<span>").find((node) => node.attrs.role === "status").content;
	assert.equal(planned(), "首次保存时按在册人数扣除整日请假");
	assert.equal(calls.filter(([, type]) => type === "POST").length, 0);
	await dialog.hide();
	await page.all("<button>").find((node) => node.content === "复制上周").events.click();
	assert.equal(calls.find(([operation]) => operation === "initialize")[2].copy_previous, 1);
	assert.equal(page.all("<button>").filter((node) => node.attrs["aria-label"]).length, 25);
	assert.ok(page.all("<span>").some((node) => node.content === "园所活动"));
	assert.ok(page.all("<th>").some((node) => node.attrs["aria-current"] === "date"));
	assert.deepEqual(assets, ["/assets/tongjianyun/css/weekly_menu_editor.css?v=meal-week-prep-20261212.2.css"]);
	assert.equal(page.all("<progress>")[0].attrs.value, 1);
	assert.equal(page.all("<progress>")[0].attrs.max, 25);
	await page.all("<button>").find((node) => node.attrs["aria-label"] === `${days[1]} 午餐 未编排`).events.click();
	await new Promise(setImmediate);
	assert.equal(dialog.$wrapper.attrs.class, "tgy-week-drawer tgy-week-picker");
	assert.equal(dialog.options.no_submit_on_enter, true);
	assert.equal(dialog.options.primary_action_label, "保存本餐");
	assert.equal(dialog.options.secondary_action_label, "保存并编排下一餐");
	const field = (name) => dialog.options.fields.find((item) => item.fieldname === name);
	assert.equal(field("catalog_slot").default, "午餐");
	assert.equal(field("catalog_slot").options.at(-1).label, "全部餐次");
	const adjustments = dialog.fields_dict.adjustments.$wrapper.all("<details>")[0];
	assert.equal(adjustments.attrs.open, undefined);
	dialog.values.excluded_count = 3;
	dialog.options.fields.find((field) => field.fieldname === "excluded_count").onchange();
	assert.equal(planned(), "计划供餐 37 人 · 已扣整日请假 2 人，请勿重复停餐");
	dialog.values.stopped = 1;
	dialog.options.fields.find((field) => field.fieldname === "stopped").onchange();
	assert.equal(planned(), "整餐停供");
	dialog.values.stopped = 0;
	const options = dialog.fields_dict.options.$wrapper;
	assert.equal(options.all("<li>").length, 3);
	assert.deepEqual(options.all("<strong>").map((node) => node.attrs.title), ["D", "B", "C"]);
	assert.deepEqual(options.all("<small>").map((node) => node.content),
		["主食 · 午餐", "素菜 · 不限餐次", "未分类 · 不限餐次"]);
	assert.ok(options.all("<span>").some((node) => node.content === "配方待审核"));
	assert.ok(!options.all("<button>").some((node) => node.attrs["aria-label"] === "添加原菜（A）"));

	async function setFilter(name, value) {
		dialog.values[name] = value;
		await field(name).onchange();
		return calls.at(-1)[2];
	}
	const all = await setFilter("catalog_slot", "all");
	assert.equal(all.all_slots, 1);
	assert.ok(options.all("<strong>").some((node) => node.content === "晚餐菜"));
	assert.equal((await setFilter("catalog_slot", "晚餐")).meal_type, "晚餐");
	assert.equal(calls.at(-1)[2].all_slots, 0);
	await setFilter("category", "未分类");
	assert.deepEqual(options.all("<strong>").map((node) => node.attrs.title), ["C"]);
	await setFilter("category", "");
	await setFilter("catalog_slot", "午餐");
	dialog.values.search = "D";
	dialog.fields_dict.search.$input.events.input();
	await new Promise(setImmediate);
	assert.equal(calls.at(-1)[2].search, "D");
	assert.equal(options.all("<button>")[0].attrs["aria-label"], "添加原菜（D）");
	options.all("<button>")[0].events.click();
	const chosen = dialog.fields_dict.chosen.$wrapper;
	assert.ok(chosen.all("<strong>").some((node) => node.content === "原菜（D）"));
	chosen.all("<button>").find((node) => node.attrs["aria-label"] === "移除原菜（D）").events.click();
	dialog.values.search = "";
	dialog.fields_dict.search.$input.events.input();
	await new Promise(setImmediate);
	options.all("<button>").find((node) => node.attrs["aria-label"] === "添加新菜（B）").events.click();
	assert.ok(chosen.all("<strong>").some((node) => node.content === "新菜"));
	const quantity = chosen.all("<button>").find((node) => node.attrs["aria-label"] === "查看新菜的食材用量");
	quantity.events.click();
	await new Promise(setImmediate);
	const portionTable = chosen.all("<table>").find((node) => node.attrs["aria-label"] === "本餐食材用量");
	assert.deepEqual(portionTable.all("<thead>")[0].all("<th>").map((node) => node.content),
		["食材", "每人毛重（克）", "37 人合计"]);
	assert.deepEqual(portionTable.all("<tbody>")[0].all("<th>").map((node) => node.content), ["小白菜", "胡萝卜"]);
	const input = (name) => chosen.all("<input>").find((node) => node.attrs["aria-label"] === name);
	input("小白菜 本餐每人毛重（克）").events.input.call({value: "35", validity: {badInput: false}});
	assert.ok(!input("小白菜 每人可食净量（克）"));
	chosen.all("<button>").find((node) => node.content === "标准用量与净量").events.click();
	input("小白菜 每人可食净量（克）").events.input.call({value: "30", validity: {badInput: false}});
	assert.ok(chosen.all("<td>").some((node) => node.content === "1.295 kg"));
	assert.ok(chosen.all("<td>").some((node) => node.content === "370 克"));
	dialog.fields_dict.counts_summary.$wrapper.all("<button>").find((node) => node.attrs["aria-label"] === "调整顺序").events.click();
	chosen.all("<button>").find((node) => node.attrs["aria-label"] === "上移新菜").events.click();
	chosen.all("<button>").find((node) => node.attrs["aria-label"] === "下移新菜").events.click();
	chosen.all("<button>").find((node) => node.attrs["aria-label"] === "上移新菜").events.click();

	const lunch = dialog;
	await lunch.options.primary_action({ excluded_count: 3 });
	assert.equal(adjustments.attrs.open, true);
	assert.equal(adjustments.all("<p>")[0].content, "请填写停餐调整原因。");
	assert.equal(saved, undefined);
	rejectSave = true;
	await lunch.options.primary_action({ excluded_count: 3, adjustment_reason: "请假" });
	assert.equal(dialog, lunch);
	assert.equal(lunch.hidden, undefined);
	assert.equal(lunch.primary.attrs.disabled, false);
	rejectSave = false;
	lunch.values.adjustment_reason = "请假";
	await lunch.options.secondary_action();
	await new Promise(setImmediate);
	assert.equal(saved.meal_date, days[1]);
	assert.equal(saved.meal_type, "午餐");
	assert.equal(saved.excluded_count, 3);
	assert.equal(saved.modified, "revision-0");
	assert.deepEqual(JSON.parse(saved.boms), ["BOM-B", "BOM-A-1"]);
	assert.deepEqual(JSON.parse(saved.portions), {"BOM-B": [{ row: "ING-1", gross: "35", net: "30" }]});
	assert.equal(lunch.hidden, true);
	assert.equal(dialog.options.title, "编排午点");
	const snack = dialog;
	snack.values.excluded_count = 1;
	snack.values.adjustment_reason = "请假";
	snack.custom_actions.all("<button>")[0].events.click();
	assert.equal(snack.hidden, undefined);
	assert.equal(typeof confirmLeave, "function");
	await snack.options.primary_action(snack.values);
	assert.equal(saved.meal_type, "午点");
	assert.equal(saved.modified, "revision-1");
	assert.equal(snack.hidden, true);
	assert.equal(dialog, snack);

	const cell = (date, meal) => page.all("<button>")
		.find((node) => node.attrs["aria-label"]?.startsWith(`${date} ${meal} `));
	await cell(days[1], "晚餐").events.click();
	await dialog.options.secondary_action();
	await new Promise(setImmediate);
	assert.equal(dialog.options.title, "编排早餐");
	assert.ok(dialog.header.all("<span>").some((node) => node.content === "2026年11月25日 · 周三"));
	assert.equal(saved.meal_type, "晚餐");
	await dialog.hide();
	await cell(days[4], "晚餐").events.click();
	assert.equal(dialog.options.primary_action_label, "保存本餐");
	assert.equal(dialog.options.secondary_action, undefined);
	await dialog.options.primary_action({});
	assert.equal(dialog.hidden, true);
	assert.equal(saved.meal_date, days[4]);
	assert.equal(alerts.length, 4);

	primaryFormAction();
	await new Promise(setImmediate);
	assert.equal(dialog.options.title, "提交前核对");
	assert.equal(dialog.primary.attrs.disabled, true);
	const review = dialog.fields_dict.review.$wrapper;
	assert.deepEqual(review.all("<h4>").map((node) => node.content), ["待编排 · 24 餐", "已停餐 · 1 餐", "采购与审核"]);
	assert.ok(review.all("<small>").some((node) => node.content === "园所活动"));
	assert.equal(review.all("<progress>")[0].attrs.value, 1);
	await review.all("<button>").find((node) => node.attrs["aria-label"] === "周三 · 午餐 去编排").events.click();
	assert.equal(dialog.options.title, "编排午餐");
	await dialog.hide();
	ready = true;
	form.doc.stock_reviewed = 1;
	form.doc.requirement_weight_basis = "采购毛重";
	primaryFormAction();
	await new Promise(setImmediate);
	assert.equal(dialog.primary.attrs.disabled, false);
	await dialog.options.primary_action();
	assert.equal(submitted, 1);
});
