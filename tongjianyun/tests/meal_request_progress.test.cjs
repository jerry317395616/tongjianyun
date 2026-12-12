const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const context = {frappe: {router: {on() {}}, session: {user: "owner"}, utils: {escape_html: String}}};
const source = fs.readFileSync(require.resolve("../public/js/meal_request_progress.js"), "utf8");
vm.runInNewContext(source.replace("frappe.tjyRequestProgress = {form, execute}",
	"frappe.tjyRequestProgress = {summarize, matches, actions}"), context);
const {summarize, matches, actions} = context.frappe.tjyRequestProgress;
const line = {item_code: "OIL-01", item_name: "胡麻油", uom: "Kg", warehouse: "A", item_group: "油",
	schedule_date: "2026-12-14", production_plan: "P1", rate: 25, qty: 0.003};

test("每日用量与全周合计按原始精度汇总，缺价不冒充完整金额", () => {
	const [one] = summarize([line, {...line, qty: 0.004}, {...line, schedule_date: "2026-12-15", qty: 0.009, rate: 0}]);
	assert.equal(one.days.get("2026-12-14"), 0.007);
	assert.equal(one.days.get("2026-12-15"), 0.009);
	assert.equal(one.qty, 0.016);
	assert.equal(one.priced, false);
	const [priced] = summarize([{...line, qty: 1}, {...line, qty: 2, rate: 20}]);
	assert.equal(priced.amount, 65);
	assert.equal(priced.priced, true);
});

test("同名食材按编码、单位和收货仓库分开，缺日期的需求不丢失", () => {
	const result = summarize([line, {...line, item_code: "OIL-02"}, {...line, uom: "g"},
		{...line, warehouse: "B"}, {...line, schedule_date: null}]);
	assert.equal(result.length, 4);
	assert.equal(result[0].days.get(""), 0.003);
});

test("按名称、编码、分类、日期和有权查看的餐次组合筛选", () => {
	const slots = {P1: "早餐"};
	const filters = {q: "oil-01 ", category: "油", meal: "早餐", date: "2026-12-14"};
	assert.ok(matches(line, filters, slots));
	assert.ok(matches(line, {q: "麻油"}, {}));
	assert.ok(!matches(line, filters, {}));
	for (const key of Object.keys(filters)) assert.ok(!matches(line, {...filters, [key]: "X"}, slots));
});

test("申请人、经办员、审核员的动作分开，草稿不会调用通用提交", () => {
	const row = {stage: "待审核", owner: "owner", progress: {action: "request"}};
	assert.match(actions({...row, can_withdraw: true})[1], /withdraw/);
	assert.equal(actions({...row, owner: "other"})[1], "");
	const manager = {...row, owner: "other", reviewable: true};
	const [help, blocked] = actions({...manager, dispatch_error: "受理人已停用"});
	assert.match(help, /已停用/);
	assert.doesNotMatch(blocked, /approve/);
	assert.match(blocked, /驳回/);
	const [hint, buttons] = actions({...manager, dispatch_to: "buyer", dispatch_label: "采购经办人"});
	assert.match(hint, /采购经办人/);
	assert.match(buttons, /审核通过并下发/);
	assert.match(actions({...row, stage: "已撤回", can_send: true})[1], /send/);
	assert.equal(actions({...row, stage: "已取消", docstatus: 2})[1], "");
});
