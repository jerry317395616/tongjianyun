frappe.ui.form.on("Stock Entry", {
    refresh(frm) {
        const name = frm.doc.name;
        const returning = frappe.tjyKitchenReturnStock === name;
        if (returning) delete frappe.tjyKitchenReturnStock;
        const hold = frm.doc.__onload?.tjy_stock_hold;
        const blocked = hold && frm.doc.docstatus === 0 && frm.doc.custom_meal_kitchen_day && !frm.is_new();
        const reload = () => {
            if (frm.doc.name !== name || frm.is_dirty()) return false;
            return frm.reload_doc();
        };
        frappe.tjyKitchenWatch?.(frm.wrapper?.[0] || frm.page.wrapper?.[0] || frm.wrapper || frm.page.wrapper,
            blocked && hold.previous && hold.day_name, reload);
        if (!blocked) return;
        frm.set_intro(frappe.utils.escape_html(hold.message), "orange");
        if (frm.toolbar.get_action_status() === "Submit") {
            frm.page.clear_primary_action();
            frm.layout.message?.children(".form-message").filter((_, el) =>
                el.textContent.trim() === __("Submit this document to confirm")
            ).remove();
        }
        if (hold.day_name) frm.add_custom_button(hold.previous ? "核对未结日期" : "查看后续流水", () => {
            if (frm.is_dirty()) return frappe.msgprint("请先保存本单修改。");
            frappe.tjyKitchenOpen = {name: hold.day_name, view: hold.previous ? "close" : "ledger",
                returnTo: {name, company: frm.doc.company, stock: true}};
            return frappe.set_route("Form", "Meal Kitchen Day", hold.day_name);
        });
        frm.add_custom_button("重新核对条件", () => {
            if (frm.is_dirty()) return frappe.msgprint("请先保存本单修改。");
            return reload();
        });
        if (returning) return reload();
    },
});
