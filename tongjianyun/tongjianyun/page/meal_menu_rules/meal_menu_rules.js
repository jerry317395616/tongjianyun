frappe.pages["meal-menu-rules"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: __("配餐推荐规则"), single_column: true});
    let start;
    wrapper.menu_rules_start = async () => {
        await frappe.require(["/assets/tongjianyun/js/menu_rule_editor.js?v=20261211.2.js",
            "/assets/tongjianyun/css/menu_recommendations.css"]);
        start ||= frappe.tjyMenuRuleEditor(page.main);
        return start();
    };
};
frappe.pages["meal-menu-rules"].on_page_show = wrapper => wrapper.menu_rules_start();
