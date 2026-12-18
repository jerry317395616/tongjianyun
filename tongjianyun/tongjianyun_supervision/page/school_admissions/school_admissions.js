(()=>{
    const route="school-admissions";
    frappe.pages[route].on_page_load=wrapper=>{
        const page=frappe.ui.make_app_page({parent:wrapper,title:"本校供应商准入",single_column:true});
        frappe.router?.on("change",()=>{if(!frappe.get_route().includes(route))page.main.empty();});
        wrapper.openAdmissions=async()=>{
            const host=document.createElement("section");
            host.className="tjy-rates";
            page.main.empty().append(host);
            await frappe.require(["/assets/tongjianyun/js/admissions.js?v=20261218.1.js","/assets/tongjianyun/css/supply_rates.css?v=20261218.1.css"]);
            if(host.isConnected)return window.tjyAdmissions.mount(host,"school");
        };
    };
    frappe.pages[route].on_page_show=wrapper=>wrapper.openAdmissions();
})();
