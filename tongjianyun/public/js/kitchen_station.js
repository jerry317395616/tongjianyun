(() => {
	"use strict";
	const DAY = "Meal Kitchen Day", SAMPLE = "Tongjianyun Food Sample", DIET = "Tongjianyun Meal Diet Handover";
	const STEPS = ["领料", "特殊餐", "实供人数", "留样", "余料处理", "日结"];
	const OPERATIONS = ["耗用", "退料", "损耗", "实盘"];
	const esc = value => frappe.utils.escape_html(String(value ?? ""));
	const button = (cmd, text, primary = false, current = false) =>
		`<button type="button" data-ks="${esc(cmd)}" class="${primary ? "ks-primary" : ""}"${current ? ' aria-pressed="true"' : ""}>${esc(text)}</button>`;
	const hint = msg => `<p class="ks-hint">${esc(msg)}</p>`;
	const warn = msg => `<p class="ks-warn" role="status">${esc(msg)}</p>`;
	const tag = (label, ok) => `<span class="ks-tag${ok ? " is-ok" : ""}">${esc(label)}</span>`;
	const fmt = value => Number(value).toLocaleString("zh-CN", {maximumFractionDigits: 9});
	const balance = r => r.carry_out_qty ?? r.balance_qty;
	const rpc = async (method, args) => (await frappe.call({method: "tongjianyun." + method, args, type: "POST"})).message;
	const confirm = text => new Promise(resolve => frappe.confirm(esc(text), () => resolve(true), () => resolve(false)));
	const writable = () => !frappe.boot?.read_only;

	function labelName(raw) {
		const value = String(raw || "").trim();
		if (/^MEAL-SAMPLE-[\w-]+$/i.test(value)) return value.toUpperCase();
		try {
			const url = new URL(value, location.origin);
			return decodeURIComponent(url.pathname + url.hash)
				.match(/(?:tongjianyun-food-sample|Tongjianyun Food Sample)\/(MEAL-SAMPLE-[\w-]+)\/?$/i)?.[1].toUpperCase();
		} catch { return null; }
	}

	class Station {
		constructor({canteen, date, act}) {
			this.canteen = canteen;
			this.date = date || frappe.datetime.get_today();
			this.act = act;
			this.step = 0;
			this.operation = "耗用";
			this.dialog = new frappe.ui.Dialog({title: "厨房工作台", size: "extra-large",
				fields: [{fieldtype: "HTML", fieldname: "station"}]});
			this.root = this.dialog.fields_dict.station.$wrapper[0];
			this.root.classList.add("ks");
			this.dialog.$wrapper.addClass("ks-dialog").on("hide.bs.modal", e => {
				if (e.target !== this.dialog.$wrapper[0]) return;
				if (this.busy) { e.preventDefault(); return; }
				if (this.dirty) {
					e.preventDefault();
					this.discard().then(ok => { if (ok) this.dialog.hide(); });
				}
			}).on("hidden.bs.modal", e => {
				if (e.target === this.dialog.$wrapper[0]) {
					frappe.tjyKitchenWatch?.(this.root, null);
					this.root.replaceChildren();
				}
			});
			this.root.addEventListener("click", e => {
				const b = e.target.closest("[data-ks]");
				if (b) this.run(b.dataset.ks);
			});
			this.root.addEventListener("input", e => {
				if (e.target.matches("[data-edit]")) this.dirty = true;
				if (e.target.matches("[data-search]")) {
					const term = e.target.value.trim().toLowerCase();
					for (const row of this.root.querySelectorAll("[data-item]")) row.hidden = !row.dataset.item.includes(term);
				}
			});
			this.root.addEventListener("change", e => {
				if (e.target.matches("[data-date]")) {
					const next = e.target.value;
					e.target.value = this.date;
					if (next && next !== this.date) this.run("date:" + next);
				}
			});
		}

		async discard() {
			if (this.dirty && !await confirm("当前填写的内容尚未保存，确认放弃吗？")) return false;
			this.dirty = false;
			return true;
		}

		async load(date) {
			this.data = null;
			this.date = date;
			this.root.innerHTML = hint("正在核对当日供餐与库存记录…");
			try {
				const data = await rpc("canteen_ops.kitchen_station.board", {canteen: this.canteen, date});
				if (!data || data.canteen !== this.canteen || data.date !== date) throw new Error("日期或食堂不匹配");
				this.data = data;
				const gate = data.ledger?.stock_hold || data.stock_hold;
				frappe.tjyKitchenWatch?.(this.root, gate?.previous && gate.day_name, () =>
					this.dirty || this.busy || this.data !== data ? false : this.load(date));
				if (!this.slot || !data.meals.some(m => m.slot === this.slot)) {
					const pending = data.meals.find(m => !m.suspended && m.actual == null && m.planned > 0);
					this.slot = (pending || data.meals.find(m => !m.suspended) || data.meals[0])?.slot;
					this.step = data.closed ? 5 : data.day && data.ledger?.entries.length ? 2 : 0;
				}
				this.render();
			} catch (err) {
				this.data = null;
				this.root.innerHTML = this.toolbar() + warn("无法读取供餐资料，请核对日期和权限后重新读取。");
			}
		}

		toolbar() {
			return `<div class="ks-toolbar"><strong>${esc(this.data?.site || this.canteen)}</strong>
				<div class="ks-dates"><button type="button" data-ks="prev" aria-label="前一天">‹</button>
				<input type="date" aria-label="供餐日期" data-date value="${esc(this.date)}">
				<button type="button" data-ks="next" aria-label="后一天">›</button></div>
				${button("today", "今天")}${button("refresh", "刷新")}</div>`;
		}

		get meal() { return this.data.meals.find(m => m.slot === this.slot); }

		render() {
			const b = this.data, m = this.meal;
			const actions = (b.week ? button("week", "周食谱") : "") + (b.day ? button("day", "打开执行单") : "");
			const hold = b.ledger?.stock_hold || b.stock_hold;
			const note = (b.notice ? warn(b.notice) : "") + (b.can_start && writable()
				? `<div class="ks-between">${hint("当天还没有执行单。创建草稿后即可登记人数和食材。")}${button("start", "建立当日执行单", true)}</div>` : "");
			if (!m) {
				this.root.innerHTML = this.toolbar() + note + actions;
				return;
			}
			const panel = [() => this.stock("领用"), () => this.specials(), () => this.counts(), () => this.samples(),
				() => this.stock(this.operation), () => this.review()][this.step]();
			this.root.innerHTML = `${this.toolbar()}
				<nav class="ks-meals" aria-label="选择餐次">${b.meals.map((row, i) =>
					`<button type="button" data-ks="meal:${i}" aria-pressed="${row.slot === this.slot}">
					<strong>${esc(row.slot)}</strong><span>${row.actual != null ? esc(row.actual) + " 人" :
						row.suspended ? "已停供" : "计划 " + esc(row.planned)}</span></button>`).join("")}</nav>
				<section class="ks-menu"><div><div class="ks-inline"><b>${esc(m.slot)}</b>
					${tag(b.closed ? "已日结" : m.actual != null ? "已登记" : m.suspended ? "已停供" : "待登记", b.closed || m.actual != null)}
					${m.specials?.length ? button("step:1", "特殊餐 " + m.specials.length + " 份") : ""}</div>
					<p>${esc(m.suspended ? m.stop_reason || "本餐已停供" : m.menu || "未填写菜品")}</p></div>
					<div class="ks-stats"><div>计划人数<strong>${esc(m.planned)}</strong></div>
						<div>实际人数<strong>${esc(m.actual ?? "—")}</strong></div></div></section>
				${m.forecast ? hint(`本校在册 ${m.forecast.enrolled} 人 · 生效整日请假 ${m.forecast.leave} 人 · 应到 ${m.forecast.expected} 人 · 已点名实到 ${m.forecast.present ?? "—"} 人` +
					(m.forecast.difference ? `。与计划相差 ${Math.abs(m.forecast.difference)} 人，请核对停餐、分餐和备餐量。` : "。实际人数请另行确认。")) : ""}
				${note}
				${hold ? warn(hold.message) + (hold.day_name ? button("order-day", hold.previous ? "核对未结日期" : "查看后续流水") : "") : ""}
				<nav class="ks-steps" aria-label="办理步骤">${STEPS.map((s, i) =>
					button("step:" + i, (i + 1) + " " + s, false, i === this.step)).join("")}</nav>
				<section class="ks-body">${panel}</section>
				<footer><div class="ks-inline">${actions}</div>${this.step < 5 ? button("step:" + (this.step + 1), "下一步 · " + STEPS[this.step + 1]) : ""}</footer>`;
		}

		counts() {
			const m = this.meal;
			if (!this.data.day) return hint("先建立当日执行单，再按餐次填写实际人数。");
			if (!this.data.writable || !writable()) return hint(m.reason || "本日供餐人数仅供查看。");
			return `<h4>${esc(m.slot)}实际供餐</h4>
				<div class="ks-counts"><label>实际人数<input data-edit data-count type="number" inputmode="numeric" step="1" min="0"
					placeholder="请填写" value="${esc(m.actual)}"></label>
				<label>差异或停供原因<input data-edit data-reason placeholder="人数为零或与计划不同时必填" value="${esc(m.reason)}"></label>
				${button("counts", "保存本餐人数", true)}</div>
				${hint("仅保存当前餐次。停供请填 0 并说明原因，修改人数后需重新核对余料。")}`;
		}

		specials() {
			const b = this.data, m = this.meal;
			if (!b.diet) return hint("当前岗位无法查阅特殊餐交接，请与保健员核对。");
			const create = b.diet.create && writable() && !m.suspended && m.actual !== 0;
			return `<h4>${esc(m.slot)}特殊餐交接</h4>
				${m.specials.length ? m.specials.map((item, i) =>
					`<div class="ks-row"><div><b>${esc(item.group)}</b><p>${esc(item.alternative || "在原交接单核对替代餐")}</p></div>
					${item.name ? button("diet:" + i, item.submitted ? "查看已交接单" : "继续填写") : create ?
						button("diet:" + i, "登记交接", true) : tag("待核对")}</div>`).join("") :
					hint("未见本餐可查看的安排或交接。请与保健员、班级教师核对。")}
				<div class="ks-between">${hint("在原单选择待交接特殊餐，逐人核对替代安排，由接餐人本人确认。")}
				${create ? button("diet", "按班登记交接") : ""}</div>`;
		}

		samples() {
			const b = this.data, m = this.meal;
			if (!b.day || !m.actual) return hint(m.actual === 0 ? "本餐登记为零供餐。" : "确认本餐实际供餐人数后再核对留样。");
			if (!b.samples) return hint("当前岗位无法查看留样，请联系食品安全员。");
			const list = m.samples;
			const titles = b.samples.required == null ? "未见适用的留样规则，请先核对。" :
				b.samples.required ? "按当日规则逐道核对留样。" : "当日规则未要求逐道留样。";
			const canCreate = b.samples.create && writable();
			return `<div class="ks-between"><h4>${esc(m.slot)}留样 · 已提交 ${list.filter(x => x.submitted).length} / ${list.length}</h4>
				${list.some(x => x.printable) ? button("scan", "扫码补打标签") : ""}</div>${hint(titles)}
				${list.length ? list.map((row, i) => `<div class="ks-row"><b>${esc(row.title)}</b><div class="ks-inline">
					${row.name ? button("sample:" + i, row.disposed ? "已处置" : row.submitted ? "查看留样" : "继续填写") :
						canCreate ? button("sample:" + i, "登记留样", true) : tag("未见留样")}
					${row.printable ? button("print:" + i, "打印标签") : ""}</div></div>`).join("") :
					warn("没有可核对的成品明细，请在留样台账核对供餐来源。")}
				${button("sample-list", "查看当日留样台账")}`;
		}

		stock(action) {
			const b = this.data, l = b.ledger;
			const carry = action === "实盘", prep = action === "领用";
			const nav = prep ? "" : `<div class="ks-ops">${OPERATIONS.map((op, i) =>
				button("op:" + i, op, false, action === op)).join("")}</div>`;
			if (!b.day) return hint("领料、耗用和余料均按整天记录。请先建立当日执行单。");
			if (!l) return hint("暂不能核对本日库存流水，请查看执行单。");
			const pending = l.entries.filter(row => row.docstatus === 0 && (carry || row.action === action));
			const canEdit = writable() && b.writable && !l.stock_hold && !pending.length && (carry ? !l.drafts && !l.counted : l.can_draft);
			const visible = l.rows.map((r, i) => ({r, i})).filter(({r}) =>
				carry ? Number(balance(r)) > 0 : r.allowed_actions.includes(action) && (prep || Number(balance(r)) > 0));
			const tips = carry ? (l.drafts ? "请先处理库存草稿，再逐项实盘。" : l.counted ? "本日余料已实盘确认。" :
				"逐项填写实际称重量，说明余料留存方式。与账面不符时请先复称并核对库存流水。") :
				"按全天登记，未填的食材不计入本次操作。生成草稿后交库存主管核对。";
			const adjusted = prep && canEdit && visible.some(({r}) => Number(r.attendance_qty) > 0);
			const empty = prep ? "当日计划没有可领用的食材。" : "当前无可用结存，请核对领料及耗用流水。";
			const reason = carry ? "留厨说明" : action === "损耗" ? "损耗原因" : prep ? "超计划领用原因" : "说明";
			return `${nav}<div class="ks-between"><h4>全天${action} · ${visible.length} 种食材</h4>
				${button("ledger", "库存流水")}</div>
				${pending.length ? pending.map(en => `<div class="ks-row">${esc(en.action)}草稿${en.review_blocker ? "暂缓复核" : "待审核"}
					${button("entry:" + l.entries.indexOf(en), en.review_blocker ? "查看草稿" : "核对草稿")}</div>`).join("") : l.stock_hold ? "" : hint(tips)}
				${adjusted ? button("fill-presence","按点名填入空白领料量") + hint("仅折算千克用量，扣除留厨及已领数量。请核对实际称重后再建立草稿。") : ""}
				${visible.length > 5 ? '<input data-search type="search" placeholder="查找食材" aria-label="查找食材">' : ""}
				${visible.length ? visible.map(({r, i}) => {
					const name = r.item_name || r.item_code, unit = __(r.stock_uom);
					const value = prep ? "计划 " + fmt(r.planned_qty) + " · 已领 " + fmt(r.issued_qty)
						+ " · 按计划再领 " + fmt(r.suggested_issue_qty) + (r.attendance_qty ? " · 按点名 " + fmt(r.attendance_qty) : "") : "账面结存 " + fmt(balance(r));
					return `<div class="ks-row" data-item="${esc((name + " " + r.item_code).toLowerCase())}">
						<div><b>${esc(name)}</b><small>${esc(value)} ${esc(unit)}</small></div>
						${canEdit ? `<label class="ks-qty"><input type="number" min="0" step="any" inputmode="decimal"
							aria-label="${esc(name)}${action}数量" data-edit data-index="${i}" placeholder="实际量">${esc(unit)}</label>` : ""}</div>`;
				}).join("") : hint(empty)}
				${canEdit && visible.length ? `<div class="ks-save"><label>${reason}<input data-edit data-reason
					placeholder="${carry || action === "损耗" ? "必填" : "按实际情况填写"}"></label>
					${button("stock", carry ? "确认实盘留存" : "建立" + action + "草稿", true)}</div>` : ""}`;
		}

		review() {
			const b = this.data, l = b.ledger;
			if (!b.day) return hint("未建立当日执行单。");
			const pending = b.meals.filter(m => !m.suspended && m.actual == null);
			const served = b.meals.filter(m => !m.suspended && Number(m.actual) > 0).length;
			const stopped = b.meals.filter(m => m.suspended).length;
			const total = b.meals.reduce((sum, m) => sum + Number(m.actual || 0), 0);
			const unmet = b.meals.filter(m => m.actual && ((b.samples?.required &&
				(!m.samples?.length || m.samples.some(s => !s.submitted))) || m.specials?.some(d => !d.submitted)));
			return `<div class="ks-between"><h4>实供 ${served} 餐 · 停供 ${stopped} 餐 · 合计 ${total} 人次</h4>
				${tag(b.closed ? "已日结" : l?.ready ? "待复核" : "待核对", b.closed)}</div>
				${pending.length ? `<div class="ks-inline">待确认 ${pending.map(m => button("pending:" + b.meals.indexOf(m), m.slot)).join("")}</div>` : ""}
				${l ? `<div class="ks-row">库存草稿${tag(l.drafts ? "待处理" : "无待处理草稿", !l.drafts)}</div>
					<div class="ks-row">厨房余料${tag(l.carry ? l.counted ? "已实盘" : "待实盘" : "无正结存", !l.carry || l.counted)}</div>
					${!b.closed ? l.blockers.filter(x => x !== l.stock_hold?.message).map(warn).join("") : ""}` : warn("未能核对库存，先查看执行单。")}
				${unmet.length ? warn(unmet.map(m => m.slot).join("、") + "的留样或特殊餐交接仍需核对。") : ""}
				<div class="ks-between">${hint("日结须由独立复核人在原单核查，当日登记与审批分开办理。")}
				${button("review", b.closed ? "查看日结" : "打开日结复核", true)}</div>`;
		}

		async saveCounts() {
			const b = this.data, m = this.meal;
			if (!b.writable || !writable()) return;
			const raw = this.root.querySelector("[data-count]").value;
			const actual = Number(raw), reason = this.root.querySelector("[data-reason]").value.trim();
			if (raw === "" || !Number.isSafeInteger(actual) || actual < 0) return frappe.msgprint("请填写本餐实际人数，须为非负整数。");
			if (m.suspended && actual !== 0) return frappe.msgprint("本餐已停供，请先核对食谱。");
			if ((!actual || actual !== Number(m.planned)) && !reason) return frappe.msgprint("请填写差异或停供原因。");
			const entry = {name: b.day, modified: b.modified, meals: [{slot: m.slot, actual, reason}]};
			if (await rpc("canteen_ops.kitchen_day_board.update_days", {changes: JSON.stringify([entry]), action: "counts"}) !== 1)
				throw new Error("未确认保存结果");
			await this.saved("本餐人数已保存");
		}

		async saveStock() {
			const b = this.data, l = b.ledger;
			const action = this.step === 0 ? "领用" : this.operation, carry = action === "实盘";
			if (!writable() || !b.writable || !l || l.stock_hold || (carry ? l.drafts || l.counted : !l.can_draft)) return;
			const items = [];
			for (const input of this.root.querySelectorAll("[data-index]")) {
				const row = l.rows[Number(input.dataset.index)], qty = input.value.trim();
				if (!qty && !carry && !input.validity?.badInput) continue;
				if (!qty || !Number.isFinite(Number(qty)) || Number(qty) < 0 || (!carry && !Number(qty)))
					return frappe.msgprint("请核对实际数量。库存动作须填正数，实盘不能留空。");
				items.push({item_code: row.item_code, qty});
			}
			if (!items.length) return frappe.msgprint("请先填写实际数量。");
			const reason = this.root.querySelector("[data-reason]").value.trim();
			if (!reason && (carry || action === "损耗")) return frappe.msgprint(carry ? "请填写留厨说明。" : "请填写损耗原因。");
			if (!await confirm(b.date + " 全天共 " + items.length + " 种食材，确认" + (carry ? "保存实盘结果" : "建立" + action + "草稿") + "吗？")) return;
			if (carry) {
				const result = await rpc("meal_kitchen.confirm_kitchen_carry", {day_name: b.day, physical_counts: JSON.stringify(items), notes: reason});
				if (!result?.carry_confirmed) throw new Error("未确认实盘结果");
			} else {
				const result = await rpc("meal_kitchen.create_kitchen_stock_entry", {day_name: b.day, action, items: JSON.stringify(items), reason});
				if (!result?.stock_entry) throw new Error("未取得库存草稿");
			}
			await this.saved(carry ? "实盘已确认" : action + "草稿待核对");
		}

		async saved(text) {
			this.dirty = false;
			frappe.show_alert({message: text, indicator: "green"});
			await this.load(this.date);
		}

		scan() {
			const eligible = this.meal.samples.filter(x => x.printable);
			const d = new frappe.ui.Dialog({title: "扫码补打本餐留样标签", fields: [
				{fieldtype: "Data", fieldname: "code", label: "标签二维码或留样单号", reqd: 1}],
				primary_action_label: "核对并打印", primary_action: ({code}) => {
					const match = eligible.find(s => s.name === labelName(code));
					if (!match) return frappe.msgprint("请核对是否为所选食堂、日期和餐次已提交的留样标签。");
					d.hide();
					frappe.tgyCanteenPrintLabels(SAMPLE, [match.name]);
				}});
			if (navigator.mediaDevices?.getUserMedia && frappe.ui.Scanner) {
				d.set_secondary_action_label("摄像头扫码");
				d.set_secondary_action(() => new frappe.ui.Scanner({dialog: true, multiple: false,
					on_scan: r => { if (r?.decodedText) d.set_value("code", r.decodedText); }}));
			}
			d.show();
		}

		async run(command) {
			if (this.busy) return;
			this.busy = true;
			this.root.inert = true;
			this.root.setAttribute("aria-busy", "true");
			try {
				const [cmd, arg] = command.split(":"), index = Number(arg);
				if (cmd === "counts") return await this.saveCounts();
				if (cmd === "stock") return await this.saveStock();
				if (cmd === "fill-presence" && this.step === 0 && this.data.writable) {
					for (const el of this.root.querySelectorAll("[data-index]")) {
						const qty = this.data.ledger.rows[Number(el.dataset.index)].attendance_qty;
						if (Number(qty) > 0 && !el.value && !el.validity?.badInput && !el.closest("[hidden]")) {
							el.value = qty;
							this.dirty = true;
						}
					}
					return;
				}
				if (!await this.discard()) return;
				if (["prev", "next", "today", "date", "refresh"].includes(cmd)) {
					let date = this.date;
					if (cmd === "date") date = arg;
					if (cmd === "today") date = frappe.datetime.get_today();
					if (cmd === "next" || cmd === "prev") date = frappe.datetime.add_days(date, cmd === "next" ? 1 : -1);
					if (date !== this.date) this.slot = null;
					return await this.load(date);
				}
				const b = this.data, m = this.meal;
				if (cmd === "start" && b.can_start && writable()) {
					if (!await confirm("确认建立 " + b.date + " 的厨房执行草稿吗？")) return;
					const result = await rpc("meal_kitchen.get_kitchen_day", {week_name: b.week, meal_date: b.date});
					if (!result?.name) throw new Error("未取得执行单");
					return await this.saved("已读取当日执行单");
				}
				if (cmd === "meal" || cmd === "pending") {
					this.slot = b.meals[index].slot;
					if (cmd === "pending" || [0, 4, 5].includes(this.step)) this.step = 2;
				} else if (cmd === "step") this.step = index;
				else if (cmd === "op") this.operation = OPERATIONS[index];
				else if (cmd === "scan" || cmd === "print") {
					if (!frappe.tgyCanteenPrintLabels) await frappe.require("/assets/tongjianyun/js/canteen_forms.js");
					if (cmd === "scan") return this.scan();
					const sample = m.samples[index];
					if (sample?.printable) return frappe.tgyCanteenPrintLabels(SAMPLE, [sample.name]);
					return;
				} else return await this.navigate(cmd, index);
				this.render();
			} catch (err) {
				frappe.show_alert({message: "未能完成操作。请刷新核对原单后再试。", indicator: "orange"});
			} finally {
				this.busy = false;
				this.root.inert = false;
				this.root.removeAttribute("aria-busy");
			}
		}

		async navigate(cmd, index) {
			const b = this.data, m = this.meal, scope = {company: b.company, canteen: b.canteen};
			let action;
			if (cmd === "week") action = {kind: "form", doctype: "Meal Planning Week", name: b.week};
			else if (cmd === "order-day" && (b.ledger?.stock_hold || b.stock_hold)?.day_name) {
				const hold = b.ledger?.stock_hold || b.stock_hold;
				action = {kind: "form", doctype: DAY, name: hold.day_name, view: hold.previous ? "close" : "ledger",
					returnTo: b.day && {name: b.day, company: b.company, date: b.date, view: "prep"}};
			}
			else if (cmd === "sample-list") action = {kind: "list", doctype: SAMPLE, filters: {...scope, meal_date: b.date}};
			else if (cmd === "diet" || cmd === "sample") {
				const sample = cmd === "sample", doctype = sample ? SAMPLE : DIET;
				const row = sample ? m.samples[index] : m.specials[index];
				if (row?.name) action = {kind: "form", doctype, name: row.name};
				else if ((sample ? b.samples : b.diet)?.create && writable()) {
					const defaults = sample ? {meal_day: b.day, dish: row.dish, meal_date: b.date} :
						{service_date: b.date, student_group: row?.group};
					action = {kind: "opening-new", doctype, defaults: {...scope, meal_type: m.slot, ...defaults}};
				}
			} else if (b.day) {
				const entry = cmd === "entry" ? b.ledger.entries[index] : null;
				if (entry && !["耗用", "领用"].includes(entry.action))
					action = {kind: "form", doctype: "Stock Entry", name: entry.name};
				else action = {kind: "form", doctype: DAY, name: b.day, slot: m.slot, entry: entry?.name, operation: entry?.action,
					view: cmd === "review" ? "close" : cmd === "ledger" || entry?.action === "耗用" ? "ledger" :
						entry ? "prep" : ["prep", "meals", "meals", "meals", "ledger", "close"][this.step]};
			}
			if (!action) return;
			this.busy = false;
			this.dialog.hide();
			return this.act(action);
		}
	}

	frappe.tjyKitchenStation = {async open(options) {
		const station = new Station(options);
		station.dialog.show();
		await station.run("refresh");
	}};
})();
