const tjyRecipeReviewRoute = "dish-recipe-review";
frappe.pages[tjyRecipeReviewRoute].on_page_load = (wrapper) => {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: "标准菜品配方审核", single_column: true });
	const esc = (s) => frappe.utils.escape_html(String(s ?? ""));
	const pending = "待审核", published = "已发布", pageSize = 20;
	const rpc = async (method, args) => (await frappe.call({
		method: "tongjianyun.recipe_publication." + method, type: "POST", args
	})).message;
	const $root = $(`<section class="tjy-pub">
		<div class="tjy-pub-panel"><div class="tjy-pub-tools">
			<div class="tjy-pub-tabs" role="group" aria-label="配方状态">
				<button type="button" data-state="待审核">待审核</button><button type="button" data-state="已发布">已发布</button>
			</div>
			<label>园所 <select class="form-control input-sm" aria-label="园所"></select></label>
			<input type="search" class="form-control input-sm tjy-pub-search" placeholder="搜索菜名或配方编号" aria-label="搜索菜名或配方编号">
		</div>
		<div class="tjy-pub-info" aria-live="polite"></div>
		<div class="tjy-pub-body"></div>
		<div class="tjy-pub-foot"><div class="tjy-pub-pages"><button class="btn btn-default btn-sm" data-prev>上一页</button>
			<span data-page></span><button class="btn btn-default btn-sm" data-next>下一页</button></div>
			<button class="btn btn-primary" data-publish>审核发布</button></div>
		</div></section>`).appendTo(page.main);
	const $org = $root.find("select"), $search = $root.find("input[type=search]");
	const $body = $root.find(".tjy-pub-body"), $info = $root.find(".tjy-pub-info");
	const $submit = $root.find("[data-publish]");
	const selected = new Set();
	let company = "", state = pending, rows = [], current = 0, visible = [], batchBusy = false, loading = false;
	let generation = 0, failure = "";
	const updateControls = () => {
		const total = visible.filter((r) => selected.has(r.name)).length;
		const all = $body.find("[data-all]")[0];
		if (all) {
			all.checked = visible.length > 0 && total === visible.length;
			all.indeterminate = total > 0 && total < visible.length;
		}
		$submit.text("审核发布（" + selected.size + " 份）").toggle(state === pending)
			.prop("disabled", !selected.size || batchBusy || loading);
	};
	function render() {
		const query = $search.val().trim().toLowerCase();
		const filtered = rows.filter((r) => (r.label + " " + r.name).toLowerCase().includes(query));
		const pages = Math.ceil(filtered.length / pageSize);
		current = Math.min(Math.max(0, pages - 1), current);
		visible = filtered.slice(current * pageSize, (current + 1) * pageSize);
		$root.find("[data-state]").each(function () {
			this.setAttribute("aria-pressed", String(this.dataset.state === state));
		});
		$org.add($search).add($root.find("[data-state]")).prop("disabled", batchBusy || loading);
		$root.find("[data-prev]").prop("disabled", loading || batchBusy || !current);
		$root.find("[data-next]").prop("disabled", loading || batchBusy || current + 1 >= pages);
		$root.find("[data-page]").text(pages ? (current + 1) + " / " + pages : "0 / 0");
		$info.text(loading ? "正在读取配方…" : failure || (!company ? ($org.children().length > 1 ? "请选择要审核的园所。" :
			"当前账号尚未分配可审核的园所。") : state + " · " + filtered.length + " 份配方"));
		if (!visible.length) {
			$body.empty();
			if (!loading && !failure && company) $("<p>", {class:"tjy-pub-empty"})
				.text(query ? "没有找到匹配的菜品或配方编号。" : (state === pending ? "本园目前没有待审核配方。" : "本园目前没有已发布的在用配方。")).appendTo($body);
			updateControls(); return;
		}
		const check = state === pending;
		$body.html(`<table><thead><tr>${check ? '<th class="tjy-pub-check"><input type="checkbox" data-all aria-label="全选本页配方"></th>' : ""}
			<th>菜品 / 配方版本</th><th>适用年龄</th><th>适用餐次</th><th>配方状态</th></tr></thead><tbody>` +
			visible.map((r, i) => {
				const details = r.ingredients.map((a) => `<tr><td>${esc(a.label)}</td><td>${esc(a.gross)} ${esc(__(a.uom))}</td>
					<td>${a.net ? esc(a.net) + " " + esc(__(a.uom)) : "未登记"}</td></tr>`).join("");
				return `<tr>${check ? '<td><input type="checkbox" data-choice="' + i + '" aria-label="选择 ' + esc(r.label) +
					'" ' + (selected.has(r.name) ? 'checked' : '') + '></td>' : ""}
					<td><button class="tjy-pub-dish" data-expand="${i}" aria-expanded="false">${esc(r.label)}</button>
					<small>${esc(r.name)}</small></td><td>${esc(r.age || "未填写")}</td><td>${esc(r.meals.join("、") || "全部餐次")}</td>
					<td><span class="indicator-pill ${check ? "orange" : "green"}">${state}</span></td></tr>
					<tr data-detail="${i}" hidden><td colspan="${check ? 5 : 4}"><div class="tjy-pub-detail"><strong>每份食材用量</strong>
					<table><thead><tr><th>食材</th><th>采购毛量</th><th>可食净量</th></tr></thead><tbody>${details}</tbody></table>
					${r.method ? "<p>做法　" + esc(r.method) + "</p>" : ""}${r.allergens ? "<p>过敏原　" + esc(r.allergens) + "</p>" : ""}</div></td></tr>`;
			}).join("") + "</tbody></table>");
		updateControls();
	}
	async function load(names = []) {
		const id = ++generation;
		loading = true; failure = ""; rows = []; selected.clear(); render();
		try {
			const data = await rpc("review_queue", {company: company || null, state});
			if (id !== generation) return;
			company = data.company || "";
			$org.empty();
			if (!company) $org.append(new Option("选择园所", ""));
			for (const c of data.companies) $org.append(new Option(c, c));
			$org.val(company); rows = data.recipes;
			const requested = new Set(names);
			for (const r of rows) if (state === pending && requested.has(r.name)) selected.add(r.name);
		} catch {
			if (id === generation) failure = "加载失败，请核对园所权限后刷新。";
		} finally {
			if (id === generation) { loading = false; render(); }
		}
	}
	page.add_inner_button("刷新", () => { if (!batchBusy) load(); });
	$root.on("click", "[data-state]", function () {
		if (state === this.dataset.state) return;
		state = this.dataset.state; current = 0; load();
	});
	$org.on("change", () => { company = $org.val(); current = 0; load(); });
	$search.on("input", () => { current = 0; selected.clear(); render(); });
	$root.on("click", "[data-prev]", () => { current--; render(); });
	$root.on("click", "[data-next]", () => { current++; render(); });
	$body.on("change", "[data-choice]", function () {
		const name = visible[Number(this.dataset.choice)].name;
		if (this.checked) selected.add(name); else selected.delete(name);
		updateControls();
	}).on("change", "[data-all]", function () {
		$body.find("[data-choice]").prop("checked", this.checked);
		for (const r of visible) { if (this.checked) selected.add(r.name); else selected.delete(r.name); }
		updateControls();
	}).on("click", "[data-expand]", function () {
		const detail = $body.find('[data-detail="' + this.dataset.expand + '"]')[0];
		detail.hidden = !detail.hidden; this.setAttribute("aria-expanded", String(!detail.hidden));
	});
	$submit.on("click", () => {
		if (batchBusy || loading) return;
		const chosen = rows.filter((r) => selected.has(r.name));
		if (!chosen.length) return;
		const dialog = new frappe.ui.Dialog({ title: "确认审核发布", fields: [{fieldname:"content",fieldtype:"HTML"}] });
		const $content = dialog.fields_dict.content.$wrapper;
		$("<strong>").text(company + " · " + chosen.length + " 份配方").appendTo($content);
		$("<p>", {class:"text-muted mt-2"}).text("发布后，这些配方可用于编排食谱。").appendTo($content);
		const $list = $("<ul>", {style:"max-height:38vh;overflow:auto"}).appendTo($content);
		for (const r of chosen) $("<li>").text(r.label + " · " + r.name).appendTo($list);
		const org = company;
		dialog.set_primary_action("确认发布", async () => {
			if (batchBusy) return;
			batchBusy = true; render(); dialog.get_primary_btn().prop("disabled",true);
			const results = [];
			try {
				for (let i = 0; i < chosen.length; i += 20) {
					dialog.get_primary_btn().text("正在发布 " + i + " / " + chosen.length);
					const chunk = chosen.slice(i, i + 20).map(({name, dish, modified, dish_signature}) => ({name, dish, modified, dish_signature}));
					try { results.push(...await rpc("publish_batch", {company:org, choices:chunk})); }
					catch {
						for (const r of chosen.slice(i)) results.push({name:r.name,status:"failed",reason:"请刷新核对发布状态后重试"});
						break;
					}
				}
				const ok = results.filter((r) => r.status === "published").length, skip = results.filter((r) => r.status === "skipped").length;
				$content.empty(); dialog.set_title("配方发布结果");
				$("<strong>").text("已发布 " + ok + " 份 · 已跳过 " + skip + " 份 · 需处理 " + (results.length-ok-skip) + " 份").appendTo($content);
				const labels = new Map(chosen.map((r) => [r.name, r.label]));
				for (const r of results.filter((r) => r.status !== "published"))
					$("<p>", {class:"mt-2"}).text(labels.get(r.name) + " · " + r.name + "　" + r.reason).appendTo($content);
				dialog.set_primary_action("完成", () => dialog.hide()); dialog.get_primary_btn().prop("disabled",false);
			} finally { batchBusy = false; await load(); }
		}); dialog.show();
	});
	wrapper.tjyShowReview = () => {
		if (batchBusy) return;
		const start = frappe.tjy_recipe_review_selection;
		delete frappe.tjy_recipe_review_selection;
		if (start) { company = start.company; state = pending; current = 0; $search.val(""); }
		return load(start?.names);
	};
};
frappe.pages[tjyRecipeReviewRoute].on_page_show = (wrapper) => wrapper.tjyShowReview();
