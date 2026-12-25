(() => {
	const TYPE = "Tongjianyun Food Sample";
	const views = new WeakMap();
	const active = () => frappe.get_route()[0] === "List" && frappe.get_route()[1] === TYPE;
	const api = (method, args) => frappe.xcall("tongjianyun.canteen_ops.food_sample_board." + method, args, "POST");
	const esc = value => frappe.utils.escape_html(String(value ?? ""));
	const icon = name => frappe.utils.icon(name, "sm");
	const button = (action, label, cls = "", attr = "") =>
		`<button type="button" data-action="${action}" class="db-btn ${cls}" ${attr}>${label}</button>`;
	const disabled = condition => condition ? "disabled" : "";
	const stamp = value => value ? String(value).slice(0, 16) : "—";
	const number = n => new Intl.NumberFormat("zh-CN", {maximumFractionDigits:2}).format(n);
	const tones = {"留样中":"green", "待处置":"orange", "已处置":"neutral", "草稿":"blue", "待核对":"orange"};
	const badge = (value, tone) => `<span class="fs-badge ${tone || tones[value] || "neutral"}">${esc(value)}</span>`;
	function photoURL(url) {
		if (!url) return "";
		try {
			const target = new URL(url, location.origin);
			return target.protocol === "https:" || (target.origin === location.origin && target.protocol === "http:") ? target.href : "";
		} catch { return ""; }
	}
	function thumb(row) {
		const url = photoURL(row.dish_image) || photoURL(row.photo);
		return `<span class="fs-thumb">${url ? `<img alt="" src="${esc(url)}" loading="lazy">` : icon("cooking-pot")}</span>`;
	}
	function remaining(row) {
		if (row.seconds == null) return "";
		if (row.seconds <= 0) return "已到期";
		const minutes = Math.ceil(row.seconds / 60);
		if (minutes <= 60) return "剩余 " + minutes + " 分钟";
		const hours = Math.ceil(minutes / 60);
		return hours <= 48 ? "剩余 " + hours + " 小时" : "剩余 " + Math.floor(hours / 24) + " 天 " + hours % 24 + " 小时";
	}
	const mealTone = m => ({"早餐":"amber", "早点":"amber", "午餐":"green", "午点":"purple", "晚餐":"blue"})[m];
	const toForm = name => frappe.set_route("Form", TYPE, name);
	const writable = v => v.data.write && !frappe.boot.read_only;
	const canCreate = v => v.data.create && !frappe.boot.read_only;
	const filtered = v => v.data.rows.filter(r => v.tab === "全部" || r.state === v.tab);
	const selection = v => filtered(v).filter(r => v.selected.has(r.name));
	const head = () => `<header class="db-drawer-head"><strong>${icon("briefcase")} 留样详情</strong>${button("close", "×", "db-close", 'aria-label="关闭留样详情"')}</header>`;

	function mount(list) {
		const root = document.createElement("section");
		root.className = "db-board po-board fs-board";
		root.setAttribute("aria-label", "食品留样");
		list.page.main.prepend(root);
		root.innerHTML = `<div class="po-top"><div class="po-path">今日供餐 <span>/</span> <strong>食品留样</strong></div><div data-tools></div></div>
			<header class="fs-title"><div>${icon("cooking-pot")}<h2>食品留样</h2><span>今日供餐</span></div><p>按餐次留存食品样品，核对保存期限，记录到期处置。</p></header>
			<div class="fs-metrics"></div><div class="fs-filters"><nav aria-label="留样状态"></nav><label>${icon("calendar-days")}<input type="date" aria-label="供餐日期" data-day></label></div>
			<div class="fs-scope" hidden></div><div class="fs-content" aria-live="polite">正在读取食品留样…</div><footer class="fs-foot"></footer>
			<aside class="db-drawer po-drawer fs-drawer" aria-label="留样详情" tabindex="-1" hidden></aside>`;
		const v = {list, root, $:$(root), tools:$(root).find("[data-tools]"), tab:"全部", scope:"date", page:0, size:10,
			selected:new Set(), seq:0, detailSeq:0, auto:true};
		views.set(list, v);
		const click = e => { e.preventDefault(); run(v, e.currentTarget).catch(console.error); };
		const wrapper = list.page.wrapper;
		const actions = wrapper?.find(".page-head .page-actions").first(), title = wrapper?.find(".page-head .page-title").first();
		if (actions?.length && title?.length) {
			v.tools.addClass("po-head-tools").prependTo(actions).on("click", "[data-action]", click);
			v.$.find(".po-path").addClass("po-head-path").appendTo(title);
			v.$.find(".po-top").remove();
		}
		v.$.on("click", "[data-action]", click)
			.on("click", "tr[data-name]", e => {if (!e.target.closest("button,input,label")) open(v, e.currentTarget.dataset.name);})
			.on("change", "[data-day]", e => {if (e.target.value) {v.day = e.target.value; v.detached = true; changeScope(v, "date");}})
			.on("change", "[data-size]", e => {v.size = Number(e.target.value); v.page = 0; render(v);})
			.on("change", "[data-select],[data-all]", e => {
				const input = e.target, names = input.hasAttribute("data-all") ? v.pageRows.map(r => r.name) : [input.value];
				for (const name of names) input.checked ? v.selected.add(name) : v.selected.delete(name);
				updateFoot(v);
			})
			.on("keydown", ".fs-drawer", e => {if (e.key === "Escape" && !document.querySelector(".modal.show")) close(v, true);});
		return v;
	}

	function changeScope(v, scope) {
		v.scope = scope; v.tab = "全部"; v.page = 0; v.selected.clear(); close(v); return load(v);
	}
	async function load(v) {
		const seq = ++v.seq;
		clearTimeout(v.timer);
		const original = v.list.get_filters_for_args() || [];
		const key = JSON.stringify(original);
		if (v.nativeKey !== undefined && key !== v.nativeKey) {v.detached = false; v.day = null; v.scope = "date"; v.tab = "全部"; v.page = 0; v.selected.clear();}
		v.nativeKey = key;
		const native = v.detached ? original.filter(f => !["meal_day","external_handover","meal_date","meal_type"].includes(f[1])) : original;
		const day = native.find(f => f[1] === "meal_date" && f[2] === "=")?.[3];
		try {
			const data = await api("board", {day:v.day || day || null, scope:v.scope, filters:native});
			if (seq !== v.seq || !active()) return;
			v.day = data.day; v.data = data;
			v.selected = new Set(filtered(v).filter(r => v.selected.has(r.name)).map(r => r.name));
			v.$.find("[data-day]").val(v.day);
			const print = data.printable ? button("scan", icon("scan-line") + " 扫码打印标签") : "";
			v.tools.html(print + (data.exportable ? button("export", icon("download") + " 留样台账导出") : ""));
			drawMetrics(v); render(v);
			const rows = filtered(v);
			const target = rows.find(r => r.name === v.name) || (v.auto && innerWidth >= 1400 ? v.pageRows[0] : null);
			if (target) await open(v, target.name, false);
			else close(v);
			if (active() && seq === v.seq) v.timer = setTimeout(() => {if (active() && !document.hidden) load(v);}, 60000);
		} catch (err) {
			if (seq === v.seq && active()) {
				close(v); v.data = null; v.tools.empty(); v.$.find(".fs-metrics,.fs-foot,.fs-filters nav,.fs-scope").empty();
				v.$.find(".fs-content").html(button("reload", "重新读取留样台账"));
			}
			console.error(err);
		}
	}
	function drawMetrics(v) {
		const d = v.data;
		const card = (action, label, value, symbol, color, hint) =>
			button(action, `<i>${icon(symbol)}</i><span><small>${label}</small><strong>${value} <em>条</em></strong></span>`,
				"fs-metric " + color, `title="${esc(hint)}"`);
		v.$.find(".fs-metrics").html(
			card("required", (d.day === d.today ? "今日" : "当日") + "需留样", d.required?.length ?? "—", "calendar-days", "green", "按已确认供餐、接收交接及食堂规则核对成品")
			+ card("due", "待处置", d.totals.due, "triangle-alert", "orange", "查看各供餐日期已到期的留样")
			+ card("soon", "即将到期 <small>（24小时内）</small>", d.totals.soon, "clock", "red", "查看未来 24 小时内到期的留样")
			+ (canCreate(v) ? button("new", icon("plus") + " 新增留样", "primary fs-new") : "")
		);
		const scope = v.$.find(".fs-scope");
		scope.prop("hidden", v.scope === "date").html(v.scope === "date" ? "" :
			(v.scope === "due" ? "全部供餐日期 · 已到期且待处置" : "全部供餐日期 · 24 小时内到期") + button("date", "返回所选日期", "db-link"));
	}
	function render(v) {
		const rows = filtered(v), d = v.data, pages = Math.max(1, Math.ceil(rows.length / v.size));
		v.page = Math.min(Math.max(0, v.page), pages - 1);
		v.pageRows = rows.slice(v.page * v.size, (v.page + 1) * v.size);
		const tabs = ["全部", "留样中", "待处置", "已处置", ...["草稿","待核对","已取消"].filter(s => d.rows.some(r => r.state === s))];
		v.$.find(".fs-filters nav").html(tabs.map(s => button("tab", `${s} <b>${s === "全部" ? d.rows.length : d.rows.filter(r => r.state === s).length}</b>`,
			v.tab === s ? "on" : "", `data-state="${s}" aria-pressed="${v.tab === s}"`)).join(""));
		v.$.find(".fs-content").html(`<div class="fs-scroll"><table><thead><tr><th><input type="checkbox" data-all aria-label="选择本页留样"></th>
			<th>食品名称</th><th>餐次</th><th>留样量</th><th>存放位置</th><th>到期时间</th><th>状态</th><th>操作</th></tr></thead><tbody>${
			v.pageRows.map(r => `<tr data-name="${esc(r.name)}" aria-selected="${r.name === v.name}"><td><input type="checkbox" data-select value="${esc(r.name)}" aria-label="选择${esc(r.title)}"></td>
			<td><div class="fs-food">${thumb(r)}<b>${esc(r.title)}</b></div></td><td>${badge(r.meal_type, mealTone(r.meal_type))}</td>
			<td>${number(r.weight)} g</td><td>${esc(r.storage_location || "—")}</td><td><strong>${stamp(r.dispose_after)}</strong>
			<small class="${r.seconds != null && r.seconds <= 86400 ? "urgent" : ""}">${remaining(r)}</small></td><td>${badge(r.state)}</td>
			<td>${button("open", "查看 ›", "", `data-name="${esc(r.name)}"`)}</td></tr>`).join("")}</tbody></table></div>
			${rows.length ? "" : '<div class="fs-empty">当前范围暂无留样记录</div>'}`);
		updateFoot(v);
	}
	function updateFoot(v) {
		const picked = selection(v);
		v.$.find("[data-select]").each((_, el) => {el.checked = v.selected.has(el.value);});
		const all = v.$.find("[data-all]")[0], count = v.pageRows.filter(r => v.selected.has(r.name)).length;
		all.checked = count > 0 && count === v.pageRows.length; all.indeterminate = count > 0 && !all.checked; all.disabled = !v.pageRows.length;
		const pages = Math.max(1, Math.ceil(filtered(v).length / v.size));
		v.$.find(".fs-foot").html(`<div><b>已选择 ${picked.length} 项</b>
			${writable(v) ? button("bulk-dispose", icon("trash-2") + " 批量处置", "", disabled(!picked.length || picked.length > 50 || picked.some(r => r.state !== "待处置"))) : ""}
			${v.data.printable ? button("bulk-print", icon("printer") + " 打印标签", "", disabled(!picked.length || picked.length > 50 || picked.some(r => r.docstatus !== 1))) : ""}</div>
			<div><select data-size aria-label="每页条数">${[10,20,50].map(n => `<option value="${n}" ${n === v.size ? "selected" : ""}>每页 ${n} 条</option>`).join("")}</select>
			${button("prev", "‹", "", 'aria-label="上一页" ' + disabled(!v.page))}<span class="fs-page">${v.page + 1} / ${pages}</span>
			${button("next", "›", "", 'aria-label="下一页" ' + disabled(v.page + 1 >= pages))}</div>`);
	}

	function close(v, manual = false) {
		v.detailSeq++; v.name = null; v.detail = null;
		v.$.removeClass("db-open").find(".fs-drawer").prop("hidden", true).empty();
		v.$.find("tr[aria-selected=true]").attr("aria-selected", "false");
		v.list.page.wrapper?.removeClass("fs-detail-open");
		if (manual) {v.auto = false; if (v.opener?.isConnected) v.opener.focus({preventScroll:true});}
	}
	async function open(v, name, focus = true) {
		const seq = ++v.detailSeq;
		if (focus) v.opener = document.activeElement;
		v.name = name; v.detail = null;
		v.$.find("tr[data-name]").each((_, el) => el.setAttribute("aria-selected", String(el.dataset.name === name)));
		const pane = v.$.addClass("db-open").find(".fs-drawer").prop("hidden", false).html(head() + '<div class="db-drawer-body">正在读取留样详情…</div>');
		v.list.page.wrapper?.addClass("fs-detail-open");
		if (focus) pane[0].focus({preventScroll:true});
		try {
			const detail = await api("detail", {name});
			if (seq !== v.detailSeq || !active()) return;
			v.detail = detail; drawDetail(v, pane);
		} catch (err) {
			if (seq === v.detailSeq) pane.html(head() + button("retry-detail", "重新读取详情"));
			console.error(err);
		}
	}
	function drawDetail(v, pane) {
		const r = v.detail;
		const fact = (label, val, symbol) => `<div>${icon(symbol)}<dt>${label}</dt><dd>${esc(val)}</dd></div>`;
		const timeline = (label, info, pending = false) => `<li class="${pending ? "pending" : ""}"><strong>${esc(label)}</strong><small>${esc(info)}</small></li>`;
		const photos = r.photos.map(photoURL).filter(Boolean);
		pane.html(head() + `<div class="db-drawer-body"><div class="fs-identity">${thumb(r)}<div><h2>${esc(r.title)} ${badge(r.state)}</h2>
			<small>${esc(r.site)} · ${esc(r.name)}</small></div></div>
			<dl class="fs-facts">${fact("供餐日期", r.meal_date, "calendar-days")}${fact("餐次", r.meal_type, "utensils")}
			${fact("留样量", number(r.weight) + " g", "package")}${fact("留样时长", r.hours == null ? "—" : number(r.hours) + " 小时", "clock")}
			${fact("存放位置", r.storage_location || "—", "archive")}<div class="fs-deadline">${icon("alarm-clock")}<dt>到期时间</dt>
			<dd>${stamp(r.dispose_after)} ${remaining(r) ? badge(remaining(r), r.seconds <= 86400 ? "orange" : "neutral") : ""}</dd></div></dl>
			<section><h3>留样图片</h3><div class="fs-photos">${photos.map((url,i) => `<a href="${esc(url)}" target="_blank" rel="noopener" aria-label="查看留样照片 ${i+1}"><img src="${esc(url)}" alt="留样照片 ${i+1}"></a>`).join("") || "<small>暂无留样照片</small>"}</div></section>
			<section><h3>处置记录</h3><ol class="fs-history">${timeline("创建留样记录", stamp(r.creation) + "　" + r.creator)}
			${r.docstatus === 1 ? timeline("已登记留样", stamp(r.sampled_at) + "　" + (r.person || "")) : ""}
			${timeline("到期处置", r.disposed_at ? stamp(r.disposed_at) + "　" + (r.disposal_note || "") : r.state === "草稿" ? "待提交留样" : r.state === "待处置" ? "已到期，待记录实际处置" : "尚未处置", !r.disposed_at)}</ol></section>
			${r.remarks ? `<section><h3>备注</h3><p>${esc(r.remarks)}</p></section>` : ""}</div>
			<footer class="db-drawer-actions">${button("form", icon(r.editable ? "pencil" : "file-text") + (r.editable && writable(v) ? " 编辑" : " 查看原单"))}
			${r.printable ? button("print", icon("printer") + " 打印标签") : ""}
			${writable(v) && r.docstatus === 1 && !r.disposed_at ? button("dispose", icon("trash-2") + " 标记处置", "primary",
				r.disposable ? "" : 'disabled title="达到保留期限后可处置"') : ""}</footer>`);
	}
	function newSample(v, source) {
		const data = v.data;
		if (!data || data.day !== v.day) return frappe.msgprint("供餐日期已变化，请等留样记录加载完成。");
		if (source) return frappe.tjyNewSample(data.day, [source]);
		const available = (data.sources || []).filter(r => r.confirmed);
		const pending = (data.sources || []).filter(r => !r.confirmed);
		if (!available.length && pending.length) return frappe.msgprint("所选日期暂无已确认实供的餐次，请先在逐餐供餐中核对实供人数。");
		return frappe.tjyNewSample(data.day, available, pending);
	}
	function showRequired(v) {
		const items = v.data.required;
		if (!items) return frappe.msgprint("当前账号没有可核对的供餐来源。");
		const content = items.map((r, i) => `<tr><td>${esc(r.title)}<small>${esc(r.site)}</small></td>
			<td>${esc(r.meal_type)}</td><td>${badge(r.submitted ? "已留样" : r.record ? "草稿" : "待留样", r.submitted ? "green" : "orange")}</td>
			<td>${r.record || canCreate(v) ? button("required-row", r.record ? "查看" : "登记", "", "data-index="+i) : ""}</td></tr>`).join("");
		const dlg = new frappe.ui.Dialog({title:v.day+" 应留样清单", size:"large", fields:[{fieldtype:"HTML",fieldname:"items",
			options:`<div class="fs-required"><p>按已确认的实际供餐与园外接收记录核对，已留样 ${items.filter(r => r.submitted).length} / ${items.length} 条。</p>
			${items.length ? "<table><thead><tr><th>食品名称</th><th>餐次</th><th>登记状态</th><th>操作</th></tr></thead><tbody>"+content+"</tbody></table>" : "<p>当日暂无可见的应留样成品。</p>"}</div>`}]});
		dlg.$wrapper.on("click", "[data-action=required-row]", e => {
			const r = items[Number(e.currentTarget.dataset.index)]; dlg.hide();
			if (r.record) return open(v, r.record); return newSample(v, r);
		});
		dlg.show();
	}
	function dispose(v, names) {
		if (!names.length) return;
		const dlg = new frappe.ui.Dialog({title:"记录实际处置", fields:[
			{fieldtype:"HTML",fieldname:"count",options:`<p>本次将处置 ${names.length} 份到期留样。</p>`},
			{fieldtype:"Small Text",fieldname:"reason",label:"处置说明",reqd:1}],
			primary_action_label:"确认处置", async primary_action({reason}) {
				if (dlg.working) return;
				dlg.working = true; dlg.disable_primary_action();
				try {
					await api("dispose", {names, reason}); dlg.hide(); v.selected.clear();
					frappe.show_alert({message:"已记录 "+names.length+" 份留样的处置结果", indicator:"green"}); await load(v);
				} finally {dlg.working = false; dlg.enable_primary_action();}
			}});
		dlg.show();
	}
	function scan(v) {
		const parse = value => {
			const raw = String(value || "").trim();
			if (/^MEAL-SAMPLE-[\w-]+$/i.test(raw)) return raw.toUpperCase();
			try {
				const url = new URL(raw, location.origin), path = decodeURIComponent(url.pathname + url.hash);
				const match = path.match(/(?:tongjianyun-food-sample|Tongjianyun Food Sample)\/(MEAL-SAMPLE-[\w-]+)\/?$/i);
				if (match) return match[1].toUpperCase();
			} catch { /* The scanned value was not a label URL. */ }
			return null;
		};
		const print = code => {
			const name = parse(code);
			if (!name) return frappe.msgprint("请扫描食品留样标签上的二维码，或输入留样单号。");
			dlg.hide(); return frappe.tgyCanteenPrintLabels(TYPE, [name]);
		};
		const dlg = new frappe.ui.Dialog({title:"扫码打印留样标签", fields:[
			{fieldtype:"Data",fieldname:"code",label:"留样二维码或单号",reqd:1,description:"可使用扫码枪，或输入 MEAL-SAMPLE 单号。"}],
			primary_action_label:"打印标签", primary_action:({code}) => print(code)});
		dlg.fields_dict.code.$input.on("keydown", e => {if(e.key === "Enter") {e.preventDefault();e.stopPropagation();print(e.target.value);}});
		if (navigator.mediaDevices?.getUserMedia && frappe.ui.Scanner) {
			dlg.set_secondary_action_label("摄像头扫码");
			dlg.set_secondary_action(() => new frappe.ui.Scanner({dialog:true,multiple:false,on_scan:r => {
				if (r?.decodedText) dlg.set_value("code", r.decodedText);
			}}));
		}
		dlg.show();
	}
	function exportLedger(v) {
		const rows = selection(v).length ? selection(v) : filtered(v);
		if (!rows.length) return frappe.msgprint("当前没有可导出的留样记录。");
		const csv = [["留样单号","食品名称","园所","食堂","供餐日期","餐次","留样量（克）","存放位置","留样时间","到期时间","状态","留样人","实际处置时间","处置说明"],
			...rows.map(r => [r.name,r.title,r.company,r.site,r.meal_date,r.meal_type,r.weight,r.storage_location,r.sampled_at,r.dispose_after,r.state,r.operator,r.disposed_at,r.disposal_note])];
		const cell = val => {let s = String(val ?? ""); if (/^[=+@\-\t\r]/.test(s)) s = "'" + s; return '"' + s.replaceAll('"','""') + '"';};
		const url = URL.createObjectURL(new Blob(["\uFEFF", csv.map(row => row.map(cell).join(",")).join("\r\n")], {type:"text/csv;charset=utf-8"}));
		const link = document.createElement("a"); link.href = url; link.download = (v.scope === "date" ? v.day : v.scope === "due" ? "待处置" : "即将到期") + "-食品留样台账.csv";
		link.click(); setTimeout(() => URL.revokeObjectURL(url), 1500);
	}
	async function run(v, el) {
		switch (el.dataset.action) {
			case "reload": return load(v);
			case "date": case "due": case "soon": return changeScope(v, el.dataset.action);
			case "required": return showRequired(v);
			case "tab":
				v.tab = el.dataset.state; v.page = 0; v.selected.clear(); render(v);
				if (v.name && !filtered(v).some(r => r.name === v.name)) close(v);
				return;
			case "prev": case "next":
				v.page += el.dataset.action === "prev" ? -1 : 1; render(v);
				if (v.name && v.pageRows.length) await open(v, v.pageRows[0].name, false);
				return;
			case "close": return close(v,true);
			case "open": return open(v, el.dataset.name);
			case "retry-detail": return open(v, v.name);
			case "new": return newSample(v);
			case "form": return toForm(v.name);
			case "dispose": return dispose(v,[v.name]);
			case "bulk-dispose": return dispose(v, selection(v).map(r => r.name));
			case "print": return frappe.tgyCanteenPrintLabels(TYPE,[v.name]);
			case "bulk-print": return frappe.tgyCanteenPrintLabels(TYPE, selection(v).map(r => r.name));
			case "scan": return scan(v);
			case "export": return exportLedger(v);
		}
	}
	async function refresh(list) {
		const assets = ["delivery_board", "meal_purchase_order_list", "food_sample_board"].map(name => {
			const path = "/assets/tongjianyun/css/" + name + ".css";
			return frappe.assets.load_asset(path, path + "?v=20261209.fs2");
		});
		if (!frappe.tgyCanteenPrintLabels) assets.push(frappe.require("/assets/tongjianyun/js/canteen_forms.js"));
		await Promise.all(assets);
		if (!active()) return;
		list.page.main.addClass("po-list-host"); list.page.wrapper?.addClass("po-list-page fs-list-page");
		return load(views.get(list) || mount(list));
	}
	frappe.tjySampleBoard = {refresh};
})();
