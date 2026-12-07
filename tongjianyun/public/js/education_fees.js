;(() => {
    const adminRoles = ["童健云管理员", "园务负责人"];
    const companyField = "custom_tjy_fee_company";
    const managesFees = () => adminRoles.some(role => (frappe.user_roles || []).includes(role));

    frappe.ui.form.on("Course", {
        setup(frm) {
            if (!managesFees()) return;
            frm.set_query("fee_term", () => ({
                filters: {company: frm.doc.company || "", docstatus: 1, active: 1},
            }));
            frm.fields_dict.fee_term.df.get_route_options_for_new_doc = () => ({company: frm.doc.company});
            frm.set_df_property("fee_term", "description", "选择本园已提交且启用的方案。首次设置可从下拉菜单新建，提交后回到课程选用。");
        },
    });

    frappe.ui.form.on("Fee Term", {
        term_type(frm) {
            const setup = frm.doc.__onload;
            const issues = setup?.tjy_fee_configuration_issues;
            if (frm.doc.docstatus === 0 && issues?.length) {
                const details = issues.map((issue) => frappe.utils.escape_html(issue)).join("；");
                frm.set_intro(`请补齐或核对收费配置后提交：${details}`, "orange");
                return;
            }
            if (setup?.tjy_fee_template_guidance) {
                frm.set_intro(frappe.utils.escape_html(setup.tjy_fee_template_guidance), "blue");
                return;
            }
            if (frm.doc.term_type === "Session Based Fees") {
                frm.set_intro(__("Billing will be generated based on attendance"));
            } else if (frm.doc.term_type === "Faculty Session Based Fees") {
                frm.set_intro(__("Billing will be generated based on attendance and faculty assigned to the session"));
            }
        },
        setup(frm) {
            if (!managesFees()) return;
            frm.set_query("fees_category", "fee_components", () => ({
                query: "tongjianyun.education_fees.fee_categories",
                filters: {company: frm.doc.company},
            }));
            const category = frm.fields_dict.fee_components.grid.get_field("fees_category");
            category.get_route_options_for_new_doc = () => ({[companyField]: frm.doc.company});
            frm.set_query("cost_center", () => ({
                filters: {company: frm.doc.company || "", disabled: 0, is_group: 0},
            }));
        },
    });
})();
