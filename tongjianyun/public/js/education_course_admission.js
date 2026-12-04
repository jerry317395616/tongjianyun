(() => {
    async function refreshTuition(frm) {
        const course = frm.doc.course;
        const applies = frm.doc.admission_based_on === "Course" &&
            frm.doc.company === "临潼区幼儿园" && course === "大班课程";
        const term = applies ? await frappe.db.get_value("Course", course, "fee_term") : null;
        if (course !== frm.doc.course || (applies &&
            (frm.doc.admission_based_on !== "Course" || frm.doc.company !== "临潼区幼儿园"))) return;

        const exempt = term?.message?.fee_term === "临潼区幼儿园 · 大班免保教费";
        if (!exempt && !frm.schoolTuitionExemptionApplied) return;
        frm.schoolTuitionExemptionApplied = exempt;
        const original = frm.schoolTuitionFieldProperties;
        frm.set_df_property("course_fee_amount", "mandatory_depends_on", exempt ? "" : original.mandatory);
        frm.toggle_reqd("course_fee_amount", !exempt && original.required);
        frm.toggle_enable("course_fee_amount", !exempt && !original.readOnly);
        frm.set_df_property("course_fee_amount", "description",
            exempt ? "大班保教费为 0 元，伙食费按月单独核算。" : original.description);
        if (exempt && frm.doc.docstatus === 0 && frm.doc.course_fee_amount) {
            await frm.set_value("course_fee_amount", 0);
        }
    }

    frappe.ui.form.on("Admission Register", {
        setup(frm) {
            const field = frm.fields_dict.course_fee_amount.df;
            frm.schoolTuitionFieldProperties = {
                mandatory: field.mandatory_depends_on,
                required: field.reqd,
                readOnly: field.read_only,
                description: field.description,
            };
        },
        refresh: refreshTuition,
        company: refreshTuition,
        course: refreshTuition,
        admission_based_on: refreshTuition,
    });
})();
