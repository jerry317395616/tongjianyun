;(() => {
    frappe.ui.form.on("Course", {
        setup(frm) {
            if (!["童健云管理员", "园务负责人"].some(role => (frappe.user_roles || []).includes(role))) return;
            const selectCompany = () => ({filters: {company: frm.doc.company || ""}});
            const defaults = () => ({company: frm.doc.company});
            frm.set_query("grade_templates", selectCompany);
            frm.fields_dict.grade_templates.df.get_route_options_for_new_doc = defaults;
            frm.fields_dict.subjects.grid.get_field("grade_template").get_route_options_for_new_doc = defaults;
            frm.set_df_property("grade_templates", "description",
                __("Choose a grading template for this school. Use the dropdown to create one if needed."));
        },
    });
})();
