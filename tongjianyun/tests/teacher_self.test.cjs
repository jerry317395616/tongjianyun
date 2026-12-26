const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs"), path = require("node:path"), vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../public/js/teacher_self.js"), "utf8");

function desk() {
    const storage = new Map(), dialogs = [], calls = [];
    const pending = {genders: ["Female"], reminder: "opaque"};
    const frappe = {
        boot: {tjy_teacher_profile: pending}, app: {sidebar: {}}, utils: {escape_html: v => v},
        ui: {Dialog: class {
            constructor(data) { Object.assign(this, data); this.$wrapper = {remove() {}}; }
            show() { dialogs.push(this); }
            hide() { this.on_hide(); }
        }},
        msgprint() {}, show_alert() {}, datetime: {nowdate: () => "2026-12-21"},
        call: async request => { calls.push(request); return {message: {pending_review: true}}; },
    };
    const sessionStorage = {getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value)};
    const start = () => vm.runInNewContext(source, {frappe, sessionStorage, __: v => v});
    return {start, frappe, calls, dialogs, storage};
}

test("no unsolicited prompt, skip leaves no form data, new login can resume", () => {
    const {start, frappe, calls, dialogs, storage} = desk();
    frappe.boot.read_only = true;
    start();
    assert.equal(dialogs.length, 0);
    frappe.boot.read_only = false;
    start();
    dialogs[0].secondary_action();
    start();
    assert.equal(dialogs.length, 1);
    assert.equal(calls.length, 0);
    assert.deepEqual([...storage.values()], ["opaque"]);
    frappe.boot.tjy_teacher_profile.reminder = "next";
    start();
    assert.equal(dialogs.length, 2);
});

test("only self-service fields go to the review endpoint once", async () => {
    const {start, calls, dialogs, storage} = desk();
    start();
    const values = {gender: "Female", birth: "1991-02-03", joined: "2020-11-12"};
    const dialog = dialogs[0];
    await dialog.primary_action({...values, joined: "2030-01-01"});
    assert.equal(calls.length, 0);
    await Promise.all([dialog.primary_action({...values, user: "other"}), dialog.primary_action(values)]);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].method, "tongjianyun.tongjianyun_integrations.teacher_self.submit");
    assert.equal(calls[0].type, "POST");
    assert.deepEqual({...calls[0].args}, values);
    assert.deepEqual([...storage.values()], ["opaque"]);
    start();
    assert.equal(dialogs.length, 1);
});
