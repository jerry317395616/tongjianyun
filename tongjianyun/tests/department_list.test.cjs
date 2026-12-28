const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const script = fs.readFileSync(require.resolve("../public/js/department_list.js"), "utf8");
const root = "All Departments";

function setup({ zh = true, masked = [], settings = {} } = {}) {
	const frappe = {
		listview_settings: { Department: settings },
		get_meta: () => ({ masked_fields: masked }),
		utils: {
			escape_html: s => s.replaceAll("&", "&amp;").replaceAll("<", "&lt;")
				.replaceAll(">", "&gt;").replaceAll('"', "&quot;"),
		},
	};
	const labels = { [root]: "所有部门", Department: "部门", Sales: "销售" };
	vm.runInNewContext(script, { frappe, __: s => (zh && labels[s]) || s });
	return settings.formatters;
}

test("department ID stays in English while the root name and parent link use Chinese", () => {
	const f = setup();
	const doc = Object.freeze({ name: root, department_name: root });
	assert.equal(f.name, undefined);
	const html = f.department_name(root, { label: "Department" }, doc);
	assert.match(html, />所有部门<\/a>/);
	assert.match(html, /data-filter="department_name,=,All Departments"/);
	assert.match(html, /title="部门: 所有部门"/);
	const parent = f.parent_department(root, { label: "Parent Department" }, { name: "园办 - A" });
	assert.match(parent, />所有部门<\/a>/);
	assert.match(parent, /data-filter="parent_department,=,All Departments"/);
});

test("preserve the locale, school-defined names, escaping and empty parents", () => {
	const df = { label: "Department" };
	const f = setup();
	assert.match(setup({ zh: false }).department_name(root, df, { name: root }), />All Departments<\/a>/);
	assert.match(f.department_name(root, df, { name: root + " - A" }), />All Departments<\/a>/);
	assert.match(f.department_name("Sales", df, { name: "Sales - A" }), />Sales<\/a>/);
	assert.doesNotMatch(f.department_name('组"<img>', df, { name: "A" }), /<img/);
	assert.equal(f.parent_department(null, df, { name: root }), "");
});

test("keep existing list settings and avoid filter links on masked fields", () => {
	const original = () => "custom";
	const f = setup({ settings: { formatters: { name: original, department_name: original } } });
	assert.equal(f.name, original);
	assert.equal(f.department_name("园办", {}, { name: "园办 - A" }), "custom");
	const masked = setup({ masked: ["department_name"] });
	assert.doesNotMatch(masked.department_name("***", { label: "Department" }, { name: root }), /data-filter/);
});
