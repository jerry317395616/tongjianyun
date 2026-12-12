const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {test} = require("node:test");
const vm = require("node:vm");
const script = fs.readFileSync(path.join(__dirname, "../public/js/director_board.js"), "utf8");

function dashboard(change = () => {}) {
	const actions = [], handlers = {}, tip = {}, frappe = {};
	const body = {querySelector: () => root};
	const root = {
		addEventListener: (name, fn) => {handlers[name] = fn;},
		querySelector: selector => selector === "[data-dr-tip]" ? tip : null
	};
	const data = {period: "month", start: "2026-12-01", end: "2026-12-31", sources: [],
		sections: [{id: "service", title: "供餐与成本", topic: "kitchen", note: "缺少金额时留空",
			metrics: [{label: "实供人次", value: 0}, {label: "每餐成本", value: null}],
			actions: [{kind: "report", label: "打开报表<script>", report: "report-id"}]}],
		trend: [{label: "12-01", planned: 60, actual: 0}, {label: "12-02", planned: null, actual: null, pending: 1}]};
	change(data);
	vm.runInNewContext(script, {frappe});
	frappe.tjyDirectorBoard.render({body, data, esc: s => String(s).replaceAll("<", "&lt;"),
		act: a => actions.push(a.report), refresh: args => actions.push(args.period),
		close: () => actions.push("close"), askAI: topic => actions.push(topic)});
	const click = label => {
		const tag = body.innerHTML.split("</button>").find(t => t.endsWith(">" + label));
		assert.ok(tag, "找不到按钮 " + label);
		const drAction = tag.match(/data-dr-action="(\d+)"/)[1];
		handlers.click({target: {closest: () => ({dataset: {drAction}})}});
	};
	return {html: body.innerHTML, click, actions, tip, handlers};
}

test("缺数与确认零人次有不同标记，点击图表显示可读数值", () => {
	const v = dashboard();
	assert.match(v.html, /<em>0<\/em>/);
	assert.match(v.html, /<em>—<\/em>/);
	assert.match(v.html, /部分数据缺失/);
	assert.doesNotMatch(v.html, /NaN|<script>/);
	const point = {title: "12-02 待核 1", setAttribute() {}};
	v.handlers.click({target: {closest: sel => sel === "[data-dr-point]" ? point : null}});
	assert.equal(v.tip.textContent, point.title);
});

test("切换学期只请求刷新，下钻时先关闭经营分析", () => {
	const v = dashboard();
	assert.deepEqual(v.actions, []);
	v.click("学期");
	v.click("打开报表&lt;script>");
	assert.deepEqual(v.actions, ["term", "close", "report-id"]);
});

test("无明确学期时保持周期可切换，不伪造图表", () => {
	const v = dashboard(data => Object.assign(data, {period: "term", sections: [], trend: [], notice: "请核对学期项目"}));
	assert.match(v.html, /请核对学期项目/);
	assert.doesNotMatch(v.html, /dr-chart|undefined/);
	v.click("周");
	assert.deepEqual(v.actions, ["week"]);
});
