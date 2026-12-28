const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const script = fs.readFileSync(path.join(__dirname, "../public/js/meal_home.js"), "utf8");

async function desk(options, user, boot = {}) {
	const events = {}, requests = [];
	const board = {company: "测试园", companies: ["测试园"], canteen: "A",
		sites: [{company: "测试园", name: "A", canteen_name: "食堂"}], days: [],
		today: "2026-12-31", date: "2026-12-31", ...options};
	const root = {
		isConnected: true, clientWidth: 1100, setAttribute() {}, removeAttribute() {},
		hasAttribute() {return false;}, querySelector() {return null;},
		addEventListener(name, handler) {events[name] = handler;},
	};
	const observer = class {observe() {}};
	vm.runInNewContext(script, {
		root_element: {querySelector: () => root, host: {dataset: {}, closest: () => null}},
		document: {getElementById: () => true},
		ResizeObserver: observer, IntersectionObserver: observer,
		frappe: {session: {user: "test"}, user, utils: {escape_html: String}, boot,
			call: async req => {
				requests.push(req);
				return {message: req.method.endsWith("dashboard") ? board : {rows: []}};
			}},
	});
	await new Promise(resolve => setImmediate(resolve));
	assert.match(root.innerHTML, /class="mh-board"/);
	return {root, requests, click: dataset => events.click({target: {closest: () => ({dataset, closest: () => null})}})};
}

test("只向已开通 Flow 的用户显示原生助手，角色未加载时工作台仍可用", async () => {
	const user = {has_role: name => name === "Flow User"};
	const {root} = await desk({}, user, {flow_enabled:true});
	assert.match(root.innerHTML, /data-cmd="native-flow"/);
	assert.doesNotMatch((await desk({}, undefined, {flow_enabled:true})).root.innerHTML, /data-cmd="native-flow"/);
	assert.doesNotMatch((await desk({}, user, {flow_enabled:false})).root.innerHTML, /data-cmd="native-flow"|data-cmd="configure-flow"/);
	const first = (await desk({canteen:""}, user, {tjy_flow_setup:"new", flow_enabled:false})).root;
	assert.match(first.innerHTML, /data-cmd="configure-flow"/);
	assert.doesNotMatch(first.innerHTML, /data-cmd="native-flow"/);
});

test("开园事项与同一单据只显示一次，等待其他人和历史排期分开统计", async () => {
	const action = {kind: "form", doctype: "Tongjianyun Meal Term Project", name: "TERM-1", label: "审核"};
	const {root, click} = await desk({
		opening: {policy: {action, title: "开园重复项"}, canteen: {done: true, title: "已建食堂"}},
		todos: [{title: "历史周次", group: "history", deadline: true, date: "2026-12-01"},
			{title: "学期项目", action: {...action}}],
		waiting: [{title: "等其他人", waiting: true, deadline: true, date: "2026-12-01"},
			{title: "前日未结", waiting: true, blocked: true, deadline: true, date: "2026-12-01"}],
	});
	assert.doesNotMatch(root.innerHTML, /开园重复项/);
	assert.ok(root.innerHTML.indexOf("学期项目") < root.innerHTML.indexOf("历史周次"));
	assert.match(root.innerHTML, /待我办理<b>2/);
	assert.match(root.innerHTML, /待复核<b>1/);
	assert.match(root.innerHTML, /等待他人<b>1/);
	assert.match(root.innerHTML, /前置未完成<b>1/);
	assert.match(root.innerHTML, /逾期<b>1/);
	click({metric: "review"});
	assert.match(root.innerHTML, /学期项目/);
	assert.doesNotMatch(root.innerHTML, /历史周次|等其他人/);
	click({cmd: "done"});
	assert.match(root.innerHTML, /已建食堂/);
});

test("今日看次日准备，跨年和切换任务页不重复查询", async () => {
	const {root, requests, click} = await desk({
		controls: {readiness: "供餐准备", issues: "异常中心"},
		todos: Array.from({length: 21}, (_, i) => ({title: "任务编号" + i})),
	});
	assert.equal(requests[1].args.date, "2027-01-01");
	assert.match(root.innerHTML, /明日供餐准备/);
	assert.match(root.innerHTML, /异常提醒<small> · 01\/01/);
	assert.doesNotMatch(root.innerHTML, /任务编号20/);
	click({page: "1"});
	assert.match(root.innerHTML, /任务编号20/);
	click({metric: "mine"});
	assert.doesNotMatch(root.innerHTML, /任务编号20/);
	assert.equal(requests.length, 2);
	const selected = await desk({date: "2027-01-05", controls: {readiness: "供餐准备"}});
	assert.equal(selected.requests[1].args.date, "2027-01-05");
	assert.match(selected.root.innerHTML, /当日供餐准备/);
});

test("班级教师仅显示授权快捷操作，不请求食堂检查数据", async () => {
	const {root, requests} = await desk({class_only: true, class_note: "小一班",
		days: [{date: "2026-12-31"}], class_actions: [{label: "班级进餐反馈"}]});
	assert.match(root.innerHTML, /小一班/);
	assert.match(root.innerHTML, /班级进餐反馈/);
	assert.doesNotMatch(root.innerHTML, /异常提醒|供餐日历|供餐全流程|供餐准备/);
	assert.equal(requests.length, 1);
});
