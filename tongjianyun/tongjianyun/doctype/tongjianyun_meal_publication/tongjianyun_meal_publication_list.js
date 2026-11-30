(() => {
	const type = "Tongjianyun Meal Publication";
	const settings = frappe.listview_settings[type] ||= {};
	const previous = settings.refresh;
	settings.refresh = function(list) {
		previous?.call(this,list);
		const serial = list._pubRequest = (list._pubRequest || 0) + 1;
		frappe.call({method:"tongjianyun.canteen_ops.family_menu.upcoming_publications",type:"GET"}).then(({message}) => {
			if (serial !== list._pubRequest) return;
			const container = list.page.main;
			container.find(".tmp-upcoming").remove();
			if (!message?.length) return;
			const panel = $("<section>",{class:"tmp-upcoming", "aria-label":"本周与下周公示"}).prependTo(container);
			$("<h3>",{text:"本周与下周公示"}).appendTo(panel);
			for (const row of message) {
				const line = $("<div>",{class:"tmp-upcoming-row"}).appendTo(panel);
				$("<strong>",{text:row.period_label}).appendTo(line);
				$("<span>",{text:row.company+" · "+row.week_start+" 当周"}).appendTo(line);
				const open = () => row.name ? frappe.set_route("Form",type,row.name) :
					frappe.new_doc(type,{company:row.company,canteen:row.canteen,week_start:row.week_start,meal_week:row.meal_week});
				$("<button>",{type:"button",class:"btn btn-default btn-sm",text:row.docstatus === 1 ? "查看公示" : row.name ? "继续编辑" : "去公示"}).on("click",open).appendTo(line);
				if (row.docstatus === 1 && row.public_key) {
					$("<button>",{type:"button",class:"btn btn-default btn-sm",text:"复制家长链接"})
						.on("click",()=>frappe.utils.copy_to_clipboard(location.origin+"/meal_family?key="+encodeURIComponent(row.public_key))).appendTo(line);
				}
			}
			frappe.require("/assets/tongjianyun/css/meal_publication.css");
		});
	};
})();
