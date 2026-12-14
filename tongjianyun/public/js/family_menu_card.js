/* Shared by the Desk preview and the family web page. No Desk dependencies. */
(() => {
	"use strict";
	if (window.tjyFamilyMenu) return;
	const meals = ["早餐", "早点", "午餐", "午点", "晚餐"];
	const icons = {
		"早餐": '<path d="M3 17h18M5 20h14M6 14a6 6 0 0 1 12 0M12 2v3M3 8l2 1M19 9l2-1"/>',
		"早点": '<path d="M12 7c-3-2-8-2-8 4 0 5 3 10 6 9 1-.5 2-.5 3 0 3 1 7-4 7-9 0-5-5-6-8-4ZM12 7c0-3 1-5 4-5"/>',
		"午餐": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2"/>',
		"午点": '<path d="M4 9h13v6a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5ZM17 10h2a3 3 0 0 1 0 6h-2M7 3v2m5-2v2"/>',
		"晚餐": '<path d="M20 15a8.5 8.5 0 0 1-11-11A9 9 0 1 0 20 15Z"/>',
		"说明": '<path d="M4 20c0-11 3-16 16-16 0 12-5 15-13 13m-3 3L15 9"/>'
	};
	function element(tag, cls, value) {
		const item = document.createElement(tag);
		if (cls) item.className = cls;
		if (value !== undefined) item.textContent = value;
		return item;
	}
	function icon(name) {
		const item = element("span", "tfm-icon");
		item.setAttribute("aria-hidden", "true");
		item.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' + (icons[name] || icons["说明"]) + "</svg>";
		return item;
	}
	function asDate(iso) { return new Date(iso + "T12:00:00"); }
	function monthDay(iso) {
		const date = asDate(iso);
		return (date.getMonth() + 1) + "月" + date.getDate() + "日";
	}
	function weekday(iso) { return "日一二三四五六"[asDate(iso).getDay()]; }
	function weekTable(dates, lines) {
		const scroll = element("div","tfm-week");
		const table = element("table"), head = table.createTHead().insertRow();
		head.append(element("th","","餐次"));
		for(const day of dates)head.append(element("th","","周"+weekday(day)+" "+monthDay(day)));
		const tbody=table.createTBody();
		for(const slot of new Set([...meals,...lines.map(r=>r.slot)])){
			if(!lines.some(r=>r.slot===slot))continue;
			const row=tbody.insertRow();
			row.append(element("th","",slot));
			for(const day of dates){
				const group=lines.filter(r=>r.slot===slot&&r.date===day);
				const label=group.map(r=>r.stopped?"本餐停供":r.menu).filter(Boolean).join("、")||"—";
				row.append(element("td",group.some(r=>r.changed)?"tfm-revised":"",label));
			}
		}
		scroll.append(table);
		return scroll;
	}
	function illustrated(label) {
		const groups=[[/馒头|饺|包子|花卷|包$/,0],[/粥|羹|汤/,2],[/米饭|饭$/,1],[/面条|面$|粉$/,3],
			[/红薯|紫薯|地瓜/,7],[/鱼|虾/,6],[/奶|饮品/,9],[/鸡蛋|鸭蛋|蒸蛋|蛋$/,11],
			[/饼|酥|点心|吐司|面包/,10],[/水果|苹果|梨$|橙|香蕉|桃$|瓜$|葡萄/,8],[/肉|鸡|鸭|牛|猪/,4]];
		const index=groups.find(([pattern])=>pattern.test(label))?.[1] ?? 5;
		const picture=element("span","tfm-illustrated");
		picture.style.backgroundPosition=(index%4)/3*100+"% "+Math.floor(index/4)*50+"%";
		picture.setAttribute("aria-hidden","true");
		picture.title=label+" · 分类示意图";
		return picture;
	}
	function nutrition(data, day) {
		const section=element("section","tfm-nutrition");
		const metrics=data.extras?.daily?.[day]||[];
		if(metrics.length){
			section.append(element("b","","当日人均计划营养"));
			const row=element("div","tfm-metrics");
			for(const m of metrics){
				const cell=element("div");
				cell.append(element("small","",m.title+(m.estimated?" · 含估算":"")),element("strong","",m.value+" "+m.unit));
				row.append(cell);
			}
			section.append(row,element("small","","根据公示食谱计算，仅展示资料完整的指标。"));
		}
		const allergy=data.extras?.allergens?.[day]||[];
		section.append(element("p","tfm-alert",allergy.length?"已标注过敏原 · "+allergy.join("、")+"。其他过敏原请向园方核实。":"过敏原资料待核实，请向园方确认。"));
		const hints=(data.extras?.ingredients?.[day]||[]).filter(x=>!allergy.includes(x));
		if(hints.length)section.append(element("small","","配方食材提示（待核实）　"+hints.join("、")+"。仅列部分食材，不能代替过敏原确认。"));
		return section;
	}
	function history(entries) {
		const box=element("details","tfm-info");
		box.append(element("summary","","食谱调整记录（"+entries.length+"）"));
		for(const item of [...entries].reverse()){
			const block=element("div","tfm-history");
			block.append(element("strong","","第 "+item.version+" 版 · "+item.at),element("p","",item.notice));
			for(const change of item.changes)block.append(element("p","",change.day+" "+change.slot+"　"+change.before+" → "+change.after));
			box.append(block);
		}
		return box;
	}
	function render(root, data, selected) {
		const detailsOpen = root.querySelector("details")?.open || false;
		const lines = (data.meals || []).filter(row => /^\d{4}-\d\d-\d\d$/.test(row.date));
		const dates = [...new Set(lines.map(row => row.date))].sort();
		const first = data.start || dates[0];
		const last = dates[dates.length - 1];
		const feed = element("article", "tfm-card");
		const hero = element("header", "tfm-hero");
		hero.append(element("span", "", data.company || "园所"), element("h2", "", data.today>=first && data.today<=last?"本周食谱":"每周食谱"));
		if (first) hero.append(element("span", "tfm-period", first.slice(0,4) + "年" + monthDay(first) + (last && last !== first ? "—" + monthDay(last) : "")));
		feed.append(hero);
		const body = element("div", "tfm-body");
		feed.append(body);
		if (data.change_notice) body.append(element("p", "tfm-notice", "食谱变更 · " + data.change_notice));
		if (dates.length) {
			const nav = element("nav", "tfm-days");
			nav.setAttribute("aria-label", "选择供餐日期");
			const modes=element("div","tfm-modes"), dayMode=element("button","",dates.includes(data.today)?"今日食谱":"每日食谱"),
				weekMode=element("button","","整周食谱"), table=weekTable(dates,lines);
			dayMode.type=weekMode.type="button";
			modes.append(dayMode,weekMode);
			const title = element("h3", "tfm-date");
			const dayBox = element("div","tfm-daybox"), facts=element("div");
			const items = element("div", "tfm-meals");
			const pick = date => {
				root.dataset.day = date;
				for (const btn of nav.children) btn.setAttribute("aria-pressed", String(btn.dataset.date === date));
				title.textContent = monthDay(date) + " · 星期" + weekday(date);
				items.replaceChildren();
				facts.replaceChildren(nutrition(data,date));
				const today = lines.filter(row => row.date === date);
				for (const slot of [...new Set([...meals, ...today.map(row => row.slot)])]) {
					const group = today.filter(row => row.slot === slot);
					if (!group.length) continue;
					const row = element("div","tfm-meal");
					row.dataset.slot = slot;
					const food = element("div", "tfm-food");
					const stopped = group.every(r => r.stopped);
					food.append(element("span", stopped ? "tfm-stopped" : "", stopped ? "本餐停供" : group.filter(r => !r.stopped).map(r => r.menu).filter(Boolean).join("、") || "暂无菜品"));
					const images=Object.entries(data.extras?.images?.[date+"|"+slot]||{});
					if(!stopped&&images.length){
						const strip=element("div","tfm-pics");
						for(const [label,path] of images){
							if(!path){strip.append(illustrated(label));continue;}
							const img=element("img");
							img.alt=label+"示意图";img.loading="lazy";img.referrerPolicy="no-referrer";
							img.onerror=()=>img.replaceWith(illustrated(label));
							img.src=path;strip.append(img);
						}
						strip.append(element("small","",images.some(([,p])=>!p)?"分类示意图":"菜品示意图"));
						food.append(strip);
					}
					if (group.some(r => r.changed)) food.append(element("small","tfm-changed","已调整"));
					row.append(icon(slot), element("b", "", slot), food);
					items.append(row);
				}
			};
			for (const date of dates) {
				const btn = element("button");
				btn.type = "button"; btn.dataset.date = date;
				btn.setAttribute("aria-label", monthDay(date) + " 星期" + weekday(date));
				btn.append(element("span", "", "周" + weekday(date)), element("strong", "", String(asDate(date).getDate())));
				btn.onclick = () => pick(date);
				nav.append(btn);
			}
			dayBox.append(nav,title,items,facts);
			body.append(modes,dayBox,table);
			const change=whole=>{
				dayBox.hidden=whole;table.hidden=!whole;
				weekMode.setAttribute("aria-pressed",String(whole));dayMode.setAttribute("aria-pressed",String(!whole));
			};
			weekMode.onclick=()=>change(true);
			dayMode.onclick=()=>{change(false);if(dates.includes(data.today))pick(data.today);};
			change(false);
			const preferred = selected || root.dataset.day;
			pick(dates.includes(preferred) ? preferred : dates.includes(data.today) ? data.today : dates[0]);
		} else {
			body.append(element("p", "tfm-empty", data.empty || "暂无可展示的餐次"));
		}
		const info = element("details", "tfm-info");
		info.open = detailsOpen;
		const summary = element("summary", "", "供餐说明");
		summary.prepend(icon("说明"));
		const contents = element("dl");
		for (const [label, value] of [["供餐单位", data.operator], ["食材来源", data.origins], ["食品添加剂采购及使用说明",data.additives]]) {
			contents.append(element("dt", "", label), element("dd", "", value || "待填写"));
		}
		info.append(summary, contents);
		body.append(info);
		if(data.history?.length)body.append(history(data.history));
		root.replaceChildren(feed);
	}
	window.tjyFamilyMenu = {render};
})();
