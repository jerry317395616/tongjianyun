const test = require("node:test");
const assert = require("node:assert/strict");
const {range, safeCell, ranks, filter} = require("../public/js/diet_review.js");

test("natural periods cross Sunday, year and leap-month boundaries", () => {
    assert.deepEqual(range("2027-01-03","week"), ["2026-12-28","2027-01-03"]);
    assert.deepEqual(range("2027-01-03","week",1), ["2027-01-04","2027-01-10"]);
    assert.deepEqual(range("2024-03-31","month",-1), ["2024-02-01","2024-02-29"]);
    assert.deepEqual(range("2026-12-31","day",1), ["2027-01-01","2027-01-01"]);
});

test("school scope and publication state intersect with the reference search", () => {
    const a = {schools:["a","b"],reference:"S-01",stage:"已发布"};
    const b = {...a,schools:["b"],reference:"S-02"};
    const c = {...a,stage:"待审核"};
    assert.deepEqual(filter([a,b,c],"a","已发布"," s-0 "), [a]);
    assert.deepEqual(filter([a,b,c],"b","待审核","S-02"), []);
    const row = {company:"b",supplier:"配送中心",status:"预警"};
    assert.deepEqual(filter([row],"b","预警","配送"), [row]);
});

test("incomplete evidence stays out of ranking, zero scores are retained", () => {
    const rows = [{company:"A",rate:null},{company:"B",rate:0,low:2},{company:"C",rate:88.9,high:1}];
    assert.deepEqual(ranks(rows), [rows[2],rows[1]]);
    assert.deepEqual(filter(rows,"","不足",""), [rows[1]]);
    assert.deepEqual(filter(rows,"","超标",""), [rows[2]]);
});

test("CSV quotes untrusted labels, keeps numeric deviations numeric", () => {
    assert.equal(safeCell(' =1+2'), '"\' =1+2"');
    assert.equal(safeCell('A,"B"'), '"A,""B"""');
    assert.equal(safeCell(-8.2), '"-8.2"');
    assert.equal(safeCell(null), '""');
});
