(()=>{
    const route="school-supply-rates";
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"本校供货价",single_column:true});
        frappe.router?.on("change",()=>{if(!frappe.get_route().includes(route))page.main.empty();});
        wrapper.openRates=async()=>{
            const host=document.createElement("section");
            host.className="tjy-rates";
            page.main.empty().append(host);
            await frappe.require(["/assets/tongjianyun/js/supply_rates.js?v=20261218.1.js","/assets/tongjianyun/css/supply_rates.css?v=20261218.1.css"]);
            if(host.isConnected)return window.tjyRates.mount(host,"buyer");
        };
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.openRates();
})();
