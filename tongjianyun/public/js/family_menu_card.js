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
	function render(root, data, selected) {
		const detailsOpen = root.querySelector("details")?.open || false;
		const lines = (data.meals || []).filter(row => /^\d{4}-\d\d-\d\d$/.test(row.date));
		const dates = [...new Set(lines.map(row => row.date))].sort();
		const first = data.start || dates[0];
		const last = dates[dates.length - 1];
		const feed = element("article", "tfm-card");
		const hero = element("header", "tfm-hero");
		hero.append(element("span", "", data.company || "园所"), element("h2", "", "本周食谱"));
		if (first) hero.append(element("span", "tfm-period", first.slice(0,4) + "年" + monthDay(first) + (last && last !== first ? "—" + monthDay(last) : "")));
		feed.append(hero);
		const body = element("div", "tfm-body");
		feed.append(body);
		if (data.change_notice) body.append(element("p", "tfm-notice", "食谱变更 · " + data.change_notice));
		if (dates.length) {
			const nav = element("nav", "tfm-days");
			nav.setAttribute("aria-label", "选择供餐日期");
			const title = element("h3", "tfm-date");
			const items = element("div", "tfm-meals");
			const pick = date => {
				root.dataset.day = date;
				for (const btn of nav.children) btn.setAttribute("aria-pressed", String(btn.dataset.date === date));
				title.textContent = monthDay(date) + " · 星期" + weekday(date);
				items.replaceChildren();
				const today = lines.filter(row => row.date === date);
				for (const slot of [...new Set([...meals, ...today.map(row => row.slot)])]) {
					const group = today.filter(row => row.slot === slot);
					if (!group.length) continue;
					const row = element("div","tfm-meal");
					row.dataset.slot = slot;
					const food = element("div", "tfm-food");
					const stopped = group.every(r => r.stopped);
					food.append(element("span", stopped ? "tfm-stopped" : "", stopped ? "本餐停供" : group.filter(r => !r.stopped).map(r => r.menu).filter(Boolean).join("、") || "暂无菜品"));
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
			body.append(nav, title, items);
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
		root.replaceChildren(feed);
	}
	window.tjyFamilyMenu = {render};
})();
