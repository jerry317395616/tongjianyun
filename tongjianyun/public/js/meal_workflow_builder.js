/* Show the business diagram on its existing builder route, with the native editor one click away. */
(() => {
    const definition = "本周供餐";
    const name = "workflow-builder";
    const pageConfig = frappe.pages[name];
    const nativeShow = pageConfig.on_page_show;
    const routeIs = (native = false) => {
        const route = frappe.get_route();
        return route[0] === name && route[1] === definition && (native ? route[2] === "approvals" : !route[2]);
    };

    pageConfig.on_page_show = function(wrapper) {
        wrapper.tjyMapDispose?.();
        wrapper.tjyMapDispose = null;
        const page = wrapper.page;
        const section = wrapper.querySelector(".layout-main-section");
        if (!routeIs()) {
            const result = nativeShow.apply(this, arguments);
            if (routeIs(true)) {
                frappe.require("workflow_builder.bundle.js").then(() => {
                    if (routeIs(true)) page.add_button("返回业务流程图", () => frappe.set_route(name, definition));
                });
            }
            return result;
        }
        // The native editor owns global keyboard shortcuts while its Vue app is mounted.
        section.__vue_app__?.unmount();
        const host = document.createElement("div");
        section.replaceChildren(host);
        page.clear_actions();
        page.clear_menu();
        page.clear_custom_actions();
        page.clear_inner_toolbar();
        page.clear_indicator();
        page.set_title("本周供餐 · 业务流程图");
        host.style.setProperty("--tjy-map-height","max(320px, calc(100dvh - 180px))");
        host.textContent = "正在加载流程图…";
        return frappe.db.get_doc("Workflow", definition).then(async doc => {
            if (!routeIs() || !section.contains(host)) return;
            if (doc.document_type !== "Tongjianyun Weekly Meal Service") return nativeShow.call(this, wrapper);
            page.set_secondary_action("审批状态配置", () => frappe.set_route(name, definition, "approvals"));
            await frappe.require("/assets/tongjianyun/js/meal_flow_map.js");
            if (routeIs() && section.contains(host)) {
                wrapper.tjyMapDispose = await frappe.tjyMealMap.mount(host);
            }
        });
    };
})();
