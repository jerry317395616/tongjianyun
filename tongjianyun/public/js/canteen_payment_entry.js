frappe.ui.form.on("Payment Entry", {
    refresh(frm) {
        const scope = frm.doc.__onload?.canteen_settlement;
        if (!scope || frm.is_new()) return;
        frm.add_custom_button("查看供应商结算", () => {
            frappe.route_options = {...scope};
            return frappe.set_route("query-report", "Tongjianyun Canteen Supplier Accounts");
        });
    }
});
