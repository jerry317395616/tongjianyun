const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");

function orderView(role = "园务负责人", owner = "maker") {
    const source = fs.readFileSync(require.resolve("../public/js/meal_purchase_order.js"), "utf8");
    const context = {
        __: String, format_currency: v => v.toFixed(2),
        frappe: {
            user: {has_role: r => role === r}, session: {user: "viewer"}, boot: {},
            ui: {form: {on() {}}}, utils: {escape_html: String, icon: String}
        }
    };
    vm.runInNewContext(source.replace('frappe.ui.form.on("Purchase Order",',
        'globalThis.api = {groups, filterRows, calc, qty, renderHeader, renderTable, trackSubmit}; frappe.ui.form.on("Purchase Order",'), context);
    const html = {};
    const panel = {find(selector) {
        const record = v => { html[selector] = v; return node; };
        const node = {html: record, text: record, attr: () => node, prop: () => node, each() {},
            toggleClass: () => node, scrollTop: () => node, scrollLeft: () => node};
        return node;
    }};
    const doc = {owner, docstatus: 0, items: [{supplier_quotation: "Q"}], currency: "CNY"};
    const frm = {page: {}, layout: {}, perm: [{write: 1, submit: 1}]};
    return {context, api: context.api, view: {doc, panel, day: "", search: "", dates: []}, html, frm};
}

const oil = {item_name: "胡麻油", item_code: "Oil-1", uom: "Kg", schedule_date: "2026-12-15",
    qty: 0.003, rate: 1, amount: 0, supplier_quotation: "Q"};

test("订单保留小用量和逐行舍入金额，显示试算差额", () => {
    const {api} = orderView();
    const rows = [3,2,2,3,6,4,1,4,5,6].map(n => ({...oil, qty:n/1000, amount:n > 5 ? 0.01 : 0}));
    const sums = api.calc(rows);
    assert.equal(api.qty(rows), "0.036");
    assert.equal(sums.stored, 0.02);
    assert.equal(sums.diff, -0.016);
    assert.equal(api.calc([{...oil,amount:null}]).stored, null);
});

test("同名不同编码和单位分开，按配送日和食材筛选后不改整单", () => {
    const {api, view, html} = orderView();
    const rows = [oil, {...oil, schedule_date:"2026-12-16"}, {...oil, uom:"瓶"}, {...oil, item_code:"Oil-2"}];
    assert.equal(api.groups(rows).length, 3);
    assert.equal(api.filterRows(rows, "2026-12-15", " oil-1 ").length, 2);
    assert.equal(api.filterRows(rows, "", "麻油").length, 4);
    view.doc.items = rows;
    view.day = "2026-12-15";
    view.search = "oil-1";
    api.renderTable(view);
    assert.match(html[".mpo-count"], /1 种食材 · 2 行/);
    assert.match(html.thead, /12月15日/);
    assert.doesNotMatch(html.thead, /12月16日/);
    view.byDate = true;
    api.renderTable(view);
    assert.match(html.tbody, /2 行/);
    assert.equal(view.doc.items.length, 4);
});

test("创建人不能自审，普通采购员没有确认按钮，其他采购审核人可确认", () => {
    for (const [role, owner, allowed] of [
        ["园务负责人","viewer",false], ["采购经办员","maker",false], ["园务负责人","maker",true]
    ]) {
        const {api, view, html, frm} = orderView(role,owner);
        api.renderHeader(frm,view);
        assert.equal(html[".mpo-next"].includes("确认本单报价"), allowed);
        if (owner === "viewer") assert.match(html[".mpo-note"], /另一位/);
    }
});

test("需要价格复核时先复核，已取消订单不出现提交或配送操作", () => {
    const {api, view, html, frm} = orderView();
    view.doc.custom_meal_quote_snapshot = '{"confirmed":true}';
    view.priceReview = {reason:"需复核",can_create:true};
    api.renderHeader(frm,view);
    assert.match(html[".mpo-next"], /填写价格复核/);
    view.priceReview = {};
    api.renderHeader(frm,view);
    assert.match(html[".mpo-next"], /提交订单/);
    view.doc.docstatus = 2;
    api.renderHeader(frm,view);
    assert.equal(html[".mpo-next"], "");
});

test("仅当前订单的非 JSON 500 提示核对状态，不重提、不覆盖业务校验", () => {
    const {context, api, view, frm, html} = orderView();
    const messages = [];
    let send, fail;
    const events = {
        off() { send = null; return this; },
        on(_, fn) { send = fn; }
    };
    frm.__mealOrderView = view;
    context.window = {cur_frm: frm};
    context.document = {};
    context.$ = () => events;
    context.frappe.msgprint = msg => messages.push(msg);
    const xhr = {status: 500, fail(fn) { fail = fn; }};
    api.trackSubmit(frm);
    send(null, xhr, {url:"/api/method/frappe.desk.form.load.getdoc"});
    assert.equal(fail, undefined);
    send(null, xhr, {url:"/api/method/frappe.desk.form.save.submit"});
    assert.equal(send, null);
    xhr.responseJSON = {exception:"ValidationError"};
    fail();
    assert.equal(messages.length, 0);
    xhr.responseJSON = undefined;
    fail();
    assert.match(messages[0].message, /先刷新订单/);
    assert.match(html[".mpo-note"], /500/);
    frm.__mealOrderView = null;
    fail();
    assert.equal(messages.length, 1);
});

test("经办人可先填选商依据，无异常的草稿由独立审核人一次核对", () => {
    const maker = orderView("采购经办员","viewer");
    maker.view.priceReview = {reason:"选商", can_create:true};
    maker.api.renderHeader(maker.frm,maker.view);
    assert.match(maker.html[".mpo-next"], /填写选商依据/);
    const second = orderView("童健云管理员","maker");
    second.view.priceReview = {reason:"选商", draft:"R1", combined:{version:"1",reason:"价格合理"}};
    second.api.renderHeader(second.frm,second.view);
    assert.match(second.html[".mpo-next"],/确认报价并复核价格/);
    assert.doesNotMatch(second.html[".mpo-next"],/提交订单/);
});
