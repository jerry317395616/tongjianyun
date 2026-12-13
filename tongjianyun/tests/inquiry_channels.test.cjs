const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const code = fs.readFileSync(path.join(__dirname, "../public/js/meal_inquiry_board.js"), "utf8");
const context = {esc:s=>String(s).replaceAll("<", "&lt;"), icon:()=>"", btn:()=>"", attr:()=>""};
vm.runInNewContext(code.slice(code.indexOf("function quoteChannels("), code.indexOf("function draw(v)")), context);

test("询价明细按编码、单位和换算率分组，保留原始日期和数量", () => {
    const first = {code:"FOOD", title:"青菜", unit:"Kg", qty:3, factor:1, date:"2026-12-14"};
    const lines = [first, {...first, date:"2026-12-15",qty:2}, {...first,unit:"斤"}, {...first,factor:0.5}];
    const groups = context.groupLines(lines);
    assert.equal(groups.length,3);
    assert.equal(groups[0].sum,5);
    assert.equal(groups[0].rows[1].date, "2026-12-15");
    assert.equal(first.qty,3);
    assert.equal(first.sum,undefined);
});

test("询价渠道提示仅列出仍可询价且缺少渠道的供应商", () => {
    const data = {orders:[],docstatus:1,invited:[
        {title:"<样例>", channel:"缺少门户和邮箱"},
        {title:"乙",channel:"已报价"},
        {title:"丙",channel:"可发邮件邀请"}
    ]};
    const html=context.quoteChannels(data);
    assert.match(html,/1 家供应商/);
    assert.doesNotMatch(html,/<样例>|乙|丙/);
    for(const changes of [{closed:true},{award:"Q"},{docstatus:2},{orders:["P"]},{overdue:true}]) {
        assert.equal(context.quoteChannels({...data,...changes}),"");
    }
});
