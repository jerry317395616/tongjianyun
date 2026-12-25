frappe.ui.form.on("Payment Entry", {
    refresh(frm) {
        const scope = frm.doc.__onload?.canteen_settlement;
        if (!scope || frm.is_new()) return;
        if (frm.doc.docstatus !== 2) {
            frm.add_custom_button("供应商付款审核", async () => {
                if (frm.is_dirty()) return frappe.msgprint("请先保存修改，再核对这笔付款。");
                await frappe.require("/assets/tongjianyun/js/payment_review.js");
                return frappe.tjyPaymentReview(frm.doc.name, true);
            });
        }
        frm.add_custom_button("供应商期间汇总", () => {
            frappe.route_options = {...scope};
            return frappe.set_route("query-report", "Tongjianyun Canteen Supplier Accounts");
        });
    }
});
