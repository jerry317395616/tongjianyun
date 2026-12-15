const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const script = fs.readFileSync(require.resolve("../tongjianyun/page/meal_quote_review/meal_quote_review.js"), "utf8");

async function clickOrder(preview) {
    const calls = [], routes = [], dialogs = [], errors = [];
    const root = {
        addEventListener(action, fn) { this[action] = fn; },
        querySelector: () => nullElement, querySelectorAll: () => [],
        setAttribute() {}, removeAttribute() {},
    };
    const nullElement = {scrollIntoView() {}};
    const quote = {name: "Q1", inquiry: "RFQ", state: "已选定", can_order: true, rows: [], problems: []};
    const responses = {queue: [quote], detail: quote, order_preview: preview, convert: ["PO1"]};
    const frappe = {
        pages: {"meal-quote-review": {}}, boot: {}, route_options: {quotation: quote.name},
        utils: {escape_html: String, icon: String}, datetime: {str_to_obj: String},
        tjyMealDesk: {purchaseOrderLink: name => "/order/" + name},
        ui: {
            make_app_page: () => ({main: {empty: () => ({append() {}})}}),
            Dialog: class { constructor(config) { dialogs.push(config); } show() {} hide() {} },
        },
        call: async ({method, args, type}) => {
            const action = method.split(".").pop();
            calls.push({action, type, ...args});
            return {message: responses[action]};
        },
        set_route: path => routes.push(path), confirm: (_, yes) => yes(), msgprint: text => errors.push(text),
    };
    vm.runInNewContext(script, {
        frappe, window: {addEventListener() {}}, document: {createElement: () => root},
        location: {search: ""}, URLSearchParams, requestAnimationFrame() {}, ResizeObserver: class {observe() {}},
    });
    const page = frappe.pages["meal-quote-review"], wrapper = {};
    page.on_page_load(wrapper);
    page.on_page_show(wrapper);
    await new Promise(resolve => setImmediate(resolve));
    await root.click({target: {closest: () => ({dataset: {qr: "order"}})}});
    return {calls, routes, dialogs, errors};
}

test("逾期下单先让经办人确认日期，只提交有效选择和当前选定的报价", async () => {
    const {calls, dialogs, routes, errors} = await clickOrder({orders: [], today: "2026-12-15", rows: 132, past_due: 29});
    assert.deepEqual(calls.at(-1), {action: "order_preview", type: "GET", name: "RFQ", quotation: "Q1"});
    const [dialog] = dialogs;
    assert.match(dialog.fields[0].options, /29 行.*103 行/);
    const date = dialog.fields.find(f => f.fieldname === "arrival_date");
    assert.ok(date.reqd && !date.default);
    for (const arrival_date of ["", "2026-12-14"]) await dialog.primary_action({arrival_date});
    assert.equal(errors.length, 2);
    assert.ok(!calls.some(c => c.type === "POST"));
    await dialog.primary_action({arrival_date: "2026-12-15"});
    assert.deepEqual(calls.at(-1), {action: "convert", type: "POST", name: "RFQ", quotation: "Q1", arrival_date: "2026-12-15"});
    assert.deepEqual(routes, ["/order/PO1"]);
});

test("无逾期时沿用计划，已有订单只跳转", async () => {
    const current = await clickOrder({orders: [], rows: 12, past_due: 0});
    assert.equal(current.dialogs.length, 0);
    assert.deepEqual(current.calls.at(-1), {action: "convert", type: "POST", name: "RFQ", quotation: "Q1"});
    const existing = await clickOrder({orders: ["PO2"]});
    assert.deepEqual(existing.routes, ["/order/PO2"]);
    assert.ok(!existing.calls.some(c => c.type === "POST"));
});
