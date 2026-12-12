(() => {
    const name = "Weekly Recipe Nutrition Analysis";
    const esc = value => frappe.utils.escape_html(String(value ?? ""));
    const method = "tongjianyun.weekly_nutrition_api.";
    function reset(report) {
        report.__nutrition = {};
    }
    async function changeSource(report, field) {
        if (report._no_refresh || report.__changing_meal_source) return;
        reset(report);
        report.__changing_meal_source = true;
        try {
            if (report.get_filter_value(field)) {
                const others = ["week_name", "plan_batch", "week_start"].filter(key => key !== field && report.get_filter_value(key));
                if (others.length) await report.set_filter_value(Object.fromEntries(others.map(key => [key, ""])));
            }
        } finally { report.__changing_meal_source = false; }
        return report.refresh(true);
    }
    const selectedSource = report => {
        const week = report.get_filter_value("week_name"), batch = report.get_filter_value("plan_batch");
        if (week) return {week_name: week};
        if (batch) return {plan_batch: batch};
        if (report.get_filter_value("week_start")) return {week_start: report.get_filter_value("week_start")};
        const row = report.data?.[0];
        return row?.week_name ? {week_name: row.week_name} : row?.plan_batch ? {plan_batch: row.plan_batch} : {};
    };
    const active = (report, state) => report.__nutrition === state && frappe.get_route()[0] === "query-report" && frappe.get_route()[1] === name;
    async function calculateProfiles(report) {
        const source = selectedSource(report);
        if (!Object.keys(source).length) return frappe.msgprint(__("请先选择周食谱或生产计划批次。"));
        const state = report.__nutrition;
        const {message} = await frappe.call({method: method + "calculate_profiles", args: source, type: "GET", freeze: true});
        if (!active(report, state)) return;
        await frappe.require("/assets/tongjianyun/js/nutrition_profiles.js?v=estimates-1.js");
        if (active(report, state)) frappe.tjy_food_nutrition.week(message);
    }
    async function interpret(report) {
        const source = selectedSource(report);
        if (!Object.keys(source).length) return frappe.msgprint(__("请先选择周食谱。"));
        const state = report.__nutrition;
        const {message:data} = await frappe.call({method: method + "flow_preview", args:source, type:"POST", freeze:true});
        if (!active(report,state)) return;
        const dialog = new frappe.ui.Dialog({
            title: __("食谱与营养解读"), size:"large", fields:[{fieldtype:"HTML",fieldname:"evidence"}],
        });
        const host = dialog.fields_dict.evidence.$wrapper;
        host.html(`<div class="ts-preview"><h4>${esc(data.week)} · ${esc(data.period)}</h4>
            <div class="ts-facts">${Object.entries(data.facts).map(([k,v])=>`<span>${esc(k)} <b>${esc(v)}</b></span>`).join("")}</div>
            <p>${esc(data.note)}</p>
            <details><summary>查看园内核对明细</summary><ul>${data.lines.map(x=>`<li>${esc(x)}</li>`).join("")}</ul></details>
            <div role="status" class="ts-output"></div></div>`);
        const output = host.find(".ts-output");
        output.text(data.available ? "点击生成后，仅将统计期间和汇总数字交给 DeepSeek。结果供复核，不改变食谱。" :
            "当前仅提供本地核对，请联系管理员确认 Flow 和岗位授权。");
        let closed=false, busy=false;
        dialog.onhide=()=>{closed=true;};
        const live=()=>!closed && active(report,state);
        if (data.available) dialog.set_primary_action(__("生成解读"),async()=>{
            if (busy || !live()) return;
            busy=true;
            dialog.disable_primary_action();
            output.text("园务助手正在生成解读…");
            try {
                const result=await frappe.tjySuite.explain(data.canteen,data,live);
                if(live()) output.text(result.status==="Completed" ? result.text :
                    result.message || "暂未完成，请稍后重试。");
            } catch {
                if(live()) output.text("未完成解读。请核对周次和当前权限后重试。");
            } finally {
                busy=false;
                if(live())dialog.enable_primary_action();
            }
        });
        dialog.show();
    }
    function printCurrent(report) {
        const area=report.$report_message.find(".tjy-inline-sheet")[0];
        if (!area || !area.textContent.trim()) return frappe.msgprint(__("请先选择有带量数据的周食谱。"));
        const popup=window.open("","_blank");
        if(!popup) return frappe.msgprint(__("请允许浏览器打开打印窗口。"));
        popup.opener=null;
        popup.document.title="食谱与营养";
        const style=popup.document.createElement("style");
        style.textContent="body{font:13px sans-serif} table{border-collapse:collapse;width:100%} th,td{padding:5px;border:1px solid #aaa;text-align:right}td:first-child{text-align:left}tr{break-inside:avoid}";
        popup.document.head.append(style);
        popup.document.body.append(area.cloneNode(true));
        popup.print();
    }
    frappe.query_reports[name] = {
        filters: [
            {fieldname: "week_start", label: __("周开始日期"), fieldtype: "Date", on_change: report => changeSource(report, "week_start")},
            {fieldname: "week_name", label: __("周食谱"), fieldtype: "Link", options: "Meal Planning Week", on_change: report => changeSource(report, "week_name")},
            {fieldname: "plan_batch", label: __("生产计划批次"), fieldtype: "Data", on_change: report => changeSource(report, "plan_batch")},
        ],
        async onload(report) {
            report.page.set_title(__("食谱分析"));
            report.page.add_inner_button(__("周食谱表"), () => frappe.set_route("query-report", "Tongjianyun Weekly Menu", selectedSource(report)));
            report.page.add_inner_button(__("营养档案明细"), () => calculateProfiles(report));
            const features = frappe.boot?.tjy_nutrition || {};
            if (features.flow) {
                report.page.add_inner_button(__("园务助手解读"), () => interpret(report));
            }
            if(frappe.model?.can_export("Meal Planning Week")){
                report.page.add_inner_button(__("导出分析"),()=>report.export_report());
            }
            if(frappe.model?.can_print?.("Meal Planning Week")){
                report.page.add_inner_button(__("打印分析"),()=>printCurrent(report));
            }
            if (!report.__nutritionRouteHandler) {
                report.__nutritionRouteHandler = () => {
                    if (frappe.get_route()[0] !== "query-report" || frappe.get_route()[1] !== name) reset(report);
                };
                frappe.router.on("change", report.__nutritionRouteHandler);
                window.addEventListener("pagehide", () => reset(report));
            }
            if (Object.keys(selectedSource(report)).length) return;
            const rows = await frappe.db.get_list("Meal Planning Week", {fields:["name"],filters:{docstatus:["<",2]},order_by:"week_start desc, modified desc",limit:1});
            if (rows[0]?.name && !Object.keys(selectedSource(report)).length) await report.set_filter_value("week_name", rows[0].name);
        },
        after_refresh(report) {
            reset(report);
            report.$report.hide();
        },
        formatter(value, row, column, data, defaultFormatter) { return esc(value); },
    };
})();
