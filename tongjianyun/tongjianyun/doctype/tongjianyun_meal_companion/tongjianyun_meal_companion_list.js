(() => {
	const type="Tongjianyun Meal Companion", settings=frappe.listview_settings[type] ||= {};
	settings.add_fields=[...new Set([...(settings.add_fields||[]),"meal_date","companion","evaluation","docstatus"])];
	const original=settings.refresh;
	function shortcut(group,list,name,field,value,symbol) {
		const filters=list.filter_area.get().filter(f=>f[0]===type && f[1]===field);
		const active=filters.length===1 && filters[0][2]==="=" && filters[0][3]===value;
		const locked=filters.length>1 || filters.some(f=>f[2]!=="=" || f[4]);
		const btn=$("<button>",{type:"button",class:"tc-filter","aria-pressed":String(active)}).prop("disabled",locked)
			.append(frappe.utils.icon(symbol,"sm"),document.createTextNode(name)).appendTo(group);
		if (locked) btn.attr("title","请在筛选与排序中调整已有条件");
		btn.on("click",async ()=>{
			if(list._compFiltering) return;
			list._compFiltering=true;
			try {
				if(filters.length) await list.filter_area.remove(field);
				if(!active) await list.filter_area.add([[type,field,"=",value]],false);
				list.start=0;
				await list.refresh();
			} finally {list._compFiltering=false;}
		});
	}
	settings.refresh=function(list) {
		original?.call(this,list);
		frappe.require("/assets/tongjianyun/css/meal_companion.css");
		const main=list.page.main.addClass("tc-list-page");
		let hero=main.children(".tc-list-hero");
		if(!hero.length) hero=$("<section>",{class:"tc-hero tc-list-hero","aria-label":"陪餐记录概览"}).prependTo(main);
		hero.empty();
		const body=$("<div>",{class:"tc-hero-body"}).appendTo(hero);
		$("<h2>").text("陪餐登记与评价").appendTo(body);
		$("<p>").text("按餐查看谁参加了陪餐、现场评价如何，以及哪些问题需要跟进。").appendTo(body);
		const bar=$("<div>",{class:"tc-filters",role:"group","aria-label":"陪餐记录快捷筛选"}).appendTo(body);
		shortcut(bar,list,"今天","meal_date",frappe.datetime.get_today(),"calendar-days");
		shortcut(bar,list,"我的记录","companion",frappe.session.user,"user");
		shortcut(bar,list,"需改进","evaluation","需改进","pencil");
		shortcut(bar,list,"食品安全问题","evaluation","发现食品安全问题","triangle-alert");
		const records=new Map((list.data||[]).map(row=>[row.name,row]));
		list.$result.find(".list-row").each((_,row)=>{
			const doc=records.get(row.querySelector(".list-subject a[data-name]")?.dataset.name);
			const cell=row.querySelector('[data-fieldname="evaluation"] .filterable');
			if(cell && doc?.evaluation) {
				cell.classList.add("tc-rating");
				cell.dataset.tone=({"满意":"good","需改进":"improve","发现食品安全问题":"risk"})[doc.evaluation] || "neutral";
			}
		});
	};
})();
