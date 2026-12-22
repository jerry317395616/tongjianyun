/* The workbench owns the dialog, date selector and navigation. */
(() => {
	"use strict";
	const tabs = {stock:"库存预测", buy:"采购补缺", ship:"分日配送", score:"供应商评价"};
	const metrics = {price:"报价合理性", quality:"质量", on_time:"准时", quantity:"数量", resolution:"异常处理"};
	const indicators = {...metrics, response:"报价响应率", acceptance:"按时接单率"};
	const views = new WeakMap();
	const fmt = new Intl.NumberFormat("zh-CN", {maximumFractionDigits:9});
	const qty = n => n == null ? "—" : fmt.format(n);
	const pct = n => n == null ? "—" : qty(n) + "%";
	const dateLabel = day => day.slice(5).replace("-", "/");
	const weekday = day => "周" + "日一二三四五六"[new Date(day + "T12:00:00").getDay()];
	const unit = u => u && typeof __ === "function" ? __(u) : u || "";
	const distinct = rows => new Set(rows.map(r => r.item_code)).size;

	function render({body, data, canteen, tab, call, refresh, act, esc, ask, close}) {
		const {days, rows, shortages, deliveries, suppliers, drafts, weights} = data;
		const previous = views.get(body);
		const state = {canteen, tab:previous?.canteen === canteen ? previous.tab : tab==="score"?"score":"stock",
			day:"", gaps:shortages.length > 0, search:"", busy:false};
		views.set(body, state);
		const root = document.createElement("section");
		root.className = "so-view";
		root.innerHTML = `<div class="oc-tabs" aria-label="供餐备料视图">${Object.entries(tabs).map(([key,label]) =>
			`<button type="button" class="oc-btn" data-so-tab="${key}">${label}</button>`).join("")}</div>
			<div class="so-content oc-list"></div><p class="so-feedback" role="status" hidden></p>`;
		body.replaceChildren(root);
		const content = root.querySelector(".so-content");
		const feedback = root.querySelector(".so-feedback");
		const live = () => body.isConnected && body.contains(root) && views.get(body) === state;
		const empty = text => `<p class="so-empty oc-muted">${esc(text)}</p>`;
		const button = (action, index, label, main=false) =>
			`<button type="button" class="oc-btn${main?" is-main":""}" data-so-action="${action}" data-index="${index}">${esc(label)}</button>`;
		const tag = (label, kind="") => `<span class="oc-tag ${kind}">${esc(label)}</span>`;
		const table = (title, labels, lines) => `<div class="oc-scroll so-table" tabindex="0" role="region" aria-label="${esc(title)}">
			<table><thead><tr>${labels.map(h=>`<th scope="col">${esc(h)}</th>`).join("")}</tr></thead><tbody>${lines}</tbody></table></div>`;
		const amount = (value, uom) => value == null ? "待核对" : `${qty(value)} ${esc(unit(uom))}`;
		const item = r => `<th scope="row">${esc(r.item_name || r.item_code)}${r.item_name && r.item_name !== r.item_code ?
			`<small>${esc(r.item_code)}</small>` : ""}</th>`;

		function forecast() {
			const requested = rows.filter(r=>r.requested > 0).length;
			const expected = rows.filter(r=>r.expected > 0).length;
			content.innerHTML = `<div class="oc-kpis"><div><span>7 天需用食材</span><b>${distinct(rows)} 种</b></div>
				<div><span>仍有缺口</span><b>${distinct(shortages)} 种</b></div>
				<div><span>依赖预计到货</span><b>${expected} 行</b></div><div><span>依赖已提交申请</span><b>${requested} 行</b></div></div>
				<div class="so-days" aria-label="按需用日期筛选">${days.map((d,i)=>{
					const tone = d.shortages ? "is-bad" : d.requested || d.expected || d.review ? "is-warn" : d.items ? "is-good" : "";
					return `<button type="button" data-so-day="${i}"><span>${esc(dateLabel(d.date))} · ${weekday(d.date)}</span>
						<b>${d.items ? d.items + " 种" : "—"}</b>${tag(d.shortages ? "缺 " + d.shortages + " 种" : d.status,tone)}</button>`;
				}).join("")}</div>
				<div class="oc-card oc-list">
					<div class="oc-row so-filters"><button type="button" class="oc-btn" data-so-day="">全部 7 天</button>
						<button type="button" class="oc-btn" data-so-action="gaps">仅看缺口</button>
						<input type="search" data-so-search aria-label="筛选食材" placeholder="查找食材名称或编码" value="${esc(state.search)}">
						<span data-so-count class="oc-muted" aria-live="polite"></span></div>
					<div data-so-results></div>
					<div class="oc-muted">${data.notes.slice(0,2).map(text=>esc(text)).join(" ")}</div>
					${data.notes.slice(4).map(text=>`<p>${tag(text,"is-warn")}</p>`).join("")}
				</div>`;
			filter();
		}

		function filter() {
			root.querySelectorAll("[data-so-day]").forEach(btn => {
				const index = btn.dataset.soDay;
				select(btn, (index === "" ? "" : days[Number(index)].date) === state.day);
			});
			select(root.querySelector('[data-so-action="gaps"]'),state.gaps);
			const term = state.search.trim().toLocaleLowerCase();
			const shown = (state.gaps ? shortages : rows).filter(row => (!state.day || row.date === state.day)
				&& (!term || [row.item_name,row.item_code].join(" ").toLocaleLowerCase().includes(term)));
			root.querySelector("[data-so-count]").textContent = `${shown.length} 行 · ${distinct(shown)} 种`;
			const results = root.querySelector("[data-so-results]");
			if (!shown.length) {
				const day = days.find(d=>d.date === state.day);
				results.innerHTML = empty(term ? "没有匹配的食材。" : day && !day.items ? day.status :
					!rows.length ? "暂无可预测的需求，请核对已审核食谱、线上供餐日期和日结状态。" :
					"可核对的食材暂无缺口。预计到货和已申请数量仍需跟进。");
				return;
			}
			results.innerHTML = table("逐日食材预测",["食材","需用日","单位","需用量","可用量","预计到货","已申请","缺口","建议采购"],
				shown.map(r=>`<tr>${item(r)}<td>${esc(dateLabel(r.date))}</td><td>${esc(unit(r.uom))}</td>
					<td>${qty(r.required)}</td><td>${qty(r.available)}${r.issued?`<small>含已领 ${qty(r.issued)}</small>`:""}</td>
					<td>${qty(r.expected)}
						${r.confirmed?`<small>已接单 ${qty(r.confirmed)}，其中在途 ${qty(r.transit)}、到货待验 ${qty(r.arrived)}</small>`:""}
						${r.unconfirmed?`<small>${tag("待确认 "+qty(r.unconfirmed),"is-warn")}</small>`:""}</td><td>${qty(r.requested)}</td><td>${r.shortage?tag(qty(r.shortage),"is-bad"):"0"}</td>
					<td>${amount(r.purchase_qty,r.purchase_uom)}${r.surplus?`<small>预计余量抵 ${amount(r.surplus,r.uom)}</small>`:""}</td></tr>`).join(""));
		}

		function lines(items, withDates) {
			return table(withDates ? "整周采购明细" : "本日待送明细",withDates ? ["食材","需用日期","申请数量"] : ["食材","待送数量"],
				items.map(r=>`<tr>${item(r)}${withDates?`<td>${esc(r.date)}</td>`:""}<td>${amount(r.qty,r.uom)}</td></tr>`).join(""));
		}

		function purchase() {
			content.innerHTML = `<p class="oc-muted">按供餐周分别办理。以下申请采用周食谱审核时的采购依据，可能与当前合格库存缺口不同。确认后只保存草稿。</p>`
				+ (drafts.map((d,i)=>`<section class="oc-card oc-list">
					<div class="oc-row so-head"><strong>${esc(d.start)} 至 ${esc(d.end)}</strong>${button("week",i,"查看周食谱")}</div>
					<div class="oc-muted">${esc(d.reason)}</div>
					${d.items.length?`<details open><summary>整周申请预览 · ${distinct(d.items)} 种食材 · ${d.lines} 行</summary>${lines(d.items,true)}</details>`:""}
					<div class="oc-row so-end">${d.existing?button("existing",i,"打开申请 "+d.existing,true):
						d.can_create?button("buy",i,"生成采购申请草稿",true):tag("暂不可生成","is-warn")}</div>
				</section>`).join("") || empty("所选日期暂无可办理的已审核周食谱。"));
		}

		function shipping() {
			content.innerHTML = `<p class="oc-muted">同一订单按需用日分批。每次只创建最早待送日的草稿，发货后可继续安排下一批。已有草稿请打开核对。</p>`
				+ (deliveries.map((d,i)=>`<section class="oc-card oc-list">
					<div class="oc-row so-head"><strong>${esc(d.date)} · ${esc(d.supplier)}</strong>${button("order",i,d.order)}</div>
					<details ${i===0?"open":""}><summary>待送 ${distinct(d.lines)} 种食材 · ${d.lines.length} 行</summary>${lines(d.lines,false)}</details>
					<div class="oc-row so-end">${d.pending?button("pending",i,"打开配送草稿 "+d.pending,true):
						d.can_create?button("ship",i,"生成当日配送草稿",true):tag("仅预览")}</div>
				</section>`).join("") || empty("当前供餐周暂无可见的待配送订单明细。"));
		}

		function score() {
			content.innerHTML = `<div class="oc-card oc-list">
				<div class="oc-row so-head"><strong>近 90 天 · 评价权重</strong><span class="oc-muted">仅用于本次试算</span></div>
				<div class="so-weights">${Object.entries(metrics).map(([key,label])=>`<label>${label}（%）
					<input type="number" min="0" max="100" step="any" required data-so-weight="${key}" value="${esc(String(weights[key]))}"></label>`).join("")}</div>
				<div class="oc-row so-end"><span data-so-sum aria-live="polite"></span>${button("reset",0,"还原")}${button("apply",0,"重新评分",true)}</div></div>
				${suppliers.length ? table("供应商近90天评价",["供应商","批次","综合分","权重覆盖",...Object.values(indicators)],
					suppliers.map(s=>`<tr><th scope="row">${esc(s.supplier)}</th><td>${s.batches}</td><td><b>${qty(s.score)}</b></td>
						<td>${pct(s.coverage)}</td>${Object.keys(indicators).map(k=>`<td>${k in metrics?qty(s[k]):pct(s[k])}${s.samples[k]?`<small>${s.samples[k]} 个样本</small>`:""}</td>`).join("")}</tr>`).join("")) :
					empty("近 90 天暂无可见的配送批次或可比较的供应商报价。")}
				<p class="oc-muted">报价响应率和按时接单率单列展示，不计入综合分。其他各项满分 100。缺少依据时显示“—”，综合分只按有数据的权重计算。请结合样本数和权重覆盖率比较。</p>
				<details class="oc-card"><summary>查看评分依据</summary>
					<p>报价按同次询价中至少两家已提交的完整报价比较。低于或等于中位价得 100 分，高于中位价按中位价除以报价计算。</p>
					<p>质量按验收明细的合格量占实到量比例计算。数量按实到量占应到量比例计算，实到量包含拒收量。</p>
					<p>准时按已记录到货时间的批次计算。异常处理按有异常记录的批次中已登记处理结果的比例计算。</p>
					<p>报价响应率按已截止、定标或关闭询价中的已提交报价统计，每家每单只计一次。按时接单率仅统计有约定时限和实际接单时间的批次。</p></details>`;
			checkWeights();
		}

		function checkWeights() {
			const values = {};
			for (const input of root.querySelectorAll("[data-so-weight]")) values[input.dataset.soWeight] = input.valueAsNumber;
			const total = Object.values(values).reduce((a,b)=>a+b,0);
			const ok = Math.abs(total-100) <= 1e-6 && Object.values(values).every(v=>v>=0 && v<=100);
			root.querySelector("[data-so-sum]").textContent = ok ? "合计 100%" :
				Number.isFinite(total) ? `当前 ${qty(total)}%，请将各项设为 0 至 100，合计 100%` : "请填齐五项权重";
			root.querySelector('[data-so-action="apply"]').disabled = !ok;
			return ok ? values : null;
		}

		function select(btn, picked) {
			btn.setAttribute("aria-pressed", String(picked));
			btn.classList.toggle("is-picked", picked);
		}
		function draw() {
			feedback.hidden = true;
			root.querySelectorAll("[data-so-tab]").forEach(b=>select(b,b.dataset.soTab === state.tab));
			({stock:forecast, buy:purchase, ship:shipping, score})[state.tab]();
		}
		function open(doctype, name) {
			close();
			return act({kind:"form", doctype, name});
		}
		async function create(action, d) {
			if (!d.can_create || !d.fingerprint) return;
			const buy = action === "buy";
			const title = buy ? "确认生成采购申请草稿" : "确认生成配送草稿";
			const message = buy ? `按 ${d.start} 至 ${d.end} 整周申请预览生成 ${d.lines} 行食材需求，可能包含预测区间以外的日期。` :
				`仅为订单 ${d.order} 创建 ${d.date} 的配送批次，供应商为${d.supplier}，共 ${d.lines.length} 行食材。`;
			if (!await ask(title, message + "请核对数量与单位。仅保存草稿，不提交审批或通知供应商。") || !live()) return;
			const args = {canteen,date:data.start,fingerprint:d.fingerprint};
			if (!buy) args.order = d.order;
			if (!buy && d.date < frappe.datetime.get_today()) {
				return frappe.prompt({fieldname:"agreed_day",fieldtype:"Date",label:"与供应商确认的到货日",reqd:1},async({agreed_day})=>{
					if (!live()) return;
					const result=await call("create_delivery",{...args,agreed_day});
					if (live() && result?.name) open(result.doctype, result.name);
				},"原需用日已过","创建配送草稿");
			}
			const result = await call(buy?"create_draft":"create_delivery",args);
			if (live() && result?.name) return open(result.doctype, result.name);
		}
		root.addEventListener("input", e=>{
			if (e.target.matches("[data-so-search]")) { state.search=e.target.value; filter(); }
			if (e.target.matches("[data-so-weight]")) checkWeights();
		});
		root.addEventListener("click", async e=>{
			const btn = e.target.closest("button");
			if (!btn || state.busy) return;
			const {soTab, soDay, soAction, index} = btn.dataset;
			if (soTab) { state.tab = soTab; return draw(); }
			if (soDay !== undefined) {
				state.day = soDay === "" ? "" : days[Number(soDay)].date;
				if (state.day && !days[Number(soDay)].shortages) state.gaps=false;
				return filter();
			}
			if (soAction === "gaps") { state.gaps=!state.gaps; return filter(); }
			if (soAction === "reset") return score();
			if (soAction === "week") return open("Meal Planning Week",drafts[index].week);
			if (soAction === "existing") return open("Material Request",drafts[index].existing);
			if (soAction === "order") return open("Purchase Order",deliveries[index].order);
			if (soAction === "pending") return open("Tongjianyun Canteen Delivery",deliveries[index].pending);
			state.busy = btn.disabled = true;
			feedback.hidden = true;
			try {
				if (soAction === "apply") {
					const weights = checkWeights();
					btn.disabled = true;
					if (weights) await refresh({weights});
				} else if (soAction === "buy" || soAction === "ship") {
					await create(soAction, soAction==="buy" ? drafts[index] : deliveries[index]);
				}
			} catch {
				if (live()) {
					feedback.hidden = false;
					feedback.textContent = "操作未完成。请刷新后核对最新记录和岗位权限，再继续办理。";
					feedback.scrollIntoView({block:"nearest"});
				}
			} finally {
				state.busy = btn.disabled = false;
				if (live() && soAction === "apply") checkWeights();
			}
		});
		draw();
	}
	frappe.tjySupplyOutlook = {render};
})();
