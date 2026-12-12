/* The operations center owns the date, dialog and navigation. No client-side queries. */
(() => {
	"use strict";
	const periods = {day: "日", week: "周", month: "月", term: "学期"};
	const numbers = new Intl.NumberFormat("zh-CN", {maximumFractionDigits: 2});
	const value = n => Number.isFinite(n) ? numbers.format(n) : "—";
	const single = (m, esc) => `<div><span>${esc(m.label)}</span><b>${value(m.value)}${m.unit && m.value != null ?
		`<small>${esc(m.unit)}</small>` : ""}</b></div>`;

	function chart(data, esc) {
		const points = data.trend;
		if (!points.some(p => p.actual != null || p.planned != null)) return "";
		const external = data.external;
		const maximum = Math.max(1, ...points.flatMap(p => [p.actual || 0, p.planned || 0]));
		const description = p => `${p.label}　${external ? "接收 " : "实供 "}${value(p.actual)}` +
			(external ? "" : "　计划 " + value(p.planned)) + (p.pending ? "　待核 " + p.pending : "");
		const bar = (n, cls) => n == null ? "" :
			`<i class="${cls}" style="height:${Math.max(0, 100 * n / maximum)}%"></i>`;
		const selected = data.period === "term" ? data.date?.slice(0, 7) : data.date?.slice(5);
		const match = points.findIndex(p => p.label === selected && (p.actual != null || p.pending));
		const active = match >= 0 ? match : points.reduce((previous, p, i) => p.actual != null ? i : previous, 0);
		return `<div class="dr-chart">
			<div class="dr-line"><strong aria-live="polite" data-dr-tip>${esc(description(points[active]))}</strong>
				<div class="dr-legend">${external ? "" : '<span>计划</span>'}<span>${external ? "接收份数" : "实际人次"}</span></div></div>
			<div class="dr-series" tabindex="0" role="group" aria-label="逐项查看供餐数据">
				${points.map((p, i) => `<button type="button" data-dr-point="${i}" aria-pressed="${i === active}"
					title="${esc(description(p))}" aria-label="${esc(description(p))}">
					<span class="dr-pair">${bar(p.planned, "dr-plan")}${bar(p.actual, "dr-actual")}
					${p.actual == null ? '<em>—</em>' : p.actual === 0 ? '<em>0</em>' : ""}</span>
					<small>${esc(points.length > 12 ? p.label.slice(-2) : p.label)}</small></button>`).join("")}
			</div></div>`;
	}

	function render({body, data, refresh, act, esc, close, askAI}) {
		const actions = [];
		const button = (action, label, extra = "") => {
			const id = actions.push(action) - 1;
			return `<button type="button" class="oc-btn ${extra}" data-dr-action="${id}">${esc(label)}</button>`;
		};
		const links = sources => sources.map(s => button(() => {close(); return act(s);}, s.label)).join("");
		const range = data.start === data.end ? data.start : data.start + " 至 " + data.end;
		const info = data.notice ? "" : `<div class="dr-line"><strong>${esc(range)}</strong>
			<span class="oc-muted">仅含本食堂可见记录，— 表示依据不足</span></div>`;
		function section(s) {
			const main = s.id === "service", known = s.metrics.filter(m => m.value != null);
			const title = `<div class="dr-line"><h4>${esc(s.title)}</h4>${!known.length ? '<span class="oc-tag is-warn">暂无可核数据</span>' :
				known.length !== s.metrics.length ? '<span class="oc-tag is-warn">部分数据缺失</span>' : ""}</div>`;
			const topics = {kitchen: "当日供餐", school: "当日园务", menu: "当周食谱", buy: "当周采购",
				stock: "当日备料", safety: "当日食安", delivery: "近30天配送", accounts: "当月对账"};
			const assistant = s.topic && known.length && askAI && !(data.external && ["service", "menu"].includes(s.id))
				? button(() => {close(); return askAI(s.topic);}, "问助手 · " + topics[s.topic], "is-picked") : "";
			const more = s.metrics.slice(main ? 3 : 4);
			const lead = s.metrics.slice(0, main ? 3 : 4);
			return `<section class="oc-card dr-panel ${main ? "dr-service" : ""}">${title}
				${lead.length ? `<div class="dr-values">${lead.map(m => single(m, esc)).join("")}</div>` : ""}
				${main ? chart(data, esc) : ""}
				${more.length ? `<div class="dr-rest">${more.map(m => `<span>${esc(m.label)} <b>${value(m.value)}</b>
					${m.unit && m.value != null ? esc(m.unit) : ""}</span>`).join("")}</div>` : ""}
				<p class="oc-muted">${esc(s.note)}</p>
				<div class="dr-links">${links(s.actions.slice(0, 3))}${assistant}</div>
				${s.actions.length > 3 ? `<details><summary>更多业务依据（${s.actions.length-3}）</summary>
					<div class="dr-links">${links(s.actions.slice(3))}</div></details>` : ""}</section>`;
		}
		const sections = data.sections;
		body.innerHTML = `<div class="dr-root">
			<div class="dr-line"><nav class="oc-tabs" aria-label="分析周期">${Object.entries(periods).map(([period, label]) =>
				button(() => refresh({period}), label, data.period === period ? "is-picked" : "")).join("")}</nav>
				${links(data.sources)}</div>
			${info}${data.notice ? `<div class="oc-card">${esc(data.notice)}</div>` : ""}
			<div class="dr-sections">${sections.map(section).join("")}</div></div>`;
		const root = body.querySelector(".dr-root");
		const chartArea = root.querySelector(".dr-series");
		const active = root.querySelector('[data-dr-point][aria-pressed="true"]');
		let source;
		if (chartArea && active) {
			chartArea.scrollLeft += active.getBoundingClientRect().left - chartArea.getBoundingClientRect().left -
				(chartArea.clientWidth - active.offsetWidth) / 2;
			if (data.trend.some(p => p.source)) {
				source = document.createElement("button");
				source.type = "button";
				source.className = "oc-btn";
				source.textContent = "查看所选日执行单";
				source.hidden = !data.trend[Number(active.dataset.drPoint)].source;
				chartArea.after(source);
				source.onclick = () => {
					const node = root.querySelector('[data-dr-point][aria-pressed="true"]');
					const name = data.trend[Number(node.dataset.drPoint)].source;
					if (name) {close(); return act({kind:"form", doctype:"Meal Kitchen Day", name});}
				};
			}
		}
		const highlight = target => {
			const point = target.closest("[data-dr-point]");
			if (!point) return;
			if (source) source.hidden = !data.trend[Number(point.dataset.drPoint)].source;
			root.querySelector("[data-dr-tip]").textContent = point.title;
			root.querySelector('[data-dr-point][aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
			point.setAttribute("aria-pressed", "true");
		};
		root.addEventListener("focusin", e => highlight(e.target));
		root.addEventListener("click", e => {
			const trigger = e.target.closest("[data-dr-action]");
			if (trigger) return actions[Number(trigger.dataset.drAction)]();
			highlight(e.target);
		});
	}
	frappe.tjyDirectorBoard = {render};
})();
