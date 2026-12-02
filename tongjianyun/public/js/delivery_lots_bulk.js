(() => {
	const endpoint = "tongjianyun.canteen_ops.delivery_lots.apply_lots_bulk";
	const upstream = "上游原批号", supplier = "供应商自编", bulk = "未提供上游批号";
	const sourceLabels = [[upstream, "按包装或随货单填写"], [supplier, "自产或分装 · 生成批号"], [bulk, "散装无上游批号 · 生成追溯号"]];
	const format = new Intl.NumberFormat("zh-CN", {maximumFractionDigits: 9});
	const escape = value => frappe.utils.escape_html(String(value ?? ""));
	const reference = row => (row.receipt_trace_no || row.lot_number || "").trim();
	const complete = row => reference(row) && row.manufactured_on && row.expires_on;
	const active = frm => !frm.is_new() && frm.doc.docstatus === 0 && frm.perm?.[0]?.write &&
		["待接单", "已接单", "备货", "分拣"].includes(frm.doc.progress);
	const blank = () => ({lot_source: upstream, lot_number: "", manufactured_on: "", expires_on: "", reuse_row: ""});
	const fields = row => ({...blank(), lot_source: row.lot_source || upstream, lot_number: reference(row),
		manufactured_on: row.manufactured_on || "", expires_on: row.expires_on || ""});
	const option = (value, label, selected) =>
		`<option value="${escape(value)}"${value === selected ? " selected" : ""}>${escape(label)}</option>`;
	const sourceOptions = selected => sourceLabels.map(([value, label]) => option(value, label, selected)).join("");
	const button = (action, label, cls = "") => `<button type="button" class="${cls}" data-bulk-action="${action}">${label}</button>`;

	async function openBulk(frm) {
		if (!active(frm)) return;
		const name = frm.doc.name;
		const path = "/assets/tongjianyun/css/delivery_lots_bulk.css";
		await frappe.assets.load_asset(path, path + "?v=20261202.bulk-source1");
		if (window.cur_frm !== frm || frm.doc.name !== name || !active(frm)) return;
		const dialog = new frappe.ui.Dialog({title: "统一填写配送批次", size: "extra-large", no_submit_on_enter: true,
			fields: [{fieldname: "bulk_lots", fieldtype: "HTML"}]});
		dialog.$wrapper.addClass("tjy-bulk-lots-dialog");
		const root = dialog.fields_dict.bulk_lots.$wrapper.addClass("tjy-bulk-lots");
		let rows, version, names, dates, groups, known, saved;
		let nextKey = 0, search = "", date = "", error = "", phase = "edit", busy = false, needsReload = false, switching = false;
		const common = {lot_source: "", manufactured_on: "", expires_on: ""};
		let commonNotice = "";
		const checked = new Set(), expanded = new Set(), issues = new Map();
		const title = group => names[group.code] || group.code;
		const demand = row => dates[row.order_item] || "";
		const selectedGroups = () => groups.filter(group => group.edited);
		const quantity = lines => {
			const totals = new Map();
			for (const row of lines) totals.set(row.uom, (totals.get(row.uom) || 0) + Number(row.quantity));
			return [...totals].map(([unit, value]) => format.format(value) + " " + unit).join(" / ");
		};
		const schedule = lines => {
			const days = [...new Set(lines.map(demand).filter(Boolean))].sort();
			return days.length > 2 ? `${days[0]} 至 ${days.at(-1)} · ${days.length} 天` : days.join("、") || "需求日待确认";
		};
		const groupOf = (lines, lot) => ({id: ++nextKey, code: lines[0].item_code, lines, lot, second: null,
			firstQuantity: "", edited: false, picked: new Set()});

		function read() {
			rows = (frm.doc.items || []).map(row => ({...row}));
			version = frm.doc.modified;
			names = frm.doc.__onload?.delivery_item_names || {};
			dates = frm.doc.__onload?.delivery_order_dates || {};
			const pending = new Map();
			known = new Map();
			for (const row of rows) {
				const key = JSON.stringify([row.item_code, row.lot_source || upstream, reference(row), row.manufactured_on || "", row.expires_on || ""]);
				if (complete(row)) {
					if (!known.has(row.item_code)) known.set(row.item_code, new Map());
					if (!known.get(row.item_code).has(key)) known.get(row.item_code).set(key, row);
				} else {
					if (!pending.has(key)) pending.set(key, []);
					pending.get(key).push(row);
				}
			}
			groups = [...pending.values()].map(lines => groupOf(lines, fields(lines[0])));
			checked.clear();
			expanded.clear();
			issues.clear();
		}

		function visible() {
			return groups.filter(group => (!date || group.lines.some(row => demand(row) === date)) &&
				(title(group) + " " + group.code).toLowerCase().includes(search.trim().toLowerCase()));
		}

		function inputs(group, lot, slot) {
			const choice = lot.reuse_row ? "reuse:" + lot.reuse_row : lot.lot_source;
			const prior = known.get(group.code);
			const usingOld = Boolean(lot.reuse_row);
			const automatic = !usingOld && lot.lot_source !== upstream;
			const batchLabel = lot.lot_source === bulk ? "到货追溯号" : "供应商批号";
			return `<div class="bl-fields" data-bulk-slot="${slot}">
				<label>批号来源<select data-bulk-source>${sourceOptions(choice)}
				${prior?.size ? `<optgroup label="复用本单同食材批次">${[...prior.values()].map(row =>
					option("reuse:" + row.name, `${reference(row)} · ${row.manufactured_on} 至 ${row.expires_on}`, choice)).join("")}</optgroup>` : ""}</select></label>
				<label>${batchLabel}<input type="text" data-bulk-field="lot_number" maxlength="140" value="${escape(automatic ? "" : lot.lot_number)}"
					placeholder="${automatic ? "保存时生成" : "按实际批号填写"}" ${automatic || usingOld ? "readonly" : ""}></label>
				<label>生产日期<input type="date" data-bulk-field="manufactured_on" value="${escape(lot.manufactured_on)}" ${usingOld ? "readonly" : ""}></label>
				<label>有效期至<input type="date" data-bulk-field="expires_on" value="${escape(lot.expires_on)}" ${usingOld ? "readonly" : ""}></label>
			</div>`;
		}

		function card(group) {
			const row = group.lines[0];
			const open = expanded.has(group.id);
			const lines = group.lines.map(line => `<label class="bl-line">
				${group.lines.length > 1 ? `<input type="checkbox" data-bulk-line="${escape(line.name)}"${group.picked.has(line.name) ? " checked" : ""}>` : ""}
				<span>第 ${line.idx} 行</span><span>${escape(demand(line) || "需求日待确认")}</span>
				<strong>${escape(quantity([line]))}</strong></label>`).join("");
			return `<article class="bl-group${issues.has(group.id) ? " bl-invalid" : ""}" data-bulk-group="${group.id}">
				<div class="bl-row"><div class="bl-identity">
					<input type="checkbox" data-bulk-pick aria-label="${escape(title(group))} 统一填写"${checked.has(group.id) ? " checked" : ""}>
					<div><h3>${escape(title(group))}</h3><small>${group.lines.length} 行 · ${escape(quantity(group.lines))}</small>
					<small>${escape(schedule(group.lines))}</small></div>
				</div>${inputs(group, group.lot, "lot")}
					${button("details", open ? "收起明细" : "明细与分批", "bl-link")}</div>
				${open ? `<div class="bl-detail"><div class="bl-lines">${lines}</div>
					${group.lines.length > 1 ? button("move", "移到另一批登记", "bl-outline")
						: button("split", group.second ? "取消数量拆批" : "按数量拆成两批", "bl-outline")}</div>` : ""}
				${group.second ? `<div class="bl-split"><label>第一批数量（${escape(row.uom)}）<input type="number" data-bulk-quantity
					min="0" step="any" value="${escape(group.firstQuantity)}"></label>
					<div>第二批数量<strong data-bulk-rest></strong></div>${inputs(group, group.second, "second")}</div>` : ""}
				${issues.has(group.id) ? `<p class="bl-issue">${escape(issues.get(group.id))}</p>` : ""}</article>`;
		}

		function describe(lot) {
			if (lot.reuse_row || lot.lot_source === upstream) return lot.lot_number;
			return lot.lot_source === bulk ? "保存时生成到货追溯号" : "保存时生成供应商批号";
		}

		function preview() {
			return `<div class="bl-preview"><h3>核对后统一保存</h3><p>确认所列明细与实际批次一致。</p>
				${selectedGroups().map(group => `<div class="bl-preview-row"><div><strong>${escape(title(group))}</strong>
					<small>${group.lines.length} 行 · ${escape(quantity(group.lines))} · ${escape(schedule(group.lines))}</small>
					<small>明细第 ${group.lines.map(row => row.idx).join("、")} 行</small></div>
					<div>${[group.lot, group.second].filter(Boolean).map((lot, i) => `<p>
						${group.second ? `${i ? "第二批" : "第一批"} ${escape(format.format(i ? Number(group.lines[0].quantity) - Number(group.firstQuantity) : Number(group.firstQuantity)))} ${escape(group.lines[0].uom)} · ` : ""}
						<strong>${escape(describe(lot))}</strong> · ${escape(lot.manufactured_on)} 至 ${escape(lot.expires_on)}</p>`).join("")}</div></div>`).join("")}</div>`;
		}

		function updateRest(group, area) {
			const remaining = Number(group.lines[0].quantity) - Number(group.firstQuantity);
			area.find("[data-bulk-rest]").text(Number(group.firstQuantity) > 0 && remaining > 0
				? format.format(remaining) + " " + group.lines[0].uom : "—");
		}

		function render() {
			const oldTop = root.find(".bl-scroll").scrollTop() || 0;
			const done = rows.filter(complete).length, changed = selectedGroups();
			const visibleGroups = visible();
			const selectedCount = visibleGroups.filter(group => checked.has(group.id)).length;
			const days = [...new Set(rows.map(demand).filter(Boolean))].sort();
			root.html(`<header class="bl-header"><div><strong>已补 ${done} / ${rows.length} 行</strong>
				<span>${groups.length ? `${rows.length - done} 行待补` : "批次资料已补齐"}</span></div>
				<progress aria-label="配送补录进度" max="${rows.length || 1}" value="${done}"></progress></header>
				${phase === "edit" ? `<div class="bl-filters">
					<label>查找食材<input type="search" data-bulk-search placeholder="名称或编码" value="${escape(search)}"></label>
					<label>需用日期<select data-bulk-date><option value="">全部日期</option>${days.map(day =>
						`<option value="${escape(day)}"${day === date ? " selected" : ""}>${escape(day)}</option>`).join("")}</select></label>
					<span>筛选用于查找食材组，分批时可指定组内明细。</span>${button("single", "切换逐项核对", "bl-link")}</div>
				${groups.length ? `<div class="bl-common"><div><strong>统一填写</strong>
					<small>批号来源和日期可分别应用。</small>
					<small aria-live="polite">${escape(commonNotice)}</small></div>
					<label class="bl-common-source">批号来源<select data-bulk-common="lot_source">
						${option("", "保留各组来源", common.lot_source)}${sourceOptions(common.lot_source)}</select></label>
					<label>生产日期<input type="date" data-bulk-common="manufactured_on" value="${escape(common.manufactured_on)}"></label>
					<label>有效期至<input type="date" data-bulk-common="expires_on" value="${escape(common.expires_on)}"></label>
					${button("pick-visible", selectedCount && selectedCount === visibleGroups.length ? "取消勾选当前组" : "勾选当前筛选", "bl-link")}
					${button("apply-common", "应用到勾选组", "bl-outline")}</div>` : ""}` : ""}
				${error ? `<div class="bl-error" role="alert">${escape(error)}</div>` : ""}
				${saved ? `<details class="bl-saved"><summary>已保存 ${saved.groups.length} 组，共 ${saved.rows} 行，查看批号</summary>
					<ul>${saved.groups.map(group => `<li>${escape(names[group.item_code] || group.item_code)} · ${escape(group.references.join("、"))}</li>`).join("")}</ul></details>` : ""}
				<div class="bl-scroll">${phase === "preview" ? preview() : visibleGroups.map(card).join("") ||
					`<p class="bl-empty">${groups.length ? "没有符合筛选条件的食材。" : "所有配送明细均已补齐。"}</p>`}</div>
				<footer class="bl-footer"><span aria-live="polite">${changed.length} 组待保存${phase === "edit" && selectedCount ?
					` · 当前筛选已勾选 ${selectedCount} 组` : ""}</span><div>
				${needsReload ? button("reload", "重新读取配送单", "bl-outline") : ""}
				${phase === "preview" ? button("edit","返回修改","bl-outline") + button("save","确认并保存","bl-primary")
					: button("preview","预览并保存","bl-primary")}</div></footer>`);
			root.find(".bl-scroll").scrollTop(oldTop);
			root.find('[data-bulk-action="preview"]').prop("disabled", !changed.length || needsReload);
			root.find('[data-bulk-action="save"]').prop("disabled", needsReload);
			root.find('[data-bulk-action="apply-common"]').prop("disabled", !selectedCount);
			root.find('[data-bulk-action="pick-visible"]').prop("disabled", !visibleGroups.length);
			for (const group of visibleGroups.filter(g => g.second)) updateRest(group, root.find(`[data-bulk-group="${group.id}"]`));
		}

		function checkPreview() {
			issues.clear();
			const identities = new Map();
			for (const row of rows.filter(complete)) {
				identities.set(JSON.stringify([row.item_code, reference(row)]), [row.manufactured_on, row.expires_on].join("|"));
			}
			for (const group of selectedGroups()) {
				for (const lot of [group.lot, group.second].filter(Boolean)) {
					if (!lot.manufactured_on || !lot.expires_on || (lot.lot_source === upstream && !lot.lot_number.trim())) {
						issues.set(group.id, "请填齐适用的批号、生产日期和有效期。");
						break;
					}
					if (lot.expires_on < lot.manufactured_on) {
						issues.set(group.id, "有效期不能早于生产日期。");
						break;
					}
					if (lot.reuse_row || lot.lot_source === upstream) {
						const key = JSON.stringify([group.code, lot.lot_number.trim()]);
						const pair = [lot.manufactured_on, lot.expires_on].join("|");
						if (identities.has(key) && identities.get(key) !== pair) issues.set(group.id, "同一食材、同一批号的生产日期和有效期须一致。");
						identities.set(key, pair);
					}
				}
				if (group.second) {
					const count = Number(group.firstQuantity);
					if (!(count > 0 && count < Number(group.lines[0].quantity))) issues.set(group.id, "第一批数量须大于零且小于原行数量。");
					const [a, b] = [group.lot, group.second];
					if ((a.reuse_row || a.lot_source === upstream) && (b.reuse_row || b.lot_source === upstream) &&
						a.lot_number.trim() === b.lot_number.trim()) issues.set(group.id, "拆开的两批须使用不同的实际批次。");
				}
			}
			if (issues.size) {
				search = date = "";
				error = `${issues.size} 组资料需要核对。请查看表中标出的食材。`;
			} else {
				error = "";
				phase = "preview";
			}
			render();
			root.find(".bl-scroll").scrollTop(0);
			root.find(".bl-invalid").first()[0]?.scrollIntoView({block: "nearest"});
		}

		async function reload() {
			await frm.reload_doc();
			if (window.cur_frm !== frm || frm.doc.name !== name || !active(frm)) { needsReload = true; return false; }
			read();
			phase = "edit";
			commonNotice = "";
			needsReload = false;
			error = "";
			return true;
		}

		async function save() {
			const changes = selectedGroups().map(group => ({item_code: group.code, row_names: group.lines.map(row => row.name),
				lots: [{...group.lot, quantity: group.firstQuantity}, ...(group.second ? [group.second] : [])]}));
			root.find("button,input,select").prop("disabled", true);
			busy = true;
			let applied = false;
			try {
				const result = await frappe.call({method: endpoint, args: {name, modified: version, groups: changes},
					freeze: true, freeze_message: "正在统一保存配送批次"});
				applied = true;
				saved = result.message;
				await reload();
			} catch (response) {
				needsReload = applied || response?.exc_type === "TimestampMismatchError" ||
					response?.responseJSON?.exc_type === "TimestampMismatchError" || !response?.status;
				error = needsReload ? "请重新读取配送单并核对最新进度。" : "本次填写尚未保存，请按提示核对后重新保存。";
			} finally {
				busy = false;
				render();
			}
		}

		const at = element => groups.find(group => group.id === Number(element.closest("[data-bulk-group]")?.dataset.bulkGroup));
		const lotAt = element => at(element)[element.closest("[data-bulk-slot]").dataset.bulkSlot];
		root.on("input", "[data-bulk-field]", function () {
			lotAt(this)[this.dataset.bulkField] = this.value;
			at(this).edited = true;
			root.find('[data-bulk-action="preview"]').prop("disabled", needsReload);
			root.find(".bl-footer > span").text(`${selectedGroups().length} 组待保存`);
		}).on("input", "[data-bulk-quantity]", function () {
			const group = at(this);
			group.firstQuantity = this.value;
			updateRest(group, $(this.closest("[data-bulk-group]")));
		}).on("change", "[data-bulk-source]", function () {
			const group = at(this), slot = this.closest("[data-bulk-slot]").dataset.bulkSlot, previous = group[slot];
			if (this.value.startsWith("reuse:")) {
				const row = rows.find(item => item.name === this.value.slice(6) && complete(item));
				if (!row) return;
				group[slot] = {...fields(row), reuse_row: row.name};
			} else {
				group[slot] = {...blank(), lot_source: this.value, manufactured_on: previous.manufactured_on, expires_on: previous.expires_on};
			}
			group.edited = true;
			render();
		}).on("change", "[data-bulk-line]", function () {
			const group = at(this);
			if (this.checked) group.picked.add(this.dataset.bulkLine);
			else group.picked.delete(this.dataset.bulkLine);
		}).on("change", "[data-bulk-pick]", function () {
			const group = at(this);
			if (this.checked) checked.add(group.id);
			else checked.delete(group.id);
			const count = visible().filter(item => checked.has(item.id)).length;
			root.find('[data-bulk-action="apply-common"]').prop("disabled", !count);
			root.find(".bl-footer > span").text(`${selectedGroups().length} 组待保存${count ? " · 当前筛选已勾选 " + count + " 组" : ""}`);
		}).on("input change", "[data-bulk-common]", function () {
			common[this.dataset.bulkCommon] = this.value;
		}).on("change", "[data-bulk-date]", function () {
			date = this.value;
			render();
		}).on("input", "[data-bulk-search]", function () {
			const cursor = this.selectionStart;
			search = this.value;
			render();
			const input = root.find("[data-bulk-search]")[0];
			input.focus();
			input.setSelectionRange(cursor, cursor);
		}).on("click", "[data-bulk-action]", async function () {
			if (busy) return;
			const action = this.dataset.bulkAction, group = at(this);
			if (action === "preview") return checkPreview();
			if (action === "save" && !needsReload) return save();
			if (action === "single") {
				if (selectedGroups().length && !window.confirm("统一填写中有未保存的资料。确定切换吗？")) return;
				switching = true;
				dialog.hide();
				frappe.tjyDeliveryLots.open(frm);
				return;
			}
			if (action === "reload") {
				if (!window.confirm("重新读取会清除本窗口未保存的填写内容。继续吗？")) return;
				await reload();
			}
			if (action === "edit") phase = "edit";
			if (action === "details") {
				if (expanded.has(group.id)) expanded.delete(group.id);
				else expanded.add(group.id);
			}
			if (action === "split") {
				group.second = group.second ? null : blank();
				group.firstQuantity = "";
				if (group.second) group.edited = true;
			}
			if (action === "move") {
				const moved = group.lines.filter(row => group.picked.has(row.name));
				if (!moved.length || moved.length === group.lines.length) {
					error = "请勾选本组中属于另一批的部分明细。";
				} else {
					group.lines = group.lines.filter(row => !group.picked.has(row.name));
					group.picked.clear();
					groups.splice(groups.indexOf(group) + 1, 0, groupOf(moved, blank()));
					error = "";
				}
			}
			if (action === "pick-visible") {
				const matches = visible();
				const all = matches.every(item => checked.has(item.id));
				for (const item of matches) all ? checked.delete(item.id) : checked.add(item.id);
			}
			if (action === "apply-common") {
				const values = Object.entries(common).filter(([, value]) => value);
				error = values.length ? "" : "请选择批号来源或填写要共用的日期。";
				let updated = 0, reused = 0;
				if (values.length) {
					for (const selected of visible().filter(item => checked.has(item.id))) {
						for (const lot of [selected.lot, selected.second].filter(Boolean)) {
							if (lot.reuse_row) {
								reused++;
								continue;
							}
							const changes = values.filter(([key, value]) => lot[key] !== value);
							if (!changes.length) continue;
							if (common.lot_source && lot.lot_source !== common.lot_source) lot.lot_number = "";
							Object.assign(lot, Object.fromEntries(changes));
							selected.edited = true;
							issues.delete(selected.id);
							updated++;
						}
					}
				}
				commonNotice = values.length ? `已更新 ${updated} 批${reused ? " · 保留 " + reused + " 批复用资料" : ""}` : "";
			}
			render();
		});

		dialog.$wrapper.on("hide.bs.modal", event => {
			if (busy || (!switching && selectedGroups().length && !window.confirm("还有未保存的配送资料。确定关闭吗？"))) event.preventDefault();
		});
		read();
		render();
		dialog.show();
	}

	frappe.tjyDeliveryLots.openBulk = openBulk;
})();
