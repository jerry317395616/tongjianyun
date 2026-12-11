(() => {
	"use strict";
	const type = "Meal Planning Week";
	const states = {"全部":"all", "草稿":"draft", "待审核":"pending", "已审核":"approved", "已取消":"cancelled"};
	const views = new WeakMap();
	let current;
	const active = () => {
		const [view, doctype, mode] = frappe.get_route();
		return view === "List" && doctype === type && (!mode || mode === "List");
	};
	const esc = value => frappe.utils.escape_html(String(value ?? ""));
	const icon = name => frappe.utils.icon(name, "sm");
	const fmt = date => date ? String(date).slice(0, 10).replaceAll("-", ".") : "—";

	function setup(list) {
		const root = document.createElement("section");
		root.className = "wm-list";
		root.setAttribute("aria-label", "自定义周食谱列表");
		list.page.main.prepend(root);
		root.innerHTML = `<header class="wm-head"><div><div class="wm-path">膳食与食堂 <span>/</span> 食谱编排</div><h1>自定义周食谱</h1></div>
			<button type="button" class="wm-primary" data-new>${icon("plus")} 新建周食谱</button></header>
			<div class="wm-panel"><nav class="wm-tabs" aria-label="审核状态"></nav>
			<form class="wm-filters"><label class="wm-search">${icon("search")}<input type="search" name="search" placeholder="搜索食谱名称" aria-label="搜索食谱名称"></label>
			<select name="canteen" aria-label="食堂"><option value="">全部食堂</option></select>
			<div class="wm-dates"><span>周起始日</span><input type="date" name="start" aria-label="周起始日范围起"><span>至</span><input type="date" name="end" aria-label="周起始日范围止"></div>
			<button type="button" class="wm-link" data-reset>重置</button></form>
			<div class="wm-scroll" tabindex="0" role="region" aria-label="周食谱记录"><table><thead><tr>
			${["周食谱名称","供餐周","食堂","编排进度","状态","更新时间","操作"].map(h=>`<th scope="col">${h}</th>`).join("")}
			</tr></thead><tbody></tbody></table><div class="wm-message" role="status"></div></div>
			<footer><span class="wm-total"></span><div class="wm-pages"><select aria-label="每页记录数" data-size>
			${[8,20,50].map(n=>`<option value="${n}">每页 ${n} 条</option>`).join("")}</select>
			<nav aria-label="页码"></nav></div></footer></div>`;
		const form = root.querySelector("form");
		const v = {root, list, form, q:{status:"全部",page:1,limit:8}, seq:0};
		views.set(list,v);
		const apply = () => {
			clearTimeout(v.timer);
			if (form.start.value && form.end.value && form.start.value > form.end.value) {
				form.end.setCustomValidity("结束日期不能早于开始日期"); form.end.reportValidity(); return;
			}
			form.end.setCustomValidity("");
			Object.assign(v.q, Object.fromEntries(new FormData(form)), {page:1});
			load(v);
		};
		form.addEventListener("submit", e=>{e.preventDefault();apply();});
		form.addEventListener("input", e=>{
			form.end.setCustomValidity("");
			if (e.target.name==="search") {clearTimeout(v.timer);v.timer=setTimeout(apply,220);}
		});
		form.addEventListener("change", e=>{if (e.target.name!=="search") apply();});
		root.querySelector("[data-size]").onchange = e=>{v.q.limit=Number(e.target.value);v.q.page=1;load(v);};
		root.addEventListener("click", e=>{
			const b=e.target.closest("button");
			if (!b || b.disabled) return;
			if (b.hasAttribute("data-new")) {
				const id=form.canteen.value, site=v.data?.sites.find(s=>s.name===id);
				frappe.new_doc(type,site?{company:site.company,custom_tjy_canteen:site.name}:{});
			} else if (b.hasAttribute("data-reset")) {
				form.reset(); v.q.status="全部"; apply();
			} else if (b.dataset.status) {
				v.q.status=b.dataset.status; v.q.page=1; load(v);
			} else if (b.dataset.page) {
				v.q.page=Number(b.dataset.page); load(v);
			} else if (b.hasAttribute("data-retry")) load(v);
		});
		return v;
	}

	function render(v, data) {
		const {root, q}=v;
		const site=v.form.canteen;
		site.innerHTML='<option value="">全部食堂</option>';
		for (const s of data.sites) site.add(new Option(s.canteen_name || s.name,s.name));
		site.value=q.canteen || "";
		root.querySelector(".wm-tabs").innerHTML=Object.keys(states).map(s=>
			`<button type="button" data-status="${s}" aria-pressed="${q.status===s}">${s} <b>${data.counts[s]}</b></button>`).join("");
		root.querySelector("tbody").innerHTML=data.rows.map(r=>{
			const link=esc(frappe.utils.get_form_link(type,r.name));
			return `<tr><td><a class="wm-title" href="${link}">${icon("file-text")}<span>${esc(r.title)}</span></a></td>
				<td>${fmt(r.start)} – ${fmt(r.end).slice(String(r.start).slice(0,4)===String(r.end).slice(0,4)?5:0)}</td>
				<td>${esc(r.canteen || "未指定")}</td><td><div class="wm-progress" title="已编排及已确认停餐的餐次">
				<span>${r.done} / ${r.slots}</span><progress value="${r.done}" max="${r.slots || 1}"></progress></div></td>
				<td><span class="wm-badge ${states[r.status]}">${r.status}</span></td>
				<td><time title="${esc(r.modified)}">${esc(String(r.modified).slice(5,16))}</time></td>
				<td><a class="wm-action" href="${link}">${r.editable?"继续编排":"查看"}</a></td></tr>`;
		}).join("");
		root.querySelector(".wm-message").textContent=data.rows.length ? "" :
			(q.search||q.canteen||q.start||q.end||q.status!=="全部"||v.list.get_filters_for_args().length ? "没有符合条件的周食谱" : "暂无周食谱");
		root.querySelector(".wm-total").textContent="共 "+data.total+" 条周食谱";
		const pageButton=(p,label,disabled=false)=>`<button type="button" data-page="${p}" aria-label="${label==="‹"?"上一页":label==="›"?"下一页":"第 "+p+" 页"}" ${label===p && p===data.page?'aria-current="page"':""} ${disabled?"disabled":""}>${label}</button>`;
		const first=Math.max(1, Math.min(data.page-1,data.pages-2));
		const pages=Array.from({length:Math.min(3,data.pages)},(_,i)=>pageButton(first+i,first+i));
		root.querySelector(".wm-pages nav").innerHTML=[pageButton(data.page-1,"‹",data.page===1),...pages,pageButton(data.page+1,"›",data.page===data.pages)].join("");
		root.querySelector(".wm-scroll").scrollTop=0;
	}

	async function load(v) {
		const seq=++v.seq;
		v.root.setAttribute("aria-busy","true");
		try {
			const data=await frappe.xcall("tongjianyun.weekly_menu_list.board",{...v.q,filters:v.list.get_filters_for_args()});
			if (v!==current || seq!==v.seq) return;
			v.data=data; v.q.page=data.page; render(v,data);
		} catch (error) {
			if (v!==current || seq!==v.seq) return;
			v.root.querySelector("tbody").replaceChildren();
			v.root.querySelector(".wm-total").textContent="";
			v.root.querySelector(".wm-pages nav").replaceChildren();
			v.root.querySelector(".wm-message").innerHTML='周食谱加载失败 <button type="button" data-retry>重试</button>';
			console.error(error);
		} finally {if(seq===v.seq) v.root.removeAttribute("aria-busy");}
	}

	function fit() {
		if (!current) return;
		const root=current.root;
		root.style.height=Math.max(280,window.innerHeight-root.getBoundingClientRect().top-8)+"px";
	}
	function detach() {
		if (!current) return;
		current.seq++;clearTimeout(current.timer);
		current.root.hidden=true;
		current.list.page.wrapper.removeClass("wm-list-page");
		current.list.page.main.removeClass("wm-list-host");
		window.removeEventListener("resize",fit);
		current=null;
	}
	async function refresh(list) {
		if (!active()) return;
		const css="/assets/tongjianyun/css/weekly_menu_list.css";
		await frappe.assets.load_asset(css,css+"?v=20261211.1");
		if (!active()) return;
		if (current && current.list!==list) detach();
		const v=views.get(list)||setup(list);
		current=v; v.root.hidden=false;
		list.page.wrapper.addClass("wm-list-page"); list.page.main.addClass("wm-list-host");
		v.root.querySelector("[data-new]").hidden=!list.can_create || !!frappe.boot.read_only;
		const filters=JSON.stringify(list.get_filters_for_args());
		if (filters!==v.filters) {v.q.page=1;v.filters=filters;}
		window.addEventListener("resize",fit);
		fit(); requestAnimationFrame(fit);
		await load(v);
	}
	frappe.router.on("change",()=>{if(!active()) detach();});
	frappe.tjyWeeklyMenuList={refresh};
})();
