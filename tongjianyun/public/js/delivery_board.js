(function() {
	const type = "Tongjianyun Canteen Delivery", receiving = "Tongjianyun Canteen Receiving";
	const ns = "tongjianyun.canteen_ops.", boards = new WeakMap();
	const tabNames = ["全部", "待接单", "备货中", "配送中", "已送达", "未验收", "待验收", "验收中", "已验收", "验收有异常"];
	const next = {"待接单":["已接单","确认接单"], "已接单":["备货","登记备货"], "备货":["分拣","登记分拣"],
		"分拣":["配送","开始配送"], "配送":["到货","确认送达"]};
	const cards = [["待接单","layers"],["备货 / 配送中","truck"],["待验收","clipboard"],["异常待处理","warning"]];
	const escape = value => String(value ?? "").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
	const icon = name => frappe.utils.icon(name,"sm");
	const btn = (action,label,style="",attrs="") => `<button type="button" class="db-btn ${style}" data-do="${action}" ${attrs}>${label}</button>`;
	const badge = text => `<span class="db-badge ${({"待接单":"amber","待验收":"amber","备货中":"blue","配送中":"blue","验收中":"blue","已送达":"green","已验收":"green","验收有异常":"red","已拒接":"red"})[text] || ""}">${escape(text)}</span>`;
	const options = (values, blank) => `<option value="">${blank}</option>` + values.map(v=>`<option>${escape(v)}</option>`).join("");
	const api = (method,args={},type="POST") => frappe.xcall(ns+method,args,type);
	const endpoint = (method,args) => api("delivery_board."+method,args);
	const confirm = (message,fn) => frappe.confirm(message,fn);
	const dateField = {fieldname:"agreed_day",fieldtype:"Date",label:"协商到货日（仅过期批次需填）",min_date:frappe.datetime.get_today()};
	const batchHint = "已有配送草稿的订单沿用原批次。若有多个待送日期，每张订单本次只创建最早一天的批次，发货后可继续安排其余日期。";
	const qty = (n,u) => n == null ? "—" : `${Number(n).toLocaleString("zh-CN",{maximumFractionDigits:9})} ${escape(__(u || ""))}`;
	const section = (title,content,open=true) => `<details class="db-section" ${open?"open":""}><summary>${title}</summary><div>${content}</div></details>`;
	const issueTag = (row) => row.issues.length ? `<span class="db-issue ${row.pending?"":"settled"}">${escape(row.issues.join("、"))}${row.pending?"":row.replenished?" · 已补齐":" · 已处理"}</span>` : "—";
	const rowAttrs = name => `data-id="${escape(name)}"`;
	const writable = () => !frappe.boot.read_only;
	const safeFile = value => {
		if (!value) return "";
		try {const url = new URL(value,location.origin);return /^(https?:)$/.test(url.protocol) ? escape(url.href) : "";} catch {return "";}
	};
	const active = view => frappe.get_route()[0]==="List" && frappe.get_route()[1]===type && view.root.isConnected;

	function setup(list) {
		const main = list.page.main, root = document.createElement("section");
		root.className="db-board"; root.setAttribute("aria-label","配送批次管理");
		root.innerHTML=`<div class="db-head"><div class="db-overview"><div class="db-welcome"><img alt="" src="/assets/tongjianyun/images/meal-procurement-ingredients.webp"><div><h2>供应商配送批次</h2><p>按采购订单管理批次，跟踪配送、验收与异常处理。</p></div></div><div class="db-cards"></div></div>
			<aside class="db-alerts"><header><strong>${icon("warning")} 异常待处理 <b>0</b></strong>${btn("alerts","查看全部 ›","db-link")}</header><div></div></aside></div>
			<div class="db-controls"><form class="db-filters"><label class="db-search">${icon("search")}<input name="search" aria-label="搜索配送批次" placeholder="批次号、采购单号、供应商或食材" type="search"></label><button type="submit" class="db-btn primary">搜索</button>
			<select name="stage" aria-label="配送状态">${options(["待接单","备货中","配送中","已送达","已拒接","已取消"],"配送状态")}</select><select name="acceptance" aria-label="验收状态">${options(tabNames.slice(5),"验收状态")}</select>
			<label class="db-date">配送日期<input type="date" name="day" aria-label="配送日期"></label><select name="canteen" aria-label="食堂"><option value="">全部食堂</option></select>${btn("more","更多筛选","","aria-expanded=\"false\"")}${btn("clear","重置","db-link")}</form>
			<div class="db-tabs" aria-label="按状态查看"></div></div>
			<div class="db-list"><div class="db-tools"></div><div class="db-table-wrap" aria-live="polite"></div><footer class="db-pager"></footer></div>
			<aside class="db-drawer" aria-label="配送批次详情" hidden tabindex="-1"></aside>`;
		main.addClass("db-list-host").prepend(root);
		const v={list,root,$:$(root),q:{tab:"全部",offset:0,limit:20},selected:new Map(),generation:0,detailSeq:0,receiptQueue:[]};
		boards.set(list,v);
		list.page.page_form.addClass("db-extra-filters").insertAfter(v.$.find(".db-filters"));
		const initialFilters=list.get_filters_for_args().length>0;
		v.$.toggleClass("db-more",initialFilters).find('[data-do="more"]').attr("aria-expanded",String(initialFilters));
		v.$.on("submit",".db-filters",e=>{e.preventDefault();applyFilters(v);})
			.on("change",".db-filters select,.db-filters input[type=date]",()=>applyFilters(v))
			.on("change","[data-check]",e=>{const id=e.target.dataset.check;e.target.checked?v.selected.set(id,v.data.rows.find(r=>r.name===id)):v.selected.delete(id);renderList(v);})
			.on("change","[data-all]",e=>{for(const r of v.data.rows)e.target.checked?v.selected.set(r.name,r):v.selected.delete(r.name);renderList(v);})
			.on("change","[data-limit]",e=>{v.q.limit=Number(e.target.value);v.q.offset=0;load(v);})
			.on("click","[data-do]",e=>{e.preventDefault();action(v,e.currentTarget);})
			.on("click","tbody tr[data-row]",e=>{if(!e.target.closest("button,input,label,a"))open(v,e.currentTarget.dataset.row);})
			.on("keydown",".db-drawer",e=>{if(e.key==="Escape" && !document.querySelector(".modal.show"))close(v);});
		return v;
	}
	function applyFilters(v) {
		Object.assign(v.q,Object.fromEntries(new FormData(v.$.find(".db-filters")[0])),{offset:0});
		v.selected.clear();load(v);
	}
	function request(v) {return {...v.q,filters:v.list.get_filters_for_args()};}
	async function load(v) {
		const seq=++v.generation;
		v.$.find(".db-list").attr("aria-busy","true");
		try {
			const data=await endpoint("board",request(v));
			if(seq!==v.generation || !active(v))return;
			if(v.q.offset && v.q.offset>=data.total){v.q.offset=Math.max(0,Math.floor((data.total-1)/v.q.limit)*v.q.limit);return load(v);}
			v.data=data;
			for(const row of data.rows)if(v.selected.has(row.name))v.selected.set(row.name,row);
			v.canteens={...v.canteens,...data.canteens};
			const select=v.$.find("select[name=canteen]").html('<option value="">全部食堂</option>');
			for(const [id,title] of Object.entries(v.canteens)) select.append(new Option(title,id));
			select.val(v.q.canteen||"");
			v.$.find(".db-cards").html(cards.map(([t,i])=>btn("tab",`${icon(i)}<span>${t}<strong>${data.counts[t]||0}<small> 批</small></strong></span>`,"db-card",`data-tab="${t}"`)).join(""));
			v.$.find(".db-alerts header b").text(data.counts["异常待处理"]||0);
			v.$.find(".db-alerts > div").html(data.alerts.map(a=>btn("open",`<span>${escape(a.name)}</span><strong>${escape(a.issues.join("、"))}</strong>`,"db-alert",rowAttrs(a.name))).join("")||'<p class="db-calm">当前没有待处理异常</p>');
			const tabs=tabNames.includes(v.q.tab)?tabNames:[...tabNames,v.q.tab];
			v.$.find(".db-tabs").html(tabs.map(t=>btn("tab",`${t} <small>${data.counts[t]||0}</small>`,"db-tab",`data-tab="${t}" aria-pressed="${v.q.tab===t}"`)).join(""));
			renderList(v);
		} catch(error) {
			if(seq===v.generation && active(v))v.$.find(".db-table-wrap").html(`<p class="db-empty">批次列表读取失败。${btn("refresh","重新读取")}</p>`);
			console.error(error);
		} finally {if(seq===v.generation)v.$.find(".db-list").attr("aria-busy","false");}
	}
	function renderList(v) {
		const {rows,total,create}=v.data, n=v.selected.size;
		const picked=[...v.selected.values()];
		const readyToReceive=picked.filter(r=>["待验收","验收中"].includes(r.acceptance));
		const canAct=writable()&&frappe.model.can_write(type), canReceive=writable()&&frappe.model.can_read(receiving);
		v.$.find(".db-tools").html(`<div>${n?`<strong>已选择 ${n} 项</strong> ${btn("unpick","取消选择","db-link")}`:`<strong>配送记录</strong>`}</div><div>
			${n && canAct && picked.every(r=>r.stage==="待接单")?btn("accept","批量接单"):""}
			${n && canAct && picked.every(r=>r.progress==="分拣" && r.docstatus===0) && frappe.model.can_submit(type)?btn("ship","批量确认配送"):""}
			${readyToReceive.length && canReceive?btn("queue","逐批验收（"+readyToReceive.length+"）"):""}
			${!n && create && writable()?btn("import",icon("upload")+" 导入配送单"):""}${v.data.export?btn("export",icon("download")+(n?" 导出所选":" 导出")):""}</div>`);
		const head=`<tr><th><input type="checkbox" data-all aria-label="选择本页"></th>${["配送批次号","采购订单号","供应商","配送日期","食堂","配送状态","验收状态","验收进度","异常","创建时间","操作"].map(t=>`<th>${t}</th>`).join("")}</tr>`;
		v.$.find(".db-table-wrap").html(`<table class="db-table"><thead>${head}</thead><tbody>${rows.map(r=>`<tr data-row="${escape(r.name)}" aria-selected="${v.selected.has(r.name)||v.id===r.name}">
			<td><input type="checkbox" data-check="${escape(r.name)}" aria-label="选择 ${escape(r.name)}" ${v.selected.has(r.name)?"checked":""}></td>
			<td>${btn("open",escape(r.name),"db-link",rowAttrs(r.name))}</td><td>${escape(r.purchase_order)}</td><td title="${escape(r.supplier_title)}">${escape(r.supplier_title)}</td><td>${escape(r.expected_on||"—")}</td><td title="${escape(r.canteen_title)}">${escape(r.canteen_title)}</td>
			<td>${badge(r.stage)}</td><td>${badge(r.acceptance)}</td><td>${r.done} / ${r.total} 项<progress max="${r.total||1}" value="${r.done}"></progress></td>
			<td>${issueTag(r)}</td><td>${escape(r.creation.slice(5,16))}</td><td>${btn("open",r.pending?"处理异常":r.acceptance==="已验收"?"查看":"跟踪","db-link",rowAttrs(r.name))}</td></tr>`).join("")}</tbody></table>
			${rows.length?"":`<div class="db-empty"><span>${icon("truck")}</span><h3>${total===0 && !v.data.counts["全部"] && !v.q.search && !v.q.day && !v.q.stage && !v.q.acceptance && !v.q.canteen?"暂无配送批次":"没有符合条件的批次"}</h3>${create && writable()?btn("create","从采购订单创建批次"):""}</div>`}`);
		const all=v.$.find("[data-all]")[0], selected=rows.filter(r=>v.selected.has(r.name)).length;
		all.checked=!!rows.length && selected===rows.length;all.indeterminate=!!selected && !all.checked;all.disabled=!rows.length;
		v.$.find(".db-pager").html(`<span>共 ${total} 批配送记录</span><div><select data-limit aria-label="每页条数">${[10,20,50,100].map(n=>`<option value="${n}" ${n===v.q.limit?"selected":""}>每页 ${n} 条</option>`).join("")}</select>
			${btn("prev","‹","","aria-label=\"上一页\" "+(!v.q.offset?"disabled":""))}<b>${Math.floor(v.q.offset/v.q.limit)+1}</b>${btn("next","›","","aria-label=\"下一页\" "+(v.q.offset+v.q.limit>=total?"disabled":""))}</div>`);
	}
	function drawerHeader() {return `<header class="db-drawer-head"><strong>${icon("package")} 配送批次详情</strong>${btn("close","×","db-close",'aria-label="关闭详情"')}</header>`;}
	function dirty(v) {return !!v.$.find("iframe")[0]?.contentWindow?.cur_frm?.is_dirty?.();}
	function close(v,force=false) {
		if(!force && dirty(v))return confirm("退出将放弃单据中尚未保存的修改。继续退出？",()=>close(v,true));
		const last=v.id;v.id=null;v.detailSeq++;v.receiptQueue=[];
		v.$.removeClass("db-open").find(".db-drawer").prop("hidden",true).empty();
		if(v.data)renderList(v);
		v.$.find("[data-do=open]").filter((_,b)=>b.dataset.id===last).last()[0]?.focus();
	}
	async function open(v,id,force=false) {
		if(!force && dirty(v))return confirm("退出将放弃单据中尚未保存的修改。继续？",()=>open(v,id,true));
		const seq=++v.detailSeq;v.id=id;v.detail=null;
		const aside=v.$.addClass("db-open").find(".db-drawer").prop("hidden",false).html(drawerHeader()+'<p class="db-calm">正在读取批次…</p>');
		aside[0].focus({preventScroll:true});if(v.data)renderList(v);
		try {
			const d=await endpoint("detail",{name:id});
			if(seq!==v.detailSeq || !active(v))return;
			v.detail=d;drawDetail(v);
		} catch(error) {
			if(seq===v.detailSeq)aside.html(drawerHeader()+`<p class="db-empty">批次读取失败。${btn("reload","重新读取")}</p>`);
			console.error(error);
		}
	}
	function drawDetail(v) {
		const d=v.detail, modify=writable()&&d.can_write && d.docstatus!==2, target=next[d.progress];
		const steps=["创建批次","已接单","配送中","已送达","已验收"];
		const pos=d.docstatus===2||d.progress==="拒接"?0:["已验收","验收有异常"].includes(d.acceptance)?4:({"待接单":0,"已接单":1,"备货":1,"分拣":1,"配送":2,"到货":3})[d.progress]||0;
		const evidence=d.evidence.map(e=>{const url=safeFile(e.url);const title=escape([e.title,e.number].filter(Boolean).join(" · "));return url?`<a href="${url}" target="_blank" rel="noopener noreferrer">${icon("file")} ${title}</a>`:`<span>${title}</span>`;}).join("") || '<p class="db-calm">暂无随货凭证</p>';
		const facts=[["供应商",d.supplier],["食堂",d.canteen],["预计到货",d.date],["包件编号",d.reference],["履约进度",d.progress],["验收状态",d.acceptance]];
		const lines=d.lines.map((l,i)=>`<tr><td>${escape(l.title)}${l.reason?`<small>${escape(l.reason)}</small>`:""}</td><td>${qty(l.quantity,l.unit)}</td><td>${qty(l.accepted,l.unit)}</td><td>${l.rejected?`<span class="db-issue">拒收 ${qty(l.rejected,l.unit)}</span>`:l.short?badge("数量异常"):badge(l.accepted==null?"待验收":"已核对")}${d.edit_receipt&&writable()?btn("line","核对","db-link",`data-index="${i}"`):""}</td></tr>`).join("");
		const history=d.history.slice().reverse().map(h=>`<li><time>${escape(String(h.at).slice(0,16))}</time>${escape(h.text)}</li>`).join("");
		v.$.find(".db-drawer").html(`${drawerHeader()}<div class="db-drawer-body"><h2>${escape(d.name)} ${badge(d.stage)}</h2><p class="db-order">采购订单　${escape(d.order)}</p>
			<ol class="db-steps">${steps.map((t,i)=>`<li class="${i<=pos?"done":""}" ${i===pos?'aria-current="step"':""}><i>${i<pos?"✓":i===pos?"●":""}</i>${t}</li>`).join("")}</ol>
			${section("基本信息",`<dl>${facts.map(([k,x])=>`<div><dt>${k}</dt><dd>${escape(x||"—")}</dd></div>`).join("")}</dl>`)}
			${d.issues.length?section("异常处理",`<div class="db-issue-box">${issueTag(d)}${d.note?`<p>${escape(d.note)}</p>`:""}${modify&&d.pending?btn("resolve","登记处理结果"):""}</div>`):""}
			${section(`食材验收明细 <small>（共 ${d.total} 项）</small>`,`<table class="db-lines"><thead><tr><th>食材名称</th><th>随货数量</th><th>合格实收</th><th>验收结果</th></tr></thead><tbody>${lines}</tbody></table>`)}
			${section("附件与凭证",`<div class="db-files">${evidence}</div>${modify && d.docstatus===1 && !["已验收","验收有异常"].includes(d.acceptance)?btn("ticket","上传凭证"):""}`)}
			${section(`操作记录 <small>（${d.history.length}）</small>`,`<ul class="db-history">${history}</ul>`,false)}</div>
			<footer class="db-drawer-actions">${modify&&["待接单","已接单"].includes(d.progress)?btn("reject","拒接"):""}
			${modify&&target&&(target[0]!=="配送"||d.can_submit)?d.progress==="分拣"&&d.incomplete?btn("manifest","补录批号","primary"):btn("advance",target[1],"primary"):""}
			${d.can_receive&&writable()?btn("receive","开始验收","primary"):""}${d.receipt?btn("receipt",d.edit_receipt?"验收凭证与复核":"查看验收单"):""}
			${d.submit_receipt&&writable()?btn("submit","复核提交","primary"):""}${v.receiptQueue.length?btn("queue-next","下一批 ›"):""}
			${btn("manifest","批次单据","db-link")}</footer>`);
	}
	function embed(v,dt,id,command) {
		const aside=v.$.find(".db-drawer");
		aside.html(drawerHeader()+`<div class="db-editor-title">${btn("back","‹ 返回批次","db-link")}<strong>${dt===receiving?"现场验收":"配送单据"}</strong></div>`);
		const frame=$("<iframe>",{title:dt===receiving?"现场验收单据":"配送批次单据",allow:"camera 'self'; geolocation 'self'"}).appendTo(aside)[0];
		aside.addClass("db-editing");
		const path=frappe.utils.get_form_link(dt,id);
		frame.onload=()=>{
			const doc=frame.contentDocument;if(!doc)return;
			const style=doc.createElement("style");
			style.textContent=".desk-sidebar,.layout-side-section,.navbar,.body-sidebar-container,.app-sidebar,.side-sidebar,.sidebar-toggle-btn,.page-breadcrumbs{display:none!important} .main-section,.layout-main-section-wrapper,.page-container,.page-body,.container,.layout-main-section{margin-inline:0!important;max-width:100%!important;width:100%!important} .layout-main{display:block!important} .page-head{top:0!important}";
			doc.head.append(style);
			const win=frame.contentWindow;
			const ready=()=>{if(win.cur_frm?.doc?.name===id && command){const fn=command;command=null;fn(win.cur_frm,win);}};
			if(win.jQuery)win.jQuery(doc).on("form-refresh.deliveryBoard",()=>win.setTimeout(ready,120));
			ready();
		};
		frame.src=path;
	}
	async function changed(v,id) {
		await Promise.all([load(v),id && v.id===id?open(v,id,true):Promise.resolve()]);
	}
	async function perform(v,id,method,args) {
		if(v.saving)return;v.saving=true;
		try {await api(method,args);await changed(v,id);frappe.show_alert({message:"已保存",indicator:"green"});}
		finally {v.saving=false;}
	}
	function create(list) {
		const v=boards.get(list);if(!v||!writable())return;
		frappe.prompt([{fieldname:"order",label:"采购订单",fieldtype:"Link",options:"Purchase Order",reqd:1,description:batchHint,
			get_query:()=>({filters:{docstatus:1,custom_meal_week:["is","set"],status:["not in",["Closed","Completed","Cancelled","On Hold"]]}})},dateField],
		async ({order,agreed_day})=>{const [id]=await endpoint("from_orders",{orders:[order],agreed_day});await load(v);await open(v,id);},"从采购订单创建批次","创建或打开批次");
	}
	async function importOrders(v) {
		const input=document.createElement("input");input.type="file";input.accept=".csv,.txt,text/csv,text/plain";
		input.onchange=async()=>{
			const file=input.files[0];if(!file)return;
			if(file.size>100000)return frappe.msgprint("请选择不超过 100 KB 的单列采购单号文件。");
			const ids=[...new Set((await file.text()).replace(/^\uFEFF/,"").split(/\r?\n/).map(s=>s.trim().replace(/^"([^"]*)"$/,"$1")).filter(Boolean))];
			if(["采购订单号","采购订单","purchase_order"].includes(ids[0]))ids.shift();
			if(!ids.length||ids.length>100||ids.some(id=>id.includes(",")||id.includes("\t")))return frappe.msgprint("文件应为单列采购单号，每行一单，每次最多 100 单。");
			frappe.prompt({...dateField,description:batchHint},async({agreed_day})=>{const batches=await endpoint("from_orders",{orders:ids,agreed_day});await load(v);if(batches.length===1)await open(v,batches[0]);frappe.show_alert({message:`已关联 ${batches.length} 批配送记录`,indicator:"green"});},`确认导入 ${ids.length} 张采购订单`,"创建或打开批次");
		};input.click();
	}
	async function exportRows(v) {
		const picked=new Set(v.selected.keys()),args=request(v);let rows=[],offset=0;
		do {const d=await endpoint("board",{...args,offset,limit:100});if(!d.export)return;
			rows.push(...d.rows.filter(r=>!picked.size||picked.has(r.name)));offset+=d.rows.length;if(!d.rows.length||offset>=d.total)break;
		}while(true);
		if(!rows.length)return frappe.msgprint("当前没有可导出的批次。");
		const cell=value=>{let s=String(value??"");if(/^[=+\-@\t\r]/.test(s))s="'"+s;return '"'+s.replace(/"/g,'""')+'"';};
		const csv=[["批次号","采购订单号","供应商","预计到货","食堂","配送状态","验收状态","已核对项","总项数","异常"],...rows.map(r=>[r.name,r.purchase_order,r.supplier_title,r.expected_on,r.canteen_title,r.stage,r.acceptance,r.done,r.total,r.issues.join("、")])].map(line=>line.map(cell).join(",")).join("\r\n");
		const url=URL.createObjectURL(new Blob(["\uFEFF"+csv],{type:"text/csv;charset=utf-8"}));const a=document.createElement("a");a.href=url;a.download="供应商配送批次.csv";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
	}
	function action(v,b) {
		const cmd=b.dataset.do,d=v.detail,id=v.id;
		if(cmd==="open"){v.receiptQueue=[];return open(v,b.dataset.id);}
		if(cmd==="tab"||cmd==="alerts"){v.q.tab=b.dataset.tab||"异常待处理";v.q.offset=0;v.selected.clear();return load(v);}
		if(cmd==="prev"||cmd==="next"){v.q.offset+=v.q.limit*(cmd==="prev"?-1:1);return load(v);}
		if(cmd==="unpick"){v.selected.clear();return renderList(v);}
		if(cmd==="more"){
			const show=!v.$.hasClass("db-more");
			v.$.toggleClass("db-more",show);b.setAttribute("aria-expanded",String(show));return;
		}
		if(cmd==="clear"){if(v.list.get_filters_for_args().length)v.list.filter_area.clear(false);v.$.find(".db-filters")[0].reset();v.q.tab="全部";return applyFilters(v);}
		if(cmd==="refresh")return load(v);
		if(cmd==="close")return close(v);
		if(cmd==="create")return create(v.list);
		if(cmd==="import")return frappe.confirm("请选择单列 CSV 或文本文件，每行填写一个采购订单号，每次最多 100 单。",()=>importOrders(v));
		if(cmd==="export")return exportRows(v);
		if(cmd==="reload"||cmd==="back"){v.$.find(".db-drawer").removeClass("db-editing");return open(v,id).then(()=>load(v));}
		if(cmd==="queue"){v.receiptQueue=[...v.selected.values()].filter(r=>["待验收","验收中"].includes(r.acceptance)).map(r=>r.name);return open(v,v.receiptQueue.shift());}
		if(cmd==="queue-next"&&v.receiptQueue.length)return open(v,v.receiptQueue.shift());
		if(cmd==="accept"||cmd==="ship"){
			const names=[...v.selected.keys()], target=cmd==="accept"?"已接单":"配送";
			const apply = async ({agreed_day}={})=>{await endpoint("advance_selected",{names,target,agreed_day});v.selected.clear();await changed(v,id);};
			if(cmd==="accept" && [...v.selected.values()].some(r=>r.expected_on < frappe.datetime.get_today()))
				return frappe.prompt({...dateField,reqd:1},apply,"为已过期批次确认新日期","确认接单");
			return confirm(`确认对选中的 ${names.length} 批执行「${cmd==="accept"?"接单":"开始配送"}」？`,()=>apply());
		}
		if(!d)return;
		if(cmd==="advance" && d.progress==="待接单" && d.date < frappe.datetime.get_today())
			return frappe.prompt({...dateField,reqd:1},({agreed_day})=>perform(v,id,"purchasing.advance_delivery",{name:id,target:"已接单",agreed_day}),"原计划已过期","确认接单");
		if(cmd==="advance")return confirm(`将 ${escape(id)} 登记为「${next[d.progress][1]}」？`,()=>perform(v,id,"purchasing.advance_delivery",{name:id,target:next[d.progress][0]}));
		if(cmd==="reject"||cmd==="resolve")return frappe.prompt({fieldname:"note",fieldtype:"Small Text",label:cmd==="reject"?"拒接原因":"实际处理结果",reqd:1},
			({note})=>cmd==="reject"?perform(v,id,"purchasing.advance_delivery",{name:id,target:"拒接",note}):perform(v,id,"delivery_board.resolve_issue",{name:id,issue_key:d.issue_key,note}),cmd==="reject"?"登记拒接":"处理本批异常","确认保存");
		if(cmd==="receive"){
			const receive=code=>perform(v,id,"purchasing.receiving_from_code",{code,expected_delivery:id});
			const dialog=new frappe.ui.Dialog({title:"开始现场验收",fields:[{fieldname:"code",fieldtype:"Data",label:"随货码",description:"扫描或粘贴本批次的完整随货码。",reqd:1}],
				primary_action_label:"核验随货码",async primary_action({code}){await receive(code);dialog.hide();}});
			if(navigator.mediaDevices?.getUserMedia){
				dialog.set_secondary_action_label("摄像头扫码");
				dialog.set_secondary_action(()=>new frappe.ui.Scanner({dialog:true,multiple:false,on_scan:result=>{
					if(result?.decodedText)dialog.set_value("code",result.decodedText);
				}}));
			}
			return dialog.show();
		}
		if(cmd==="line"){
			const line=d.lines[Number(b.dataset.index)];
			return frappe.prompt([{fieldname:"accepted",label:"合格实收数量",fieldtype:"Float",default:line.accepted??0},
				{fieldname:"rejected",label:"拒收数量",fieldtype:"Float",default:line.rejected??0},
				{fieldname:"reason",label:"短送或拒收原因",fieldtype:"Small Text",default:line.reason||""},
				{fieldname:"verified",label:"已人工核对本行随货票证",fieldtype:"Check",default:line.verified?1:0}],
			values=>perform(v,id,"delivery_board.inspect_item",{name:id,receipt:d.receipt,modified:d.receipt_version,line:line.id,...values}),"核对食材 · "+escape(line.title),"保存核对结果");
		}
		if(cmd==="submit")return confirm("确认提交验收？系统会按食堂规则复核，并将合格食材入库。",()=>perform(v,id,"delivery_board.submit_receipt",{name:id,receipt:d.receipt,modified:d.receipt_version}));
		if(cmd==="receipt")return embed(v,receiving,d.receipt);
		if(cmd==="ticket")return embed(v,type,id,frm=>frm.trigger("delivery_add_evidence"));
		if(cmd==="manifest")return embed(v,type,id,d.progress==="分拣"&&d.incomplete&&d.can_write?(frm,win)=>win.frappe.tjyDeliveryLots.openBulk(frm):null);
	}
	async function refresh(list) {
		const css = "/assets/tongjianyun/css/delivery_board.css";
		await frappe.assets.load_asset(css, css + "?v=20261209.1");
		if(frappe.get_route()[0]!=="List"||frappe.get_route()[1]!==type)return;
		const v=boards.get(list)||setup(list);return load(v);
	}
	frappe.tjyDeliveryBoard={create,refresh};
})();
