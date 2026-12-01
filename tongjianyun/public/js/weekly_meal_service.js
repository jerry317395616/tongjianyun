frappe.ui.form.on("Tongjianyun Weekly Meal Service", {
    refresh(frm) {
        if (frm.is_new()) return;
        const field = frm.fields_dict.archive_checklist;
        if (field) {
            const refresh = async () => {
                if (!frappe.tjyWeeklyChecklist) await frappe.require("/assets/tongjianyun/js/meal_service_flow.js");
                return frappe.tjyWeeklyChecklist({name: frm.doc.name}, field.$wrapper);
            };
            const button = $("<button>", {type: "button", class: "btn btn-default btn-sm", text: "查看本周业务核验清单"});
            field.$wrapper.empty().append(button.on("click", refresh));
            if (["待全部办结", "待归档复核", "已归档"].includes(frm.doc.workflow_state)) refresh();
        }
        if (frm.doc.docstatus === 1 && frm.doc.archive_recheck && frappe.user_roles.includes("膳食园方负责人")) {
            frm.add_custom_button("复查归档依据", async () => {
                await frappe.call({method: "tongjianyun.canteen_ops.weekly_obligations.acknowledge_recheck",
                    args: {name: frm.doc.name}, freeze: true});
                await frm.reload_doc();
            });
        }
        if (frm.doc.docstatus !== 0) return;
        if (frm.doc.service_mode !== "园外供餐" && ["周食谱编排中", "待食谱审核"].includes(frm.doc.workflow_state)) {
            frm.add_custom_button(frm.doc.workflow_state === "周食谱编排中" ? "编排周食谱" : "查看待审食谱", async () => {
                const {message} = await frappe.call({method:"tongjianyun.canteen_ops.menu_workflow.open_menu",
                    args:{service:frm.doc.name}, freeze:true});
                return frappe.set_route("Form","Meal Planning Week",message);
            });
        }
        if (frm.doc.service_mode === "园外供餐" && frm.doc.workflow_state === "待供餐方食谱公示") {
            frm.add_custom_button("登记供餐方菜单", () => frappe.set_route("List", "Tongjianyun Meal Publication",
                {company:frm.doc.company, canteen:frm.doc.canteen, week_start:frm.doc.week_start}));
        }
        if (frm.doc.service_mode === "园外供餐" && frappe.model.can_create("Purchase Invoice")) {
            frm.add_custom_button("按接收份数开票", async () => {
                const {message} = await frappe.call({method: "tongjianyun.canteen_ops.weekly_settlement.external_invoice",
                    args: {name: frm.doc.name}, freeze: true});
                const invoice = frappe.model.sync(message)[0];
                return frappe.set_route("Form", invoice.doctype, invoice.name);
            });
        }
        if (frm.has_perm("write")) {
            frm.add_custom_button("刷新办理依据", async () => {
                if (frm.is_dirty()) await frm.save();
                await frappe.call({
                    method: "tongjianyun.canteen_ops.service_flow.prepare_week",
                    args: {canteen: frm.doc.canteen, week: frm.doc.week_start, term_project: frm.doc.term_project},
                    freeze: true
                });
                await frm.reload_doc();
            });
        }
        if (frm.doc.service_mode !== "园外供餐" && frm.doc.workflow_state === "供餐执行中" && !frm.doc.service_ready) {
            frm.add_custom_button("办理待结供餐日", async () => {
                const result = await frappe.call({
                    method: "tongjianyun.canteen_ops.service_flow.pending_day", args: {name: frm.doc.name}, freeze: true
                });
                if (!result.message) return frm.reload_doc();
                frappe.tjyKitchenOpen = {name:result.message, view:"close"};
                return frappe.set_route("Form", "Meal Kitchen Day", result.message);
            });
        }
    }
});
