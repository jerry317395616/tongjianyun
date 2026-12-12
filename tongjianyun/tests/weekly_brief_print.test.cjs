const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const script = fs.readFileSync(path.join(__dirname, "../public/js/weekly_brief_print.js"), "utf8");

function preview({fail = false} = {}) {
	const nodes = [], errors = [], timers = new Map(), events = {};
	let prints = 0;
	function createElement(tag) {
		const node = {tag, children: [], style: {}, textContent: "", attrs: {},
			appendChild(el) { this.children.push(el); },
			setAttribute(key, val) { this.attrs[key] = val; },
			remove() { this.removed = true; },
			set innerHTML(value) { assert.fail("打印内容不能作为 HTML 解析"); }};
		nodes.push(node);
		return node;
	}
	const doc = {head:createElement("head"), body:createElement("body"), documentElement:{}, createElement,
		createElementNS: (_, tag) => createElement(tag), fonts: {ready: Promise.resolve()}};
	const win = {focus() {}, print() {prints++; if (fail) throw Error("native print failed");},
		addEventListener: (key, fn) => {events[key] = fn;}};
	const frame = Object.assign(createElement("iframe"), {contentDocument: doc, contentWindow: win});
	const document = {body: createElement("body"), createElement: tag => {assert.equal(tag, "iframe"); return frame;}};
	const frappe = {msgprint: message => errors.push(message)};
	vm.runInNewContext(script, {frappe, document, requestAnimationFrame: cb => cb(),
		setTimeout: fn => {timers.set(1, fn); return 1;}, clearTimeout: id => timers.delete(id)});
	return {print: frappe.tjyPrintWeeklyBrief, frame, errors, events, timers, doc, count: () => prints,
		all: tag => nodes.filter(n => n.tag === tag), text: () => nodes.map(n => n.textContent).join("\n")};
}

test("八类周报以可见数为分母，区分已提交零份与无数据，建议可省略", async () => {
	const v = preview();
	const facts = {周食谱可见记录: 1, 周食谱已提交: 1, 周任务可见记录: 1, 周任务已提交: 0,
		申请可见记录: 2, 申请已提交: 1, 订单可见记录: 0, 配送可见记录: 4, 验收可见记录: 2,
		厨房日结可见记录: 3, 留样可见记录: 7};
	const report = {period: "2026-12-07 至 2026-12-13", facts, note: "仅含可读单据。"};
	assert.equal(await v.print({report, site: "一号食堂", text: "   "}), true);
	assert.equal(v.count(), 1);
	assert.match(v.all("style")[0].textContent, /@page.*A4 portrait/);
	assert.equal(v.doc.documentElement.lang, "zh-CN");
	assert.equal(v.all("tr").length, 9);
	assert.match(v.text(), /可见 8 类，共 20 份/);
	assert.deepEqual(v.all("span").map(s => s.textContent).filter(s => s.endsWith("%")), ["100%", "0%", "50%"]);
	assert.equal(v.all("svg").length, 3);
	assert.match(v.text(), /—/);
	assert.doesNotMatch(v.text(), /园务助手建议|NaN|Infinity/);
	assert.equal(v.frame.removed, undefined);
	v.events.afterprint();
	assert.equal(v.frame.removed, true);
	assert.equal(v.timers.size, 0);
});

test("站点、日期、说明和助手建议只写入文本节点，不打印隐私字段或异常指标", async () => {
	const v = preview();
	const raw = '<img src=x onerror=alert(1)></style><script>bad()</script>&"';
	const report = {period: raw, note: raw, facts: {周任务可见记录: 2, 周任务已提交: raw, 私密: 3456},
		lines: ["child-id"], sources: [{name:"DOC-PRIVATE"}]};
	await v.print({report, site: raw, text: raw + "\n复核"});
	assert.equal(v.text().split(raw).length - 1, 4);
	assert.match(v.text(), /园务助手建议/);
	assert.match(v.text(), /\n复核/);
	assert.doesNotMatch(v.text(), /child-id|DOC-PRIVATE|3456/);
	assert.equal(v.all("script").length + v.all("img").length, 0);
	assert.equal(v.all("svg").length, 0);
	v.timers.get(1)();
	assert.equal(v.frame.removed, true);
});

test("空汇总不伪造业务数据，不重复启动打印，系统打印失败清理 iframe", async () => {
	const v = preview();
	const first = v.print({report: {}});
	assert.equal(await v.print({report: {}}), false);
	await first;
	assert.equal(v.count(), 1);
	assert.match(v.text(), /暂无可显示/);
	assert.equal(v.all("table").length, 0);
	const denied = preview({fail: true});
	assert.equal(await denied.print({report: {}}), false);
	assert.equal(denied.frame.removed, true);
	assert.equal(denied.errors.length, 1);
});
