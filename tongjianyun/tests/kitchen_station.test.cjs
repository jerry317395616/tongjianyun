const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const script = fs.readFileSync(path.join(__dirname, "../public/js/kitchen_station.js"), "utf8");

async function open(change = () => {}) {
	const calls = [], actions = [], messages = [], labels = [], dialogs = [];
	const day = "2026-12-10";
	const data = {canteen: "site", company: "school", site: "厨房", today: day, date: day, day: "day", week: "week",
		writable: true, modified: "revision", samples: {required: true, create: true}, diet: {create: true},
		meals: ["早餐", "早点", "午餐", "午点", "晚餐"].map(slot => ({slot, actual: null, planned: 10,
			menu: "粥<script>", samples: [], specials: []})),
		ledger: {entries: [], can_draft: true, blockers: ["尚未实盘"], carry: true,
			rows: [{item_name: "米", item_code: "rice", issued_qty: 1, planned_qty: 2, suggested_issue_qty: 1,
				stock_uom: "kg", balance_qty: "0.5", allowed_actions: ["领用", "耗用", "退料", "损耗"]}]}};
	change(data);
	const events = {}, values = {"[data-count]": {value: ""}, "[data-reason]": {value: ""}};
	const quantities = [{dataset: {index: "0"}, value: ""}];
	const root = {classList: {add() {}}, addEventListener(key, cb) {events[key] = cb;}, setAttribute() {},
		removeAttribute() {}, querySelector: key => values[key], querySelectorAll: () => quantities};
	class Dialog {
		constructor(args) {
			this.args = args;
			this.fields_dict = {station: {$wrapper: [root]}};
			this.$wrapper = {on() {return this;}, addClass() {return this;}};
			dialogs.push(this);
		}
		hide() {}
		show() {}
	}
	const frappe = {ui: {Dialog}, boot: {}, utils: {escape_html: s => s.replaceAll("<", "&lt;")},
		datetime: {get_today: () => day, now_datetime: () => "2026-12-10 08:00:00"},
		confirm: (msg, yes) => yes(), msgprint: msg => messages.push(msg), show_alert: msg => messages.push(msg.message),
		tgyCanteenPrintLabels: (dt, names) => labels.push(names[0]),
		call: async ({method, args}) => {
			const name = method.split(".").pop();
			calls.push({name, args});
			if (name === "board") return {message: data};
			if (name === "update_days") return {message: 1};
			if (name === "create_kitchen_stock_entry") return {message: {stock_entry: "SE-1"}};
			if (name === "confirm_kitchen_carry") return {message: {carry_confirmed: true}};
			assert.fail("unexpected write " + name);
		}};
	vm.runInNewContext(script, {frappe, __: String, navigator: {}, URL, location: {origin: "https://example.invalid"}});
	await frappe.tjyKitchenStation.open({canteen: "site", act: a => actions.push(a)});
	const click = async ks => {
		events.click({target: {closest: () => ({dataset: {ks}})}});
		await new Promise(resolve => setImmediate(resolve));
	};
	return {root, click, values, quantities, calls, actions, dialogs, labels, frappe, messages};
}

test("前日未结时只核对原单，禁止再建领用或实盘", async () => {
	const s = await open(b => {
		b.ledger.stock_hold = {previous: true, day_name: "previous", message: "12月9日未结"};
		b.ledger.entries = [{name: "draft", action: "领用", docstatus: 0, review_blocker: "未结"}];
	});
	assert.match(s.root.innerHTML, /12月9日未结/);
	await s.click("step:0");
	assert.match(s.root.innerHTML, /领用草稿暂缓复核/);
	await s.click("stock");
	await s.click("order-day");
	assert.equal(s.actions[0].name, "previous");
	assert.equal(s.actions[0].view, "close");
	assert.equal(s.actions[0].returnTo.name, "day");
	assert.equal(s.actions[0].returnTo.date, "2026-12-10");
	assert.equal(s.actions[0].returnTo.view, "prep");
	assert.ok(s.calls.every(c => c.name === "board"));
});

test("打开、切换餐次与刷新不写单，菜名按文本展示", async () => {
	const s = await open(b => {b.day = null; b.can_start = true;});
	assert.match(s.root.innerHTML, /建立当日执行单/);
	assert.match(s.root.innerHTML, /粥&lt;script>/);
	await s.click("meal:2");
	await s.click("refresh");
	assert.deepEqual(s.calls.map(x => x.name), ["board", "board"]);
});

test("只保存当前餐次，零人数要求说明，重复点击不重复写入", async () => {
	const s = await open();
	await s.click("meal:2");
	s.values["[data-count]"].value = "0";
	await s.click("counts");
	assert.equal(s.calls.length, 1);
	s.values["[data-reason]"].value = "停供";
	await Promise.all([s.click("counts"), s.click("counts")]);
	assert.deepEqual(s.calls.map(x => x.name), ["board", "update_days", "board"]);
	assert.equal(s.calls[1].args.action, "counts");
	assert.deepEqual(JSON.parse(s.calls[1].args.changes), [{name: "day", modified: "revision",
		meals: [{slot: "午餐", actual: 0, reason: "停供"}]}]);
});

test("领料须手填并确认，余料不以账面代替实盘，日结回到原单", async () => {
	const s = await open();
	await s.click("stock");
	assert.equal(s.calls.length, 1);
	s.quantities[0].value = "0.75";
	s.frappe.confirm = (msg, yes, no) => no();
	await s.click("stock");
	assert.equal(s.calls.length, 1);
	s.frappe.confirm = (msg, yes) => yes();
	await s.click("stock");
	assert.equal(s.calls[1].args.action, "领用");
	assert.deepEqual(JSON.parse(s.calls[1].args.items), [{item_code: "rice", qty: "0.75"}]);
	await s.click("step:4");
	await s.click("op:3");
	s.quantities[0].value = "";
	await s.click("stock");
	assert.equal(s.calls.length, 3);
	s.quantities[0].value = "0.5";
	s.values["[data-reason]"].value = "密封冷藏";
	await s.click("stock");
	await s.click("step:5");
	await s.click("review");
	assert.equal(s.actions[0].view, "close");
	assert.deepEqual(s.calls.map(x => x.name), ["board", "create_kitchen_stock_entry", "board", "confirm_kitchen_carry", "board"]);
});

test("扫码仅接受本餐有打印权限的留样单号，特殊餐交接交由原表单", async () => {
	const s = await open(b => {
		b.meals[0].actual = 5;
		b.meals[0].samples = [{name: "MEAL-SAMPLE-1", title: "粥", printable: true, submitted: true}];
		b.meals[0].specials = [{group: "一班", alternative: "馒头"}];
	});
	await s.click("meal:0");
	await s.click("step:3");
	await s.click("scan");
	const print = s.dialogs[1].args.primary_action;
	print({code: "MEAL-SAMPLE-2"});
	assert.equal(s.labels.length, 0);
	print({code: "/desk/tongjianyun-food-sample/MEAL-SAMPLE-1"});
	assert.deepEqual(s.labels, ["MEAL-SAMPLE-1"]);
	await s.click("step:1");
	await s.click("diet:0");
	assert.equal(s.actions[0].defaults.student_group, "一班");
	assert.equal(s.actions[0].defaults.meal_type, "早餐");
	assert.equal(s.actions[0].defaults.received_by, undefined);
	assert.deepEqual(s.calls.map(x => x.name), ["board"]);
});

test("唯读或已日结时无库存、人数保存入口", async () => {
	const s = await open(b => {b.writable = false; b.closed = true;});
	for (const step of [0, 2, 4]) {
		await s.click("step:" + step);
		assert.doesNotMatch(s.root.innerHTML, /data-edit|data-ks="counts"|data-ks="stock"/);
	}
});
