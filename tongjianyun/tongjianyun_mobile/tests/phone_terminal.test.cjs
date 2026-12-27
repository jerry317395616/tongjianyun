const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const read = (name) => fs.readFileSync(path.join(__dirname, "../web", name + ".js"), "utf8");
function camera(extra = {}) {
  const window = { isSecureContext: true };
  vm.runInNewContext(read("camera"), { window, btoa, ...extra });
  return window.TjyPhoneCamera;
}
test("meal transmits only a majority voted 128 x 96 bitmap in PIL bit order", () => {
  const c = camera(),
    bg = new Uint8Array(128 * 96),
    frames = [bg.slice(), bg.slice(), bg.slice()];
  frames[0][0] = frames[1][0] = 80;
  frames[2][1] = 100;
  frames[0][7] = frames[2][7] = 110;
  frames[0][9] = frames[2][9] = 45;
  const packed = Buffer.from(c.silhouette(bg, frames), "base64");
  assert.equal(packed.length, 1536);
  assert.equal(packed[0], 129);
  assert.equal(packed[1], 64);
  assert.equal(packed.slice(2).some(Boolean), false);
  assert.throws(() => c.silhouette(bg, [bg]));
  assert.equal(c.movement(bg, bg), 0);
  assert.equal(c.movement(bg, bg.slice().fill(48)), 1);
  assert.equal(c.clarity(bg), 0);
});
test("camera is video only, stops all tracks even if permission arrives after pause", async () => {
  let requested,
    count = 0;
  const stream = {
    getTracks: () => [
      {
        stop() {
          count++;
        },
      },
    ],
    getVideoTracks: () => [{ addEventListener() {} }],
  };
  const c = camera({
    navigator: {
      mediaDevices: {
        getUserMedia(args) {
          requested = args;
          return stream;
        },
      },
    },
  });
  const el = { play: async () => {} };
  await assert.rejects(
    c.open(
      el,
      "user",
      () => false,
      () => {},
    ),
  );
  assert.equal(count, 1);
  assert.equal(requested.audio, false);
  await c.open(
    el,
    "environment",
    () => true,
    () => {},
  );
  assert.equal(requested.video.facingMode.ideal, "environment");
  c.close(el);
  assert.equal(count, 2);
  assert.equal(el.srcObject, null);
});
test("crop and mask use the proper coordinate systems for each center", () => {
  const boxes = [];
  const c = camera({
    document: {
      createElement() {
        return {
          getContext() {
            return {
              canvas: this,
              save() {},
              restore() {},
              clip() {},
              beginPath() {},
              rect(...r) {
                boxes.push(r);
              },
              fillRect(...r) {
                boxes.push(r);
              },
              drawImage() {},
            };
          },
        };
      },
    },
  });
  c.frame({ width: 400, height: 200 }, { area: [10, 20, 50, 70], masks: [[10, 5, 25, 15]] });
  c.frame({ width: 400, height: 200 }, { crop: [10, 20, 60, 90], masks: [[10, 5, 35, 20]] });
  assert.deepEqual(boxes.slice(0, 3), boxes.slice(3));
  assert.deepEqual(boxes[1], [40, 40, 200, 140]);
});
async function terminal(mode, issues = []) {
  const nodes = {},
    calls = [],
    handlers = {};
  function node(id) {
    return (nodes[id] ??= {
      hidden: true,
      value: "",
      classList: { toggle() {} },
      children: [],
      append(child) {
        this.children.push(child);
      },
      setAttribute() {},
      removeAttribute(key) {
        delete this[key];
      },
      dataset: {},
      replaceChildren(...kids) {
        this.children = kids;
        if (kids[0]) this.value = kids[0].value;
      },
      scrollIntoView() {},
    });
  }
  const document = {
    getElementById: node,
    hidden: false,
    querySelectorAll: () => [],
    querySelector: node,
    createElement: () => node(Math.random()),
    addEventListener(name, fn) {
      handlers[name] = fn;
    },
  };
  const setup = {
    device: "Terminal",
    revision: "v1",
    today: "2026-01-01",
    latest: "2027-01-01",
    people: [{ id: "e1", label: "Employee", valid: false }],
    direction: "离岗",
    area: [0, 0, 100, 100],
    masks: [],
    shared: [],
    daily: 5,
    monthly: 100,
    start: "06:00",
    end: "21:00",
    limit: 60,
    service: true,
  };
  const plan = { refs: [], people: [], scene: "教职工", revision: "v1" };
  const context = {
    URLSearchParams,
    performance,
    location: { search: "?company=C&site=S&mode=" + mode },
    navigator: { onLine: true },
    document,
    setInterval(fn, interval) {
      handlers[interval] = fn;
    },
    setTimeout(fn, interval) {
      handlers[interval] = fn;
    },
    clearTimeout() {},
    crypto: require("node:crypto").webcrypto,
    clearInterval() {},
    addEventListener(name, fn) {
      handlers[name] = fn;
    },
    Option: class {
      constructor(label, value) {
        this.value = value;
      }
    },
    fetch: async (url, req) => {
      const action = url.split(".").pop();
      calls.push({ action, body: JSON.parse(req.body) });
      if (action === "configure_staff") {
        const body = JSON.parse(req.body);
        if (body.action === "grant") {
          setup.people[0].valid = true;
          setup.revision = "v2";
        } else if (body.action === "enable") issues = [];
      }
      const message =
        {
          personal_context: {
            title: "Dining",
            clock: { epoch: Date.UTC(2026, 0, 1, 1), zone: "Asia/Shanghai", hour: 9 },
          },
          options: {
            clock: { epoch: Date.UTC(2026, 0, 1, 1), zone: "Asia/Shanghai", hour: 9 },
            company: "C",
            title: "Dining",
            patrol: false,
            devices: [{ id: "T", label: "Terminal" }],
          },
          preflight:
            JSON.parse(req.body).mode === "fixed"
              ? { issues, direction: "离岗", window: "06:00 – 21:00" }
              : { issues: [] },
          staff_setup: setup,
          configure_staff: true,
          start: { token: "mock", plan },
          heartbeat: plan,
          submit: { status: "已采集，候选待核实" },
          scan: { status: "待核实" },
        }[action] || {};
      return { ok: true, json: async () => ({ message }) };
    },
  };
  context.window = context;
  for (const name of ["camera", "terminal"]) vm.runInNewContext(read(name), context);
  await new Promise((resolve) => setImmediate(resolve));
  return { node, calls, document, handlers, plan, media: context.TjyPhoneCamera };
}
test("no detector falls back to manual code, no media is sent, background stops the session", async () => {
  const { node, calls, handlers, document } = await terminal("code");
  assert.deepEqual(
    calls.map((x) => x.action),
    ["options", "preflight"],
  );
  await node("start").onclick();
  assert.equal(node("manual").hidden, false);
  node("code").value = "012345ABCD";
  node("scan").onsubmit({ preventDefault() {} });
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(calls.at(-1), {
    action: "scan",
    body: { site: "S", device: "T", token: "mock", code: "012345ABCD" },
  });
  document.hidden = true;
  handlers.visibilitychange();
  assert.equal(calls.at(-1).body.stop, 1);
  assert.equal(node("live").hidden, true);
});
test("video does not start without confirmation and self mode never loads device details", async () => {
  const fixed = await terminal("fixed");
  await fixed.node("start").onclick();
  assert.deepEqual(
    fixed.calls.map((x) => x.action),
    ["options", "preflight"],
  );
  const self = await terminal("self");
  assert.deepEqual(
    self.calls.map((x) => x.action),
    ["personal_context"],
  );
  assert.match(self.node("clock").textContent, /09:00:0/);
  assert.equal(self.node("self").hidden, false);
});

test("blocked staff setup shows specific fixes, no consent prompt, and a working QR alternative", async () => {
  const { node, calls } = await terminal("fixed", [
    { page: "rules", message: "未授权" },
    { page: "privacy", message: "未开启" },
  ]);
  assert.equal(node("start").hidden, true);
  assert.equal(node("approval").hidden, true);
  assert.equal(node("directions").hidden, true);
  assert.equal(node("boundDir").textContent, "仅离岗");
  assert.equal(node("period").textContent, "06:00 – 21:00");
  const items = node("issues").children;
  assert.equal(items.length, 2);
  assert.equal(items[0].children[1].textContent, "登记授权 ›");
  assert.equal(items[1].children[1].textContent, "授权设置 ›");
  await node("start").onclick();
  assert(!calls.some((c) => c.action === "start"));
  node("fallback").onclick();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(node("directions").hidden, false);
  assert.equal(node("start").disabled, false);
  await node("start").onclick();
  assert.equal(calls.at(-1).body.mode, "code");
  assert.equal(calls.at(-1).body.direction, "离岗");
});
test("local preview uses only the device camera and releases it on exit without starting a session", async () => {
  const { node, media, calls } = await terminal("fixed", [{ page: "privacy", message: "未启用" }]);
  let opened = 0;
  media.open = async (video) => {
    opened++;
    video.srcObject = {
      getTracks: () => [
        {
          stop() {
            opened--;
          },
        },
      ],
    };
  };
  await node("tryLens").onclick();
  assert.equal(opened, 1);
  assert.equal(node("capture").hidden, true);
  assert.equal(node("liveInfo").hidden, true);
  node("pause").onclick();
  assert.equal(opened, 0);
  assert(calls.every((c) => ["options", "preflight"].includes(c.action)));
});
test("server direction overrides local clock and device changes require fresh confirmation", async () => {
  const { node, calls } = await terminal("fixed");
  assert.equal(node("start").disabled, true);
  assert.equal(node("approval").hidden, false);
  node("consent").checked = true;
  node("consent").onchange();
  assert.equal(node("start").disabled, false);
  node("device").onchange();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(node("consent").checked, false);
  node("consent").checked = true;
  node("consent").onchange();
  await node("start").onclick();
  assert.equal(calls.at(-1).body.direction, "离岗");
  assert.equal(calls.at(-1).body.consent, 1);
});

test("a manager can register, review the updated roster and enable without leaving the phone page", async () => {
  const { node, calls } = await terminal("fixed", [{ page: "rules", message: "未授权" }]);
  await node("issues").children[0].children[1].onclick();
  assert.equal(node("videoSettings").hidden, false);
  assert.equal(node("grantForm").hidden, false);
  assert.equal(node("policySave").disabled, true);
  assert.equal(node("grantConfirm").checked, false);
  node("staffMember").value = "e1";
  node("staffMember").onchange();
  node("grantProof").value = "grant-id";
  node("grantDate").value = "2026-03-01";
  node("grantConfirm").checked = true;
  await node("grantForm").onsubmit({ preventDefault() {} });
  assert.equal(node("policyForm").hidden, false);
  assert.equal(node("policySave").disabled, false);
  assert.equal(node("policyConfirm").checked, false);
  assert.equal(node("grantProof").value, "");
  assert.equal(node("staffTo").value, "21:00");
  node("staffTo").value = "22:00";
  node("policyDate").value = "2026-02-01";
  node("policyProof").value = "ref";
  node("policyConfirm").checked = node("channelConfirm").checked = true;
  await node("policyForm").onsubmit({ preventDefault() {} });
  assert.deepEqual(
    calls.filter((c) => c.action === "configure_staff").map((c) => c.body),
    [
      {
        site: "S",
        device: "T",
        revision: "v1",
        action: "grant",
        data: { employee: "e1", proof: "grant-id", until: "2026-03-01", confirm: true },
      },
      {
        site: "S",
        device: "T",
        revision: "v2",
        action: "enable",
        data: {
          direction: "离岗",
          start: "06:00",
          end: "22:00",
          proof: "ref",
          until: "2026-02-01",
          approved: true,
          staff: true,
        },
      },
    ],
  );
  assert.equal(calls.at(-1).action, "preflight");
  assert.equal(node("videoSettings").hidden, true);
  assert.equal(node("staffMember").children.length, 0);
  assert.equal(node("start").disabled, true);
  assert(!calls.some((c) => c.action === "start"));
});
test("leaving phone settings discards personal details and consent without writes", async () => {
  const { node, calls } = await terminal("fixed");
  await node("editVideo").onclick();
  node("grantProof").value = "proof";
  node("grantConfirm").checked = true;
  await node("quitSettings").onclick();
  assert.equal(node("grantProof").value, "");
  assert.equal(node("grantConfirm").checked, false);
  assert.equal(node("config").hidden, false);
  assert(!calls.some((c) => c.action === "configure_staff"));
});
test("a phone must confirm the single still, discard on timeout or background, and submit only once", async () => {
  const { node, calls, handlers, media, document, plan } = await terminal("fixed");
  plan.people = [{ ref: "r", id: "E", label: "Test" }];
  plan.refs = ["r"];
  media.open = async (video) => {
    assert.equal(node("scene").hidden, false);
    video.readyState = 3;
    video.srcObject = { getTracks: () => [] };
  };
  media.reference = async () => "reference";
  media.burst = async () => ({ shot: "still" });
  media.frame = media.gray = () => ({});
  media.movement = () => 0.2;
  media.pause = async () => {};
  node("consent").checked = true;
  node("consent").onchange();
  await node("start").onclick();
  node("photos").files = [{ name: "E.jpg" }];
  await node("photos").onchange();
  await node("ready").onclick();
  const trigger = async () => {
    node("capture").onclick();
    await handlers[420]();
    assert.equal(node("reviewFrame").hidden, false);
    assert.match(node("still").src, /still$/);
  };
  await trigger();
  node("discard").onclick();
  assert.equal(node("still").src, undefined);
  await trigger();
  handlers[30000]();
  assert.equal(node("still").src, undefined);
  await trigger();
  assert.equal(calls.filter((c) => c.action === "submit").length, 0);
  await node("sendFrame").onclick();
  await node("sendFrame").onclick();
  const sent = calls.filter((c) => c.action === "submit");
  assert.equal(sent.length, 1);
  assert.deepEqual(sent[0].body.packet.gallery, { r: "reference" });
  assert.equal(sent[0].body.packet.shot, "still");
  assert.equal(node("still").src, undefined);
  document.hidden = true;
  handlers.visibilitychange();
  assert.equal(node("live").hidden, true);
  assert.equal(node("preview").srcObject, null);
});

test("supervised automatic mode requires opt-in, cancels, waits for empty scene and stops in background", async () => {
  const { node, calls, handlers, media, document, plan } = await terminal("fixed");
  plan.people = [{ ref: "r", id: "E", label: "First" }];
  plan.refs = ["r"];
  plan.retention = { mode: "video", automatic: true, photo: 2, video: 1 };
  media.open = async (v) => {
    v.readyState = 3;
    v.srcObject = { getTracks: () => [] };
  };
  media.reference = async () => "ref";
  media.burst = async () => ({ shot: "single" });
  media.frame = media.gray = () => ({});
  let change = 0.2;
  media.movement = () => change;
  media.pause = async () => {};
  media.clip = async () => Array(24).fill("masked");
  node("consent").checked = true;
  node("consent").onchange();
  await node("start").onclick();
  assert.equal(node("retain").checked, false);
  assert.equal(node("automatic").checked, false);
  node("photos").files = [{ name: "E.jpg" }];
  await node("photos").onchange();
  node("retain").checked = node("automatic").checked = true;
  await node("ready").onclick();
  await handlers[420]();
  assert.equal(node("reviewFrame").hidden, true);
  node("capture").onclick();
  await handlers[420]();
  assert.equal(node("reviewFrame").hidden, false);
  node("discard").onclick();
  handlers[3000]();
  await handlers[420]();
  assert.equal(node("reviewFrame").hidden, true);
  assert.equal(calls.filter((x) => x.action === "submit").length, 0);
  change = 0;
  for (let i = 0; i < 3; i++) await handlers[420]();
  change = 0.2;
  await handlers[420]();
  assert.equal(node("reviewFrame").hidden, false);
  handlers[3000]();
  await new Promise((resolve) => setImmediate(resolve));
  const sent = calls.filter((x) => x.action === "submit");
  assert.equal(sent.length, 1);
  assert.equal(sent[0].body.packet.retain, "video");
  assert.equal(sent[0].body.packet.clip.length, 24);
  assert.equal(sent[0].body.packet.automatic, true);
  document.hidden = true;
  handlers.visibilitychange();
  handlers[3000]();
  assert.equal(node("preview").srcObject, null);
  assert.equal(node("automatic").checked, false);
  assert.equal(calls.filter((x) => x.action === "submit").length, 1);
});
