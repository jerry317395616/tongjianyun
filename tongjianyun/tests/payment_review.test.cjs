const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const {test} = require("node:test");
const code = fs.readFileSync(require.resolve("../public/js/payment_review.js"), "utf8");

test("单笔付款只读复核，不汇总跨期对账单，不直接提交", async () => {
    const calls = [], routes = [];
    let html, button;
    class Dialog {
        fields_dict = {details: {$wrapper: {html: v => html = v, on() {}}}};
        set_primary_action(label, click) { button = {label, click}; }
        show() {}
        hide() {}
    }
    const invoice = {name:"INV", statement:"ST", total:200, balance:112, allocated:65, currency:"CNY",
        total_currency:"CNY", checks:[], orders:[], receiving:[], receipts:[{name:"RC"}],
        returns:[{name:"RT",return_against:"RC"}], history:[]};
    const data = {name:"PAY", supplier:"<A>", amount:65, currency:"CNY", invoices:[invoice],
        own:true, can_review:false, events:[]};
    const frappe = {ui:{Dialog}, utils:{escape_html:s=>s.replaceAll("<","&lt;")},
        call:async opts=>{calls.push(opts);return {message:data}}, set_route:(...args)=>routes.push(args)};
    vm.runInNewContext(code, {frappe});
    await frappe.tjyPaymentReview("PAY");
    assert.equal(calls.length, 1);
    assert.equal(calls[0].type, "GET");
    assert.deepEqual(Object.keys(calls[0].args), ["name"]);
    assert.match(html, /本人制单/);
    assert.match(html, /退自 RC/);
    assert.match(html, /CNY 65.00/);
    assert.doesNotMatch(html, /<A>/);
    assert.equal(button.label, "查看原付款单");
    button.click();
    assert.deepEqual(routes, [["Form","Payment Entry","PAY"]]);
    assert.equal(calls.length, 1);
});
