frappe.ui.form.on("Workflow", {
    refresh(frm) {
        if (frm.is_new() || frm.doc.name !== "本周供餐" || frm.doc.document_type !== "Tongjianyun Weekly Meal Service") return;
        frm.add_custom_button("打开原生流程设计器", () => frappe.set_route("workflow-builder", frm.doc.name));
    }
});
