(() => {
    async function showStock(frm, refreshEvidence) {
        const name = frm.doc.name;
        if (frm._weeklyStockLoading === name || frm._weeklyStockDialog?.$wrapper.is(":visible")) return;
        frm._weeklyStockLoading = name;
        let data;
        try {
            ({message: data} = await frappe.call({
                method: "tongjianyun.canteen_ops.service_flow.stock_shortages", args: {name}, freeze: true
            }));
        } finally {
            if (frm._weeklyStockLoading === name) delete frm._weeklyStockLoading;
        }
        if (window.cur_frm !== frm || frm.doc.name !== name) return;
        const dates = [...new Set(data.rows.map(row => row.date))];
        const ready = data.status === "全周已备齐";
        const refresh = ready && frm.doc.stock_route !== data.status && frm.has_perm("write");
        let dialog;
        dialog = new frappe.ui.Dialog({
            title: "本周备料依据", size: "large",
            fields: [
                {fieldtype: "Select", fieldname: "day", label: "供餐日", options: dates.join("\n"),
                    default: dates[0], hidden: !dates.length, onchange: render},
                {fieldtype: "HTML", fieldname: "balance"}
            ],
            primary_action_label: refresh ? "刷新办理依据" : ready ? "返回周单" : "查看采购需求预览",
            primary_action() {
                dialog.hide();
                if (refresh) return refreshEvidence();
                if (ready) return;
                frappe.tjy_week_task_destination = {name: data.week, section: "procurement"};
                return frappe.set_route("Form", "Meal Planning Week", data.week);
            }
        });
        function render() {
            if (!dialog) return;
            const body = dialog.fields_dict.balance.$wrapper.empty();
            if (!dates.length) {
                $("<p>", {class: "text-muted", text: data.note}).appendTo(body);
                if (ready) {
                    const action = frm.doc.workflow_state === "采购与备料中" ? "确认备料，开始供餐" : "库存充足，开始供餐";
                    const next = refresh ? "刷新后，请从周单「操作」选择" : "请膳食经办员从周单「操作」选择";
                    $("<p>").text(next + "「" + action + "」。").appendTo(body);
                }
                return;
            }
            const day = dialog.get_value("day") || dates[0];
            const rows = data.rows.filter(row => row.date === day);
            $("<h5>").text(day + " · " + rows.length + " 种食材待补料").appendTo(body);
            const hint = day < data.today
                ? "这个供餐日已过。请核对当时的验收、领用和实际供餐记录；仍需采购的后续日期可在采购需求预览中办理。"
                : "采购经办员核对尚未申请的需求，验收员登记实际到货。入库后系统自动重算，若仍显示旧结果可点击「刷新办理依据」。";
            $("<p>", {class: "text-muted", text: hint}).appendTo(body);
            const table = $("<table>", {class: "table table-sm", "aria-label": "备料缺口"}).appendTo(
                $("<div>", {class: "table-responsive"}).appendTo(body));
            const header = $("<tr>").appendTo($("<thead>").appendTo(table));
            for (const label of ["食材", "单位", "计划量", "已领备料", "可分配库存", "缺口"]) {
                $("<th>", {scope: "col", text: label}).appendTo(header);
            }
            const tbody = $("<tbody>").appendTo(table);
            const quantity = new Intl.NumberFormat("zh-CN", {maximumSignificantDigits: 9});
            for (const row of rows) {
                const tr = $("<tr>").appendTo(tbody);
                $("<th>", {scope: "row", text: row.item_name}).appendTo(tr);
                $("<td>").text(__(row.uom)).appendTo(tr);
                for (const key of ["planned", "issued", "allocated", "shortage"]) {
                    const td = $("<td>", {class: "text-nowrap"}).appendTo(tr);
                    (key === "shortage" ? $("<strong>").appendTo(td) : td).text(quantity.format(row[key]));
                }
            }
        }
        frm._weeklyStockDialog = dialog;
        dialog.$wrapper.addClass("tjy-week-stock").one("hidden.bs.modal", () => {
            if (frm._weeklyStockDialog === dialog) delete frm._weeklyStockDialog;
        });
        dialog.show();
        render();
    }

    $(document).on("form-refresh.tjyWeeklyService", (_event, frm) => {
        if (frm.doctype !== "Tongjianyun Weekly Meal Service") return;
        const layout = $(frm.layout.wrapper);
        layout.prev(".tjy-week-stock-summary").remove();
        if (frm.is_new()) return;
        frm.add_custom_button("查看岗位分工", async () => {
            await frappe.require("/assets/tongjianyun/js/meal_service_flow.js?v=20261225.handoff.js");
            await frappe.tjyMealFlow.open({canteen: frm.doc.canteen, week: frm.doc.week_start, view: "roles"});
        });
        const field = frm.fields_dict.archive_checklist;
        if (field) {
            const refresh = async () => {
                if (!frappe.tjyWeeklyChecklist) await frappe.require("/assets/tongjianyun/js/meal_service_flow.js?v=20261225.handoff.js");
                await frappe.tjyWeeklyChecklist({name: frm.doc.name}, field.$wrapper, {
                    state: frm.doc.workflow_state, savedReady: !!frm.doc.archive_ready, returnReason: frm.doc.return_reason,
                    canPrepare: frm.has_perm("write") && ["财务经办员","童健云管理员"].some(role=>frappe.user_roles.includes(role)), refresh: refreshEvidence
                });
                if (window.cur_frm === frm && frappe.tjyWeeklyArchiveTarget === frm.doc.name) {
                    delete frappe.tjyWeeklyArchiveTarget;
                    field.$wrapper.find("h4").first().trigger("focus");
                }
            };
            const button = $("<button>", {type: "button", class: "btn btn-default btn-sm", text: "查看本周业务核验清单"});
            field.$wrapper.empty().append(button.on("click", refresh));
            if (["待全部办结", "待归档复核", "已归档"].includes(frm.doc.workflow_state)) refresh();
        }
        if (frm.doc.docstatus === 1 && frm.doc.archive_recheck && ["园务负责人","童健云管理员"].some(role=>frappe.user_roles.includes(role))) {
            frm.add_custom_button("复查归档依据", async () => {
                await frappe.call({method: "tongjianyun.canteen_ops.weekly_obligations.acknowledge_recheck",
                    args: {name: frm.doc.name}, freeze: true});
                await frm.reload_doc();
            });
        }
        if (frm.doc.docstatus === 2 && frm.doc.workflow_state === "已撤销归档" && frappe.perm.get_perm(frm.doctype)[0]?.amend && frappe.model.can_create(frm.doctype)) {
            frm.add_custom_button("建立或打开修订稿", async () => {
                const {message} = await frappe.call({method: "tongjianyun.canteen_ops.service_flow.prepare_week",
                    args: {canteen: frm.doc.canteen, week: frm.doc.week_start, term_project: frm.doc.term_project, amended_from: frm.doc.name},
                    freeze: true});
                return frappe.set_route("Form", frm.doctype, message);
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
        const stockStage = frm.doc.service_mode !== "园外供餐" && ["待库存核对", "采购与备料中"].includes(frm.doc.workflow_state);
        async function refreshEvidence() {
            if (frm.is_dirty()) await frm.save();
            await frappe.call({
                method: "tongjianyun.canteen_ops.service_flow.prepare_week",
                args: {canteen: frm.doc.canteen, week: frm.doc.week_start, term_project: frm.doc.term_project},
                freeze: true
            });
            await frm.reload_doc();
        }
        if (stockStage) {
            const panel = $("<section>", {class: "tjy-week-stock-summary", "aria-label": "本周备料"}).insertBefore(layout);
            const body = $("<div>").appendTo(panel);
            $("<strong>").text("本周备料 · " + (frm.doc.stock_route || "待核对")).appendTo(body);
            $("<p>").text(frm.doc.evidence_note || "请刷新办理依据，核对合格库存。").appendTo(body);
            const controls = $("<div>", {class: "tjy-week-stock-actions"}).appendTo(panel);
            if (frm.has_perm("write")) {
                $("<button>", {type: "button", class: "btn btn-default", text: "刷新办理依据"})
                    .on("click", refreshEvidence).appendTo(controls);
            }
            if (frappe.model.can_read("Meal Planning Week")) {
                $("<button>", {type: "button", class: "btn btn-primary", text: "查看备料依据"})
                    .on("click", () => showStock(frm, refreshEvidence)).appendTo(controls);
            }
            if (frappe.tjyWeeklyStockTarget === frm.doc.name && frappe.model.can_read("Meal Planning Week")) {
                delete frappe.tjyWeeklyStockTarget;
                showStock(frm, refreshEvidence);
            }
        }
        if (!stockStage && frm.has_perm("write")) frm.add_custom_button("刷新办理依据", refreshEvidence);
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
    });
})();

(() => {
    const method = "tongjianyun.canteen_ops.week_execution_scope.";
    const call = async (action, args) => (await frappe.call({method: method + action, args})).message;

    function chooseDate(frm, scope) {
        const dialog = new frappe.ui.Dialog({
            title: "确认线上执行起始日",
            fields: [{fieldname: "start", fieldtype: "Date", label: "从哪天开始在线办理供餐",
                default: scope.suggested_start, reqd: 1,
                description: "这一天起按食谱办理采购、备料和日结。之前的计划供餐日可在周总单核实实际供餐情况。"}],
            primary_action_label: "确认起始日",
            async primary_action(values) {
                const earliest = scope.earliest_start || scope.week_start;
                if (values.start < earliest || values.start > scope.latest_start) {
                    frappe.msgprint("可选日期为 " + earliest + " 至 " + scope.latest_start + "。");
                    return;
                }
                await call("confirm_start", {name: frm.doc.name, start_date: values.start});
                dialog.hide();
                await frm.reload_doc();
            }
        });
        dialog.show();
    }

    function verifyDay(frm, scope, row) {
        const files = scope.files.map(f => ({label: f.file_name, value: f.name}));
        const dialog = new frappe.ui.Dialog({
            title: row.date + " · 核实历史供餐",
            fields: [
                {fieldname: "status", fieldtype: "Select", options: row.has_service_record ? "已供餐" : "\n已供餐\n未供餐",
                    label: "当天实际情况", reqd: 1},
                {fieldname: "reason", fieldtype: "Small Text", label: "核实说明", reqd: 1,
                    description: "记录当天的供餐依据或实际停供原因。"},
                {fieldname: "proof", fieldtype: "Select", options: [{label: "", value: ""}, ...files],
                    label: "供餐凭证", depends_on: "eval:doc.status=='已供餐'",
                    description: "选择本周总单已上传的供餐记录，也可在下方上传。"},
                {fieldname: "upload", fieldtype: "Button", label: "上传供餐凭证", depends_on: "eval:doc.status=='已供餐'",
                    click() {
                        new frappe.ui.FileUploader({
                            doctype: frm.doctype, docname: frm.doc.name, allow_multiple: false, make_attachments_public: false,
                            on_success(file) {
                                if (!files.some(option => option.value === file.name)) files.push({label: file.file_name, value: file.name});
                                const field = dialog.get_field("proof");
                                field.df.options = [{label: "", value: ""}, ...files];
                                field.refresh();
                                dialog.set_value("proof", file.name);
                            }
                        });
                    }}
            ],
            primary_action_label: "保存核实记录",
            async primary_action(values) {
                if (values.status === "已供餐" && !values.proof) {
                    frappe.msgprint("请选择或上传当天的供餐凭证。");
                    return;
                }
                await call("confirm_history", {name: frm.doc.name, date: row.date, status: values.status,
                    reason: values.reason, file: values.proof || null, version: scope.version});
                dialog.hide();
                await frm.reload_doc();
            }
        });
        dialog.show();
    }

    async function render(frm) {
        const id = frm.doc.name;
        const layout = $(frm.layout.wrapper);
        layout.parent().children(".tjy-week-execution").remove();
        if (frm.is_new() || frm.doc.docstatus === 2 || !["自主经营", "委托承包"].includes(frm.doc.service_mode)) return;
        const ticket = (frm._executionScopeTicket || 0) + 1;
        frm._executionScopeTicket = ticket;
        const scope = await call("get_scope", {name: id});
        if (!scope || window.cur_frm !== frm || frm.doc.name !== id || frm._executionScopeTicket !== ticket) return;
        if (!scope.confirmed && !scope.can_edit) return;
        const stockPanel = layout.prev(".tjy-week-stock-summary");
        const panel = $("<section>", {class: "tjy-week-execution border rounded p-3 mb-3", "aria-label": "线上执行范围"})
            .insertBefore(stockPanel.length ? stockPanel : layout);
        const header = $("<div>", {class: "d-flex align-items-center justify-content-between flex-wrap"}).appendTo(panel);
        $("<strong>").text(scope.confirmed ? "线上执行自 " + scope.start_date : "确认本周从哪天开始在线供餐").appendTo(header);
        if (!scope.confirmed) {
            $("<button>", {type: "button", class: "btn btn-default btn-sm", text: "选择起始日"})
                .on("click", () => chooseDate(frm, scope)).appendTo(header);
            return;
        }
        if (!scope.days.length) return;
        $("<p>", {class: "text-muted mt-2 mb-1", text: "起始日前的供餐记录在这里核实，周归档时一并检查。"}).appendTo(panel);
        if (frm.doc.workflow_state === "待归档复核" && scope.days.some(row => row.status.includes("待"))) {
            $("<p>", {class: "text-warning", text: "请园方负责人在操作中选择「退回补办归档依据」，由经办员补齐历史记录后重新送核。"}).appendTo(panel);
        }
        for (const row of scope.days) {
            const line = $("<div>", {class: "d-flex align-items-center justify-content-between py-2 border-top"}).appendTo(panel);
            const info = $("<div>").appendTo(line);
            $("<strong>").text(row.date).appendTo(info);
            $("<span>", {class: "ml-2"}).text(row.status).appendTo(info);
            if (row.reason) $("<small>", {class: "d-block text-muted"}).text(row.reason).appendTo(info);
            if (/^\/(private\/)?files\//.test(row.file_url || "")) {
                $("<a>", {href: row.file_url, target: "_blank", rel: "noopener", text: "查看供餐凭证"}).appendTo(info);
            }
            if (scope.can_edit && !row.online) {
                $("<button>", {type: "button", class: "btn btn-default btn-xs",
                    text: row.status === "历史待补录" ? "核实这一天" : "更正记录"})
                    .on("click", () => verifyDay(frm, scope, row)).appendTo(line);
            }
        }
    }
    $(document).on("form-refresh.tjyWeekExecution", (_event, frm) => {
        if (frm.doctype === "Tongjianyun Weekly Meal Service") return render(frm);
    });
})();
