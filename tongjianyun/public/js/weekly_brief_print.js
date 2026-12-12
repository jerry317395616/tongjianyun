/* Local A4 print view. Only the permitted weekly counts and explicit display text are copied. */
(() => {
	"use strict";
	const labels = ["周食谱", "周任务", "申请", "订单", "配送", "验收", "厨房日结", "留样"];
	const display = {申请: "采购申请", 订单: "采购订单"};
	const css = `
		@page { size: A4 portrait; margin: 14mm 16mm; }
		* { box-sizing:border-box; }
		body { margin:0; color:#172d26; background:white; font:11pt/1.55 "PingFang SC","Microsoft YaHei","Noto Sans CJK SC",sans-serif;
			font-variant-numeric:tabular-nums; overflow-wrap:anywhere; print-color-adjust:exact; -webkit-print-color-adjust:exact; }
		header { border-top:1.3mm solid #235b47; padding:5mm 0; break-inside:avoid; }
		header p { font-size:11pt; color:#285843; font-weight:600; }
		h1,h2,p { margin:0; }
		h1 { font-size:22pt; line-height:1.4; margin:1mm 0; }
		h2 { font-size:13pt; break-after:avoid; }
		section { margin-top:4mm; }
		.line { display:flex; justify-content:space-between; align-items:baseline; gap:4mm; flex-wrap:wrap; }
		.period,.caption { color:#495c53; font-size:10pt; }
		.caption { margin:2mm 0 0; }
		table { width:100%; border-spacing:0; table-layout:fixed; margin:2mm 0; }
		thead { display:table-header-group; }
		tr { break-inside:avoid; }
		th,td { font-size:10.5pt; text-align:right; padding:2.2mm 2.5mm; border-bottom:.25mm solid #c8d5cf; }
		thead th { color:#204a39; background:#eaf3ee; border-top:.3mm solid #90ae9f; }
		th:first-child { text-align:left; width:25%; }
		th:last-child { width:37%; }
		.share { display:flex; gap:2mm; align-items:center; justify-content:flex-end; }
		.share svg { width:33mm; height:2.4mm; }
		.share span { min-width:15mm; }
		.note,.advice { white-space:pre-wrap; orphans:2; widows:2; }
		.note { margin:2mm 0; color:#43564c; font-size:10pt; }
		.advice { margin-top:2mm; line-height:1.65; }
		.review { padding-top:4mm; margin-top:5mm; border-top:.4mm solid #90ae9f; }
		.empty { margin:3mm 0; padding:5mm; border:.3mm solid #c8d5cf; }
	`;

	function weekly(doc, report, text, site) {
		// All variable content is written through textContent, including multiline AI output.
		function add(parent, tag, value, cls) {
			const el = doc.createElement(tag);
			if (value != null) el.textContent = String(value);
			if (cls) el.className = cls;
			parent.appendChild(el);
			return el;
		}
		function share(cell, total, submitted) {
			if (!total || submitted == null || submitted > total) {
				cell.textContent = "—";
				return;
			}
			const ratio = submitted / total, wrap = add(cell, "div", null, "share");
			const ns = "http://www.w3.org/2000/svg";
			const chart = doc.createElementNS(ns, "svg");
			chart.setAttribute("viewBox", "0 0 100 6");
			chart.setAttribute("aria-hidden", "true");
			for (const [width, color] of [[100, "#deebe3"], [100 * ratio, "#26664c"]]) {
				const rect = doc.createElementNS(ns, "rect");
				rect.setAttribute("width", String(width));
				rect.setAttribute("height", "6");
				rect.setAttribute("fill", color);
				chart.appendChild(rect);
			}
			wrap.appendChild(chart);
			add(wrap, "span", ratio.toLocaleString("zh-CN", {style:"percent", maximumFractionDigits:1}));
		}
		doc.documentElement.lang = "zh-CN";
		doc.title = "膳食工作周报";
		add(doc.head, "style", css);
		const head = add(doc.body, "header");
		if (site) add(head, "p", site);
		const top = add(head, "div", null, "line");
		add(top, "h1", "膳食工作周报");
		add(top, "span", report.period, "period");

		const count = n => Number.isSafeInteger(n) && n >= 0 ? n : null;
		const facts = report.facts || {};
		const rows = labels.map(label => ({label: display[label] || label,
			total: count(facts[label + "可见记录"]), submitted: count(facts[label + "已提交"])}))
			.filter(row => row.total != null);
		const summary = add(doc.body, "section");
		const heading = add(summary, "div", null, "line");
		add(heading, "h2", "本周关联单据");
		if (rows.length) {
			const total = rows.reduce((sum, row) => sum + row.total, 0);
			add(heading, "span", "可见 " + rows.length + " 类，共 " + total.toLocaleString("zh-CN") + " 份", "caption");
			const table = add(summary, "table");
			const columns = add(add(table, "thead"), "tr");
			for (const title of ["业务环节", "可见记录", "已提交", "已提交占比"]) add(columns, "th", title).scope = "col";
			const body = add(table, "tbody");
			for (const row of rows) {
				const tr = add(body, "tr");
				add(tr, "th", row.label).scope = "row";
				add(tr, "td", row.total.toLocaleString("zh-CN"));
				add(tr, "td", row.submitted?.toLocaleString("zh-CN") ?? "—");
				share(add(tr, "td"), row.total, row.submitted);
			}
			add(summary, "p", "占比按各环节已提交单据数除以可见记录数计算。— 表示未提供数据或无法计算。", "caption");
		} else {
			add(summary, "p", "本周暂无可显示的单据汇总，请核对周次与查看权限。", "empty");
		}
		if (report.note) add(summary, "p", report.note, "note");
		if (typeof text === "string" && text.trim()) {
			const review = add(doc.body, "section", null, "review");
			const line = add(review, "div", null, "line");
			add(line, "h2", "园务助手建议");
			add(line, "span", "AI 生成，请结合原单核实", "caption");
			add(review, "p", text.trim(), "advice");
		}
	}

	let printing = false;
	frappe.tjyPrintWeeklyBrief = async ({report, text, site}) => {
		if (printing) return false;
		printing = true;
		const frame = document.createElement("iframe");
		frame.title = "膳食工作周报打印";
		frame.setAttribute("aria-hidden", "true");
		frame.style.cssText = "position:fixed;left:-300mm;top:0;width:210mm;height:297mm;border:0;pointer-events:none";
		let timer;
		const cleanup = () => {
			clearTimeout(timer);
			frame.remove();
		};
		try {
			document.body.appendChild(frame);
			const doc = frame.contentDocument, win = frame.contentWindow;
			weekly(doc, report, text, site);
			await doc.fonts?.ready;
			await new Promise(resolve => requestAnimationFrame(resolve));
			win.addEventListener("afterprint", cleanup, {once:true});
			// Some mobile browsers omit afterprint when the user cancels.
			timer = setTimeout(cleanup, 120000);
			win.focus();
			win.print();
			return true;
		} catch {
			cleanup();
			frappe.msgprint("未能打开打印窗口，请检查浏览器的打印设置后重试。");
			return false;
		} finally {
			printing = false;
		}
	};
})();
