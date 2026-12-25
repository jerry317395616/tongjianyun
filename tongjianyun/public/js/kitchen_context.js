(() => {
    // Historical samples must keep the chosen service date and an explicitly entered time.
    frappe.tjyNewSample = (day, choices, pending = []) => {
        const now = frappe.datetime.now_datetime();
        if (!day || day > now.slice(0, 10)) return frappe.msgprint("请选择今天或以前的供餐日期。");
        const backfill = day !== now.slice(0, 10);
        const fields = [];
        const describe = r => [r.site || r.canteen, r.meal_type, r.meal_day || r.external_handover].filter(Boolean).join(" · ");
        if (choices.length > 1) fields.push({
            fieldtype: "Select", fieldname: "source", label: "食堂、餐次及来源单", reqd: 1,
            options: [{label: "请选择实际留样的餐次", value: ""}, ...choices.map((r, i) => ({label: describe(r), value: String(i+1)}))],
        });
        if (backfill) fields.push({
            fieldtype: "Data", fieldname: "at", label: "实际留样时间（时:分）", reqd: 1,
            description: "按原始记录填写，例如 08:15。请勿用补录时间代替。",
        });
        const start = (values = {}) => {
            const source = choices.length > 1 ? choices[Number(values.source) - 1] : choices[0];
            if (choices.length && !source) return frappe.msgprint("请选择来源餐次。");
            const time = String(values.at || "").trim();
            if (backfill && !/^([01]\d|2[0-3]):[0-5]\d$/.test(time)) return frappe.msgprint("请使用 24 小时制填写原始时间，例如 08:15。");
            const defaults = {meal_date: day, sampled_at: backfill ? day + " " + time + ":00" : now};
            for (const key of ["company","canteen","meal_day","external_handover","meal_type","dish","external_dish"]) {
                if (source?.[key]) defaults[key] = source[key];
            }
            return frappe.new_doc("Tongjianyun Food Sample", defaults, doc => Object.assign(doc, defaults));
        };
        if (!fields.length) return start();
        const context = choices.length === 1 ? describe(choices[0]) : "";
        const tip = pending.length ? "未确认实供的餐次请先核对供餐记录。" : "";
        fields.unshift({fieldtype:"HTML",fieldname:"context",options:"<p>"+frappe.utils.escape_html([day,context,tip].filter(Boolean).join(" · "))+"</p>"});
        return frappe.prompt(fields, start, backfill ? "补录食品留样" : "选择供餐来源", "填写留样记录");
    };

    // While waiting for an earlier day, recheck on a Desk event, tab return or timer.
    // Only read days already linked for this user. Never treat a notification as approval.
    const watchers = new Map();
    let timer;
    function stop(host) {
        watchers.delete(host);
        if (!watchers.size) {
            clearInterval(timer);
            timer = null;
        }
    }
    function paused(host) {
        const editor = document.activeElement;
        return document.hidden || !host.getClientRects().length ||
            Array.from(document.querySelectorAll(".modal.show, dialog[open]")).some(dialog => !dialog.contains(host)) ||
            (editor && host.contains(editor) && editor.matches("input,textarea,select,[contenteditable=true]"));
    }
    async function check(host, item) {
        if (!host.isConnected) return stop(host);
        if (item.busy || paused(host)) return;
        item.busy = true;
        try {
            const {message} = await frappe.db.get_value("Meal Kitchen Day", item.name, "docstatus");
            if (watchers.get(host) !== item || !host.isConnected || paused(host)) return;
            if (message && [1, 2].includes(Number(message.docstatus))) {
                if (await item.reload() !== false && watchers.get(host) === item) stop(host);
            }
        } catch (e) {
            console.warn("未能自动核对厨房日结，请手动刷新。", e);
        } finally {
            item.busy = false;
        }
    }
    const tick = () => { for (const [host, item] of watchers) check(host, item); };
    frappe.realtime?.on("list_update", e => { if (e?.doctype === "Meal Kitchen Day") tick(); });
    document.addEventListener("visibilitychange", tick);
    frappe.tjyKitchenWatch = (host, prior, reload) => {
        if (!host) return;
        if (!prior) return stop(host);
        watchers.set(host, {name: prior, reload});
        if (!timer) timer = setInterval(tick, 30000);
    };
    frappe.tjyKitchenWaitingDay = tasks => tasks?.find(t => t.blocked &&
        t.action?.doctype === "Meal Kitchen Day" && t.action.view === "close")?.action.name;
})();
