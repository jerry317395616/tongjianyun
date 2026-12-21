const { test } = require("node:test");
const assert = require("node:assert/strict");
const { create } = require("../public/js/cockpit-simulator.js");

test("九种点位可演练，断线期间保留末次采集，重置后无残留", () => {
  const run = create();
  assert.equal(run.points.length, 9);
  const first = run.points[7].value;
  run.act("tick");
  assert.notEqual(run.points[7].value, first);
  run.act("sample");
  run.act("weigh");
  assert.match(run.events[1].detail, /150 g/);
  assert.match(run.events[0].detail, /3.6 kg/);
  run.act("link", 7);
  const last = run.points[7].at;
  run.act("tick");
  assert.equal(run.points[7].at, last);
  assert.equal(run.act("sample"), false);
  run.act("link", 7);
  assert.equal(run.points[7].at, run.clock());
  assert.equal(create().events.length, 0);
});

test("告警、点位状态、抓拍和人工处置互相独立", () => {
  const run = create();
  for (const key of ["gas", "smoke", "capture"]) {
    const n = run.act(key);
    const e = run.events[0];
    assert.equal(e.capture, key === "capture");
    assert.equal(run.points[n].state, "告警");
    run.act("clear", n);
    assert.equal(e.stage, "待处理");
    run.handle(e.id);
    assert.equal(e.stage, "处理中");
    run.handle(e.id);
    assert.equal(e.stage, "已办结");
  }
  for (let i = 0; i < 220; i++) run.act("weigh");
  assert.equal(run.events.length, 200);
});
