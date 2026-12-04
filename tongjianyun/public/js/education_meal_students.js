;frappe.ui.form.on("Student", {
  refresh(frm) {
    const businessAdmin = (frappe.user_roles || []).includes("童健云业务管理员");
    const rosterDraft = businessAdmin && frm.is_new() && !frm.doc.student_applicant;
    if (rosterDraft || frm.doc.custom_tjy_meal_roster_only) {
      frm.set_df_property("email_address", "reqd", 0);
      frm.set_df_property("email_address", "description", "可填写联系邮箱。");
      if (businessAdmin) {
        frm.set_df_property("custom_student_batch", "reqd", 1);
        frm.set_df_property("user", "read_only", 1);
      }
    }
  },
});
