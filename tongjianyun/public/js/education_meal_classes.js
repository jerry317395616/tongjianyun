;frappe.ui.form.on("Student Batch Name", {
  refresh(frm) {
    frm.set_df_property("course", "reqd", Number(!Number(frm.doc.custom_tjy_meal_only_class)));
  },
});
