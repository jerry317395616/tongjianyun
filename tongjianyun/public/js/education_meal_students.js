;(() => {
  const businessAdmin = (frappe.user_roles || []).includes("童健云业务管理员");

  // Education's Student refresh loads site settings to decide whether to require a login email.
  if (businessAdmin) frappe.ui.form.off("Student", "refresh");

  frappe.ui.form.on("Student", {
    refresh(frm) {
      const rosterDraft = businessAdmin && frm.is_new() && !frm.doc.student_applicant;
      const rosterOnly = rosterDraft || Boolean(Number(frm.doc.custom_tjy_meal_roster_only));
      if (businessAdmin) {
        frm.set_query("user", () => ({filters: {ignore_user_type: 1}}));
        if (!frm.is_new() && frm.doc.customer) {
          frm.add_custom_button(__("Accounting Ledger"), () => {
            frappe.set_route("query-report", "General Ledger", {party_type: "Customer", party: frm.doc.customer});
          });
        }
        frm.toggle_reqd("custom_student_batch", rosterOnly);
        frm.toggle_enable("user", !rosterOnly);
        frm.toggle_reqd("email_address", !rosterOnly);
      } else if (rosterOnly) {
        frm.toggle_reqd("email_address", false);
      }
    },
  });
})();
