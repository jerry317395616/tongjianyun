(()=>{
    const route="regional-foods";
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"区域食材库",single_column:true});
        wrapper.openFoodLibrary=async()=>{
            const host=document.createElement("section");
            host.className="tjy-rp tjy-foods";
            page.main.empty().append(host);
            await frappe.require(["/assets/tongjianyun/js/regional_foods.js?v=20261219.1.js",
                                  "/assets/tongjianyun/css/regional_foods.css?v=20261219.1.css"]);
            if(host.isConnected)return window.tjyFoodLibrary.mount(host,false,frappe.get_route()[1]||"");
        };
        frappe.router?.on("change",()=>{if(frappe.get_route()[0]!==route)page.main.empty();});
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.openFoodLibrary();
})();
