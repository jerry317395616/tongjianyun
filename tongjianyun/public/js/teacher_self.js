(() => {
    "use strict";
    const key = "tjy.deferredTeacherReminder";

    function prompt() {
        const pending = frappe.boot?.tjy_teacher_profile;
        if (!pending?.genders?.length || frappe.boot.read_only) return;
        // Remember only a per-login opaque marker. Do not persist form fields in the browser.
        try {
            if (sessionStorage.getItem(key) === pending.reminder) return;
        } catch { /* Storage may be disabled in the browser. */ }
        let saving = false;
        const dialog = new frappe.ui.Dialog({
            title: "完善我的入职资料",
            fields: [
                {fieldtype: "HTML", options: "<p>资料提交后由本园人事核对。也可稍后填写，不影响班级工作。</p>"},
                {fieldname: "gender", fieldtype: "Select", label: "性别", reqd: 1,
                    options: ["", ...pending.genders.map(value => ({value, label: frappe.utils.escape_html(__(value))}))]},
                {fieldname: "birth", fieldtype: "Date", label: "出生日期", reqd: 1},
                {fieldname: "joined", fieldtype: "Date", label: "本园入职日期", reqd: 1},
            ],
            secondary_action_label: "稍后填写",
            secondary_action() { dialog.hide(); },
            primary_action_label: "提交园方核对",
            async primary_action({gender, birth, joined}) {
                if (saving) return;
                if (birth >= joined || joined > frappe.datetime.nowdate()) {
                    frappe.msgprint("出生日期须早于入职日期，入职日期不能晚于今天。");
                    return;
                }
                saving = true;
                try {
                    const result = await frappe.call({
                        method: "tongjianyun.tongjianyun_integrations.teacher_self.submit",
                        type: "POST", args: {gender, birth, joined},
                    });
                    if (result?.message?.pending_review) {
                        delete frappe.boot.tjy_teacher_profile;
                        dialog.hide();
                        frappe.show_alert({message: "资料已提交，等待园方核对。", indicator: "green"});
                    }
                } finally {
                    saving = false;
                }
            },
            on_hide() {
                try {
                    sessionStorage.setItem(key, pending.reminder);
                } catch { /* Optional reminder suppression. */ }
                dialog.$wrapper.remove();
            },
        });
        dialog.show();
    }

    if (frappe.app?.sidebar) prompt();
    else $(document).one("app_ready", prompt);
})();
