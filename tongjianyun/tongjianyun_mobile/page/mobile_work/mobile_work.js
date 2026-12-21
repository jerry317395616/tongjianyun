(() => {
  const route = "mobile-work";
  frappe.pages[route].on_page_load = (wrapper) => {
    const page = frappe.ui.make_app_page({ parent: wrapper, title: "移动作业中心", single_column: true });
    const frame = document.createElement("iframe");
    frame.title = "移动作业中心";
    frame.style =
      "display:block;width:100%;height:calc(100dvh - 90px);min-height:460px;border:none;border-radius:16px";
    frame.allow = "camera 'self'; geolocation 'self'";
    page.main.empty().append(frame);
    page.set_secondary_action("独立窗口", () => window.open(frame.src, "_blank", "noopener"));
    wrapper.workShow = () => {
      const { company = "", canteen = "" } = frappe.route_options || {};
      frappe.route_options = null;
      frame.src = "/mobile_work?" + new URLSearchParams({ company, canteen });
    };
    frappe.router.on("change", () => {
      if (frappe.get_route()[0] !== route) frame.src = "about:blank";
    });
  };
  frappe.pages[route].on_page_show = (w) => w.workShow();
})();
