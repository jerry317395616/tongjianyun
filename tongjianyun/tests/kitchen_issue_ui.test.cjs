const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const script = fs.readFileSync(path.join(__dirname, "../tongjianyun/doctype/meal_kitchen_day/meal_kitchen_day.js"), "utf8");

function screen(roles = ["Stock Manager"]) {
	const fields = {}, calls = [], dialogs = [];
	const ingredient = { item_code: "RICE", item_name: "小米", stock_uom: "克", can_issue: true,
		allowed_actions: ["领用"], planned_qty: "240", suggested_issue_qty: "240" };
	const ledger = { day_name: "DAY", rows: [ingredient], stock_entries: [] };
	const entry = { name: "TRANSFER", action: "领用", docstatus: 0, posting_date: "2026-11-30", latest_issue_date: "2026-11-28",
		consumption_date: "2026-11-28", earliest_consumption_date: "2026-11-27", latest_consumption_date: "2026-11-28",
		issue_quantities: { RICE: "200" }, review_token: "revision", source_warehouse: "原料仓", kitchen_warehouse: "厨房仓" };
	const dateField = {value: "2026-11-28", reportValidity: () => true};
	const widget = () => ({ off() {return this;}, on(e, selector, fn) {if (selector === "[data-consumption-date]") this.recheck = fn; return this;}, find(s) {return ["[data-issue-date]", "[data-consumption-date]"].includes(s) ? [dateField] : this;}, each() {return this;},
		one() {return this;}, text() {return this;}, addClass() {return this;}, html(v) {this.content = v; return this;} });
	const root = widget();
	class Dialog {
		constructor() {this.$wrapper = widget(); this.fields_dict = { details: { $wrapper: widget() } }; dialogs.push(this);}
		set_primary_action(label, action) {this.label = label; this.confirm = action;}
		get_primary_btn() {return { prop: (_, value) => {this.disabled = value;} };}
		show() {this.visible = true;}
		hide() {this.visible = false;}
	}
	const frm = {doc: {name: "DAY", meal_date: "2026-11-30", docstatus: 0, meals: []}, fields_dict: {ledger_html: {$wrapper: root}},
		is_new: () => false, is_dirty: () => false, layout: {}, toolbar: {get_action_status: () => ""}, add_custom_button() {}, perm: [{write: 1}]};
	const frappe = {user_roles: roles, ui: {form: {on: (name, events) => {fields[name] = events;}}, Dialog}, boot: {}, session: {user: "审核人"},
		utils: {escape_html: String, icon: () => ""}, datetime: {str_to_obj: d => new Date(d), str_to_user: String, get_today: () => "2026-11-30"},
		workflow: {has_workflow: () => false}, model: {can_create: () => true}, show_alert() {},
		set_route() {assert.fail("操作离开了厨房执行单");},
		call: async ({method, args}) => {
			const action = method.split(".").pop();
			if (action === "get_kitchen_ledger") return {message: ledger};
			calls.push({action, args});
			if (action === "preview_kitchen_consumption_date") return {message: {consumption_date: args.consumption_date, review_token: "new-date", review_blocker: ""}};
			if (action === "create_kitchen_stock_entry") ledger.stock_entries = [entry];
			else if (["approve_kitchen_issue", "approve_kitchen_consumption"].includes(action)) Object.assign(entry, {docstatus: 1, can_review: false, approved_by: "主管", approved_at: "2026-11-30"});
			else assert.fail(action);
			return {message: {stock_entry: entry.name}};
		}};
	vm.runInNewContext(script, {frappe, cur_frm: frm, __: String});
	fields["Meal Kitchen Day"].refresh(frm);
	return {frappe, k: frm._kitchen, root, entry, ledger, calls, dialogs, dateField,
		refresh: () => fields["Meal Kitchen Day"].refresh(frm)};
}

test("核对未结日可保留原单及视图返回，遇未保存修改仍需确认，原草稿不重复生成", async () => {
	const {frappe, k, root, ledger, calls, entry, refresh} = screen();
	const frm = k.frm, routes = [];
	frm.doc.company = "A";
	frappe.set_route = (...args) => routes.push(args);
	frappe.msgprint = message => {assert.match(message, /先保存/);};
	ledger.stock_entries = [entry];
	ledger.stock_hold = {previous:true, day_name:"PREV", date:"2026-11-29",
		message:"早点、午餐、午点人数待确认，晚餐停供待确认，尚无实际耗用流水，16 项余料待实盘。"};
	await k.load();
	assert.match(root.content, /16 项余料待实盘/);
	assert.doesNotMatch(root.content, /生成领用单/);
	await k.activate({dataset:{act:"order-day"}});
	assert.deepEqual(routes[0], ["Form", "Meal Kitchen Day", "PREV"]);
	Object.assign(frm.doc, {name:"PREV", meal_date:"2026-11-29"});
	Object.assign(ledger, {day_name:"PREV", stock_hold:null, stock_entries:[]});
	refresh();
	const earlier = frm._kitchen;
	await earlier.load();
	assert.equal(earlier.view, "close");
	assert.match(root.content, /返回 2026-11-30 执行单/);
	const back = () => earlier.activate({dataset:{act:"return-day"}});
	frm.is_dirty = () => true;
	await back();
	frm.is_dirty = () => false;
	earlier.counts.set("RICE", "105");
	frappe.confirm = (question, proceed) => {assert.match(question, /尚未保存/);};
	await back();
	assert.equal(routes.length, 1);
	earlier.counts.clear();
	await back();
	assert.deepEqual(routes[1], ["Form", "Meal Kitchen Day", "DAY"]);
	Object.assign(frm.doc, {name:"DAY", meal_date:"2026-11-30"});
	Object.assign(ledger, {day_name:"DAY", stock_entries:[entry]});
	refresh();
	await frm._kitchen.load();
	assert.equal(frm._kitchen.view, "prep");
	assert.match(root.content, /TRANSFER/);
	assert.doesNotMatch(root.content, /生成领用单|返回 2026-11-30/);
	assert.equal(calls.length, 0);
});

test("只允许返回同一学校的库存原单", async () => {
	const {frappe, k, root, calls} = screen();
	k.frm.doc.company = "A";
	const routes = [];
	frappe.set_route = (...args) => routes.push(args);
	for (const company of ["B", "A"]) {
		frappe.tjyKitchenOpen = {name:"DAY", view:"close", returnTo:{stock:true, name:"STE-1", company}};
		await k.load();
		assert.equal(root.content.includes("返回库存单 STE-1"), company === "A");
		await k.activate({dataset:{act:"return-day"}});
	}
	assert.deepEqual(routes,[["Form","Stock Entry","STE-1"]]);
	assert.equal(calls.length, 0);
});

test("资料已齐时显示可复核日期，供餐日前保持日结按钮禁用", async () => {
	const {k, root, ledger} = screen();
	k.frm.perm[0].submit = 1;
	k.frm.doc.owner = "厨房经办";
	Object.assign(ledger, {can_close: false, waiting_for_service: true,
		blockers: ["日结资料已齐，11月30日供餐结束后可复核日结。"]});
	await k.load();
	await k.activate({dataset: {act: "view:close"}});
	assert.match(root.content, /待供餐日复核/);
	assert.match(root.content, /role="status"[^>]*>[\s\S]*11月30日供餐结束后可复核日结/);
	assert.match(root.content, /data-act="submit"[^>]*disabled/);
	Object.assign(ledger, {can_close: true, waiting_for_service: false, blockers: []});
	await k.load();
	assert.match(root.content, /待日结复核/);
	assert.doesNotMatch(root.content, /data-act="submit"[^>]*disabled/);
});

test("仅有单据提交权限的经办员看不到日结复核按钮", async () => {
	const {k, root, ledger} = screen(["Stock User"]);
	k.frm.perm[0].submit = 1;
	k.frm.doc.owner = "另一位经办员";
	ledger.can_close = true;
	await k.load();
	await k.activate({dataset: {act: "view:close"}});
	assert.doesNotMatch(root.content, /data-act="submit"/);
});

test("生成领用草稿留在本页，创建人可以核对真实领用量", async () => {
	const {k, root, entry, calls, dialogs} = screen();
	await k.load();
	k.changed({dataset: {map: "qty", code: "RICE"}, value: "200"});
	await k.createDraft();
	assert.equal(calls[0].args.items[0].qty, "200");
	assert.match(root.content, /待库存主管审核/);
	assert.match(root.content, /200 克/);
	assert.doesNotMatch(root.content, /生成领用单，待审核/);
	k.openStockReview(entry.name, "领用");
	assert.equal(dialogs[0].confirm, undefined);
	assert.match(dialogs[0].fields_dict.details.$wrapper.content, /与计划有差异/);
});

test("耗用建议不代填，可按实测余量换算并保留实际修改，清空或填零的食材不进入草稿", async () => {
	const {k, root, ledger, calls, entry} = screen();
	Object.assign(entry, {name: "USE", action: "耗用", consumption_lines: {RICE: {qty: "240", before: "240", after: "0"}}});
	ledger.rows = Object.entries({RICE: "240", EGG: "0.624", MILK: "1.8", TOFU: "0.384"}).map(
		([item_code, qty]) => ({
			item_code, stock_uom: item_code === "RICE" ? "克" : "公斤",
			allowed_actions: ["耗用", "退料", "损耗"], balance_qty: qty, suggested_consumption_qty: qty,
		}),
	);
	await k.load();
	const open = (action) => k.activate({dataset: {act: "stock:" + action}});
	await open("耗用");
	assert.match(root.content, /data-code="RICE" value=""/);
	assert.doesNotMatch(root.content, /data-code="EGG" value="0.624"/);
	k.changed({dataset: {map: "left", code: "RICE"}, value: "0"});
	for (const [code, value] of [["EGG", "0.5"], ["MILK", ""], ["TOFU", "0"]])
		k.changed({dataset: {map: "qty", code}, value});
	await open("退料");
	assert.match(root.content, /data-code="RICE" value=""/);
	await open("耗用");
	assert.match(root.content, /data-code="MILK" value=""/);
	assert.match(root.content, /data-code="TOFU" value="0"/);
	assert.equal(calls.length, 0);
	await k.createDraft();
	assert.equal(calls[0].args.action, "耗用");
	assert.deepEqual(Array.from(calls[0].args.items, row => ({...row})), [
		{item_code: "RICE", qty: "240"}, {item_code: "EGG", qty: "0.5"},
	]);
	await k.load();
	assert.doesNotMatch(root.content, /提交耗用审核/);
	assert.match(root.content, /待库存主管审核/);
	k.openStockReview(entry.name, "耗用");
	assert.equal(k.stockDialog.confirm, undefined);
});

test("启用单独工作流时不可直接调拨", async () => {
	const {k, entry, ledger, calls, dialogs} = screen();
	Object.assign(entry, {can_review: true, review_blocker: "请按已启用的库存审批工作流审批"});
	ledger.stock_entries.push(entry);
	await k.load();
	k.openStockReview(entry.name, "领用");
	assert.equal(dialogs[0].disabled, true);
	await dialogs[0].confirm();
	assert.equal(calls.length, 0);
});

test("主管确认时使用已核对的版本并返回本页显示调拨结果", async () => {
	const {k, root, entry, ledger, calls, dialogs} = screen();
	entry.can_review = true;
	ledger.stock_entries.push(entry);
	await k.load();
	k.openStockReview(entry.name, "领用");
	const d = dialogs[0];
	assert.equal(d.label, "确认领用并调拨");
	assert.match(d.fields_dict.details.$wrapper.content, /供餐日期 2026-11-30/);
	assert.match(d.fields_dict.details.$wrapper.content, /data-issue-date max="2026-11-28" value="2026-11-28"/);
	assert.equal(d.disabled, false);
	await Promise.all([d.confirm(), d.confirm()]);
	assert.equal(calls.length, 1);
	assert.deepEqual({...calls[0].args}, {day_name: "DAY", stock_entry: "TRANSFER", review_token: "revision", issue_date: "2026-11-28"});
	assert.equal(d.visible, false);
	assert.match(root.content, /已领用/);
	assert.match(root.content, /审核人 主管/);
	assert.match(root.content, /去逐餐供餐/);
});

test("既有耗用草稿在余料盘点审核，显示扣减前后数量和审核记录", async () => {
	const {k, root, entry, ledger, calls, dialogs} = screen();
	Object.assign(entry, {name: "USE", action: "耗用", can_review: true, prepared_by: "厨房经办",
		consumption_lines: {RICE: {before: "240", qty: "200", after: "40"}}});
	ledger.stock_entries = [entry];
	await k.load();
	await k.activate({dataset: {act: "view:ledger"}});
	assert.match(root.content, /审核耗用/);
	assert.doesNotMatch(root.content, /href="\/desk\/stock-entry\/USE"/);
	await k.activate({dataset: {act: "consumption:USE"}});
	const d = dialogs[0];
	assert.match(d.fields_dict.details.$wrapper.content, /小米[\s\S]*240 克[\s\S]*200 克[\s\S]*40 克/);
	assert.equal(d.label, "确认耗用并扣减库存");
	await Promise.all([d.confirm(), d.confirm()]);
	assert.equal(calls.length, 1);
	assert.equal(calls[0].action, "approve_kitchen_consumption");
	assert.deepEqual({...calls[0].args}, {day_name: "DAY", stock_entry: "USE", review_token: "revision", consumption_date: "2026-11-28"});
	assert.match(root.content, /审核人 主管/);
	assert.match(root.content, /清点厨房余料/);
});

test("调整实际加工日期后，必须使用新日期的核对结果", async () => {
	const {k, entry, ledger, calls, dialogs, dateField} = screen();
	Object.assign(entry, {action: "耗用", can_review: true, review_blocker: "2026-11-30 起可确认",
		consumption_lines: {RICE: {before: "240", qty: "200", after: "40", lot_warning: "大米批次有效期至 2026-11-29"}}});
	ledger.stock_entries = [entry];
	await k.load();
	k.openStockReview(entry.name, "耗用");
	assert.match(dialogs[0].fields_dict.details.$wrapper.content, /2026-11-30 起可确认/);
	assert.match(dialogs[0].fields_dict.details.$wrapper.content, /大米批次有效期至 2026-11-29/);
	assert.equal(dialogs[0].disabled, true);
	await dialogs[0].confirm();
	assert.equal(calls.length, 0);
	dateField.value = "2026-11-27";
	await dialogs[0].fields_dict.details.$wrapper.recheck({currentTarget: dateField});
	assert.equal(dialogs[0].disabled, false);
	await dialogs[0].confirm();
	assert.equal(calls.at(-1).args.consumption_date, dateField.value);
	assert.equal(calls.at(-1).args.review_token, "new-date");
});

test("复核页按未确认餐次直达人数与停供核对，余料显式要求实盘", async () => {
	const {k, root, ledger} = screen();
	k.view = "close";
	k.frm.doc.meals = ["早餐","早点","午餐","午点","晚餐"].map((meal_type,i) =>
		({meal_type,actual_confirmed:i===0?1:0}));
	ledger.menus = {晚餐:{suspended:true}};
	ledger.carry_required = true;
	ledger.rows[0].carry_out_qty = 1;
	await k.load();
	assert.match(root.content, /午餐 · 核对人数/);
	assert.match(root.content, /晚餐 · 核对停供/);
	assert.doesNotMatch(root.content, /早餐 · 核对人数/);
	assert.match(root.content, /1 项待实盘/);
	assert.match(root.content, /data-act="carry"/);
	let rendered = false;
	k.draw = () => { rendered = true; };
	await k.activate({dataset:{act:"meal:午餐"}});
	assert.equal(k.view, "meals");
	assert.equal(k.meal, "午餐");
	assert.ok(rendered);
	assert.equal(k.frm.doc.meals[2].actual_confirmed, 0);
});

test("消耗量须实录，校验结存，清空所有余额需确认且提交带依据", async () => {
	const {k, ledger, calls, frappe} = screen();
	ledger.basis_hash = "at-open";
	ledger.rows = [{item_code:"RICE", stock_uom:"克", allowed_actions:["耗用"], balance_qty:"240", suggested_consumption_qty:"200"}];
	await k.load();
	await k.activate({dataset: {act: "stock:耗用"}});
	const left = value => k.changed({dataset: {map:"left", code:"RICE"}, value});
	await assert.rejects(k.createDraft(), /实际操作量/);
	left("241");
	await assert.rejects(k.createDraft(), /超出厨房结存/);
	left("18");
	assert.equal(k.quantityFor(ledger.rows[0]), "222");
	left("0");
	frappe.confirm = (text, yes, no) => {assert.match(text, /耗尽全部 1 项/); no();};
	await k.createDraft();
	assert.equal(calls.length, 0);
	frappe.confirm = (text, yes) => yes();
	await k.createDraft();
	assert.equal(calls[0].args.basis, "at-open");
});

test("前日未结禁止确认实供，待结转不把更早日期当成本日期初", async () => {
	const {k, root, ledger, calls} = screen();
	const readOnly = [];
	k.frm.set_df_property = (field, key, value) => readOnly.push([field, key, value]);
	k.frm.doc.meals = [{name:"r", meal_type:"早餐",actual_confirmed:0,planned_headcount:30}];
	k.meal = "早餐";
	Object.assign(ledger, {opening_day:{day_name:"OLDER"}, stock_hold:{date:"2026-11-29",previous:true,day_name:"PREV",message:"前一日未结"}});
	await k.load();
	await k.activate({dataset:{act:"view:ledger"}});
	assert.match(root.content, /期初结存待结转/);
	assert.match(root.content, /查看最近已结日（仅供参考）/);
	assert.doesNotMatch(root.content, /查看期初来源日结/);
	await k.activate({dataset:{act:"view:meals"}});
	assert.match(root.content, /data-key="actual"[^>]*disabled/);
	assert.doesNotMatch(root.content, /data-act="confirm-meal"/);
	ledger.stock_hold = null;
	ledger.opening_day = {day_name:"PREV"};
	await k.load();
	assert.match(root.content, /data-act="confirm-meal"/);
	await k.activate({dataset:{act:"view:ledger"}});
	assert.match(root.content, /PREV">查看期初来源日结/);
	assert.deepEqual(readOnly, [["meals","read_only",1],["meals","read_only",0]]);
	assert.equal(calls.length,0);
});
