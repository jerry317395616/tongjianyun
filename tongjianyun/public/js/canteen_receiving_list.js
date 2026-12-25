(() => {
	const TYPE="Tongjianyun Canteen Receiving", endpoint="tongjianyun.canteen_ops.receiving_board.";
	const views=new WeakMap(), ro=()=>!!frappe.boot.read_only;
	const active=()=>frappe.get_route()[0]==="List" && frappe.get_route()[1]===TYPE;
	const esc=x=>String(x??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
	const icon=n=>frappe.utils.icon(n,"sm");
	const api=(method,args)=>frappe.xcall(endpoint+method,args,"POST");
	const btn=(act,label,cls="",attrs="")=>`<button type="button" data-act="${act}" class="db-btn ${cls}" ${attrs}>${label}</button>`;
	const qty=x=>new Intl.NumberFormat("zh-CN",{maximumFractionDigits:9}).format(Number(x||0));
	const date=x=>x?esc(String(x).slice(0,16)):"—";
	const unit=r=>esc(__(r.unit||""));
	const localImage=s=>typeof s==="string" && /^\/(?:files|private\/files|assets)\//.test(s);
	const currentKey=r=>r?.receipt||r?.name;
	const editable=v=>!!v.detail?.writable && !ro() && !v.saving;
	const dirty=v=>!!(v.changes.size||Object.keys(v.proof).length);
	const completed=r=>r.result!=="待检查";
	const results=["待检查","合格","部分拒收","拒收","未到货"];
	const pct=(n,t)=>t?Math.round(100*n/t):0;
	const tag=(s,c="")=>`<span class="rc-tag ${c}">${esc(s)}</span>`;
	const options=(values,selected)=>values.map(x=>`<option ${x===selected?"selected":""}>${esc(x)}</option>`).join("");
	const settingsKey=()=>"tjy-inspection:"+frappe.session.user;
	function preferences(){
		try{return {...{mode:"连续累计",step:1},...JSON.parse(localStorage.getItem(settingsKey())||"{}")};}
		catch{return {mode:"连续累计",step:1};}
	}
	let current;

	function mount(list){
		const root=document.createElement("section");root.className="db-board rc-board";root.setAttribute("aria-label","食材扫码验收工作台");list.page.main.prepend(root);
		const v={list,root,$:$(root),q:{tab:"auto",offset:0,limit:20},seq:0,dseq:0,changes:new Set(),picked:new Set(),proof:{},prefs:preferences(),queue:Promise.resolve()};
		views.set(list,v);
		root.innerHTML=`<div class="rc-top"><span class="rc-path">采购验收　/　<strong>食材扫码验收</strong></span><div data-tools></div></div>
		<header class="rc-hero"><div class="rc-hero-title"><img src="/assets/tongjianyun/images/receiving-produce-crate.webp" alt=""><div><h2>食材扫码验收</h2><p>扫描随货码，核对实收数量与质量，完成验收并入库。</p></div></div><div class="rc-kpis" aria-label="验收概览"></div></header>
		<section class="rc-scan"><div class="rc-scan-copy"><i>${icon("scan-line")}</i><div><h3>扫描配送批次码 / 食材条码</h3><p>扫随货码开始验收，连续扫描食材可登记数量。</p></div></div>
		<form class="rc-scan-form"><label><span class="rc-dot"></span><span data-ready>扫码输入就绪</span></label><input name="scan" aria-label="扫描配送批次码或食材条码" placeholder="请扫描条码，按回车确认" autocomplete="off">
		${btn("camera",icon("camera"),"rc-camera",'aria-label="使用摄像头扫码" title="使用摄像头扫码"')}${btn("manual",icon("pencil")+" 手动输入")}</form><small role="status" class="rc-feedback" hidden></small></section>
		<div class="rc-work"><aside class="rc-queue"><nav class="rc-tabs"></nav><header><h3 data-queue-title></h3>${btn("filter",icon("funnel")+" 筛选","rc-link","aria-expanded=false")}</header>
		<form class="rc-filter" hidden><input type="search" name="search" aria-label="搜索验收批次" placeholder="批次、供应商、验收单…"><select name="canteen" aria-label="食堂"></select><label><input type="checkbox" name="issues"> 仅看异常</label></form>
		<div class="rc-cards"></div><div class="rc-pages"></div></aside><article class="rc-inspection"><div class="rc-empty">正在读取验收明细…</div></article></div>`;
		v.tools=v.$.find("[data-tools]");
		const head=list.page.wrapper?.find(".page-head"),actions=head?.find(".page-actions").first(),heading=head?.find(".page-title").first();
		const click=e=>{e.preventDefault();act(v,e.currentTarget).catch(console.error);};
		if(actions?.length && heading?.length){
			v.tools.addClass("po-head-tools").prependTo(actions).on("click","[data-act]",click);
			v.$.find(".rc-path").addClass("po-head-path").appendTo(heading);v.$.find(".rc-top").remove();
		}
		v.$.on("click","[data-act]",click)
		 .on("submit",".rc-scan-form",e=>{e.preventDefault();const input=e.currentTarget.elements.scan;const code=input.value.trim();input.value="";scheduleScan(v,code);})
		 .on("submit",".rc-filter",e=>{e.preventDefault();filter(v);})
		 .on("input","[name=search]",()=>{clearTimeout(v.timer);v.timer=setTimeout(()=>filter(v),250);})
		 .on("change",".rc-filter select,.rc-filter input[type=checkbox]",()=>filter(v))
		 .on("change","[data-pick],[data-all]",e=>{
			const field=e.target;
			for(const r of v.detail.lines)if(field.hasAttribute("data-all")||field.value===r.id){if(field.checked)v.picked.add(r.id);else v.picked.delete(r.id);}
			updateSelection(v);
		 }).on("change","[data-actual]",e=>{
			if(!editable(v))return;
			const r=line(v,e.target.dataset.actual),value=e.target.value;
			if(!e.target.reportValidity())return;
			r.actual=value===""?null:Number(value);r.result="待检查";r.accepted=r.rejected=0;changed(v,r);
			refreshRow(v,r);
		 }).on("change","[data-quality]",e=>{
			if(!editable(v))return;
			const r=line(v,e.target.dataset.quality),choice=e.target.value;
			if(["部分拒收","拒收","未到货"].includes(choice)||choice==="合格"&&r.actual!=null&&r.actual!==r.expected){e.target.value=r.result;return editLine(v,r,choice);}
			if(choice==="合格" && !(r.actual>0)){e.target.value=r.result;return editLine(v,r,choice);}
			r.result=choice;r.accepted=choice==="合格"?r.actual:0;r.rejected=0;changed(v,r);refreshRow(v,r);
		 });
		return v;
	}
	const line=(v,id)=>v.detail.lines.find(r=>r.id===id);
	function feedback(v,text,bad=false){v.$.find(".rc-feedback").text(text).prop("hidden",false).toggleClass("rc-error",bad);}
	function changed(v,r){v.changes.add(r.id);v.$.find("[data-dirty]").text("有未保存记录");}
	function discard(v,fn){
		if(v.saving)return;
		if(!dirty(v))return fn();
		return new Promise(resolve=>frappe.confirm("有未保存的验收记录，放弃这些修改并继续？",async()=>{v.changes.clear();v.proof={};resolve(await fn());},()=>resolve(false)));
	}
	async function filter(v){
		const f=v.root.querySelector(".rc-filter").elements;
		await discard(v,()=>{Object.assign(v.q,{search:f.search.value,canteen:f.canteen.value,issues_only:Number(f.issues.checked),offset:0});return load(v,true);});
	}
	async function load(v,force=false){
		if(current!==v||!active())return;
		const seq=++v.seq;
		try{
			const data=await api("board",{...v.q,filters:v.list.get_filters_for_args()});
			if(seq!==v.seq||!active())return;
			v.data=data;v.q.tab=data.tab;v.q.offset=data.offset;
			const select=v.root.querySelector("[name=canteen]");select.replaceChildren(new Option("全部食堂",""));
			for(const [key,name] of Object.entries(data.sites))select.add(new Option(name,key));select.value=v.q.canteen||"";
			const row=data.rows.find(r=>currentKey(r)===currentKey(v.detail))||data.rows[0];
			drawQueue(v);
			if(dirty(v))return;
			if(row && (force||currentKey(row)!==currentKey(v.detail)))await open(v,row);
			else if(!row){v.dseq++;v.detail=null;v.$.find(".rc-inspection").html('<div class="rc-empty">选择配送批次后查看验收明细</div>');}
		}catch(e){if(seq===v.seq)v.$.find(".rc-cards").html(btn("retry","重新读取批次"));console.error(e);}
	}
	function drawQueue(v){
		const d=v.data,c=d.counts,history=d.tab==="history",title=history?(v.q.period==="today"?"今日验收记录":v.q.period==="month"?"本月验收记录":"验收记录"):"待验收配送批次";
		v.tools.html((d.export?btn("export",icon("download")+" 导出"):"")+btn("history",icon("list")+" 验收记录")+btn("settings",icon("settings")+" 扫码验收设置"));
		const stats=[["pending","truck",c.current||0,"待验收批次"],["issues","triangle-alert",c.issues||0,"异常待处理"],["today","circle-check",c.today||0,"今日已验收"],["month","package-check",c.inspected?(100*c.good/c.inspected).toFixed(1)+"%":"—","本月验收合格率"]];
		v.$.find(".rc-kpis").html(stats.map(([a,i,n,s])=>btn("metric",`<i>${icon(i)}</i><span><strong>${n}</strong><small>${s}</small></span>`,"rc-kpi",`data-metric="${a}" title="${a==="month"?"本月有合格实收且无拒收的食材行数 / 已验收行数":s}"`)).join(""));
		v.$.find(".rc-tabs").html(btn("current",`当前验收（${c.current||0}）`,history?"":"on")+btn("history","验收记录",history?"on":""));
		v.$.find("[data-queue-title]").text(title);
		v.$.find(".rc-cards").html(d.rows.map((r,i)=>btn("batch",`<div class="rc-card-top">${icon("truck")} <strong>${esc(r.name)}</strong>${tag(r.stage,r.issues?"orange":r.state===1?"green":"blue")}</div>
			<b>${esc(r.vendor)}</b><small>${icon("house")} ${esc(r.site)}</small><small>${icon("clock")} ${r.at?"到货 "+date(r.at):"预计 "+date(r.expected)}</small>
			<div class="rc-card-foot"><small>${r.kinds} 种 · ${r.total} 项</small><span>已验 ${r.done} / ${r.total} 项</span></div><progress value="${pct(r.done,r.total)}" max="100"></progress>`,
			"rc-batch",`data-index="${i}" aria-pressed="${currentKey(v.detail)===currentKey(r)}"`)).join("")||`<div class="rc-empty">${history?"暂无符合条件的验收记录":"暂无符合条件的待验收批次"}</div>`);
		v.$.find(".rc-pages").html(`<span>共 ${d.total} 批</span>${btn("prev","‹","","aria-label=上一页 "+(d.offset?"":"disabled"))}${1+Math.floor(d.offset/v.q.limit)}${btn("next","›","","aria-label=下一页 "+(d.offset+v.q.limit>=d.total?"disabled":""))}`);
	}
	async function open(v,row){
		v.$.find(".rc-feedback").prop("hidden",true);
		const seq=++v.dseq;v.detail=null;v.picked.clear();v.changes.clear();v.proof={};
		v.$.find(".rc-inspection").html('<div class="rc-empty">正在读取验收明细…</div>');
		try{
			const d=await api("detail",{name:row.name,receipt:row.receipt||null});
			if(seq!==v.dseq||!active())return;
			v.detail=d;drawQueue(v);draw(v);
		}catch(e){if(seq===v.dseq) v.$.find(".rc-inspection").html(btn("retry","重新读取验收明细"));console.error(e);}
	}
	function issue(r){
		if(r.hold)return r.hold;
		if(r.note_exception)return r.note_exception;
		if(r.issues?.length)return r.issues.join("、");
		if(r.actual!=null && Math.abs(r.actual-r.expected)>1e-9)return "实收与随货数量不符";
		if(r.rejected>0)return "有拒收食材";
		return "";
	}
	function diff(r){
		if(r.actual==null)return "—";
		const delta=r.actual-r.expected;
		return Math.abs(delta)<1e-9?tag("一致","green"):tag((delta<0?"少 ":"多 ")+qty(Math.abs(delta))+" "+__(r.unit||""),"orange");
	}
	function tableRow(v,r){
		const edit=editable(v),id=esc(r.id),photo=localImage(r.photo),days=r.made&&r.expires?Math.round((Date.parse(r.expires)-Date.parse(r.made))/86400000):null;
		const pic=localImage(r.image)?`<img loading="lazy" alt="" src="${esc(r.image)}">`:icon("leaf");
		return `<tr data-id="${id}"><td><input type="checkbox" data-pick value="${id}" aria-label="选择 ${esc(r.title)}" ${v.picked.has(r.id)?"checked":""}></td><td><span class="rc-food">${pic}<strong>${esc(r.title)}</strong></span></td>
		<td title="${esc(r.trace||r.lot||"")}">${esc(r.lot||r.trace||"—")}</td><td>${qty(r.expected)} ${unit(r)}</td>
		<td>${edit?`<label class="rc-qty"><input data-actual="${id}" type="number" step="any" min="0" aria-label="${esc(r.title)}实收数量" value="${r.actual??""}" placeholder="—"><span>${unit(r)}</span></label>`:r.actual==null?"—":qty(r.actual)+" "+unit(r)}</td>
		<td>${diff(r)}</td><td>${date(r.made)}</td><td title="有效期至 ${date(r.expires)}">${days!=null?days+" 天":date(r.expires)}</td>
		<td>${edit?`<select aria-label="${esc(r.title)}质量检查" data-quality="${id}">${options(results,r.result)}</select>`:tag(r.result,r.result==="合格"?"green":r.result==="待检查"?"":"orange")}</td>
		<td>${photo?`<a href="${esc(r.photo)}" target="_blank" rel="noopener"><img class="rc-photo" alt="验收照片" src="${esc(r.photo)}"></a>`:""}${edit?btn("row-photo",photo?"更换":"+","rc-light",`data-line="${id}" aria-label="上传明细现场照"`):!photo?"—":""}</td>
		<td>${btn("row",edit?"核对":"详情","rc-link",`data-line="${id}"`)}</td></tr>`;
	}
	function draw(v){
		const d=v.detail,edit=editable(v),status=d.state===2?"已取消":d.state===1?"已验收":d.receipt?"现场验收":"待验收";
		const kinds=new Set(d.lines.map(r=>r.code)).size;
		v.$.find(".rc-inspection").html(`<header class="rc-batch-head"><h3>${icon("truck")} ${esc(d.name)} ${tag(status,d.state===1?"green":"blue")}</h3>
			<div><span>供应商 <b>${esc(d.vendor)}</b></span><span>食堂 <b>${esc(d.site)}</b></span><span>${d.at?"到货时间":"预计到货"} <b>${date(d.at||d.expected)}</b></span><span>食材 <b>${kinds} 种 ${d.lines.length} 项</b></span></div></header>
			<section class="rc-lines"><header><h3>验收明细</h3><span data-progress></span><div class="rc-line-tools">${edit?btn("bulk",icon("pencil")+" 批量编辑")+btn("import",icon("upload")+" 导入称重数据"):""}${d.printable?btn("print",icon("printer")+" 打印验收单"):""}</div></header>
			<div class="rc-scroll"><table><thead><tr><th><input type="checkbox" data-all aria-label="选择全部明细"></th>${["食材名称","批号 / 追溯号","应到数量","实收数量","差异","生产日期","保质期","质量检查","验收凭证","操作"].map(h=>`<th>${h}</th>`).join("")}</tr></thead><tbody>${d.lines.map(r=>tableRow(v,r)).join("")}</tbody></table></div></section>
			<div class="rc-exceptions"></div><footer class="rc-footer"><span data-selection></span><small data-dirty>${dirty(v)?"有未保存记录":""}</small>${edit&&!d.submit&&d.policy.require_dual_review&&d.inspector===frappe.session.user?"<small>保存后由另一位有权限的人员复核入库</small>":""}<div>
			${d.receipt?btn("proof",icon("clipboard-list")+" 现场凭证"):""}${edit?btn("save","保存草稿")+btn("hold","暂存异常"):""}
			${d.submit&&!ro()?btn("submit","提交验收并入库","rc-primary"):""}${!d.receipt&&v.data.create&&!ro()?btn("start","扫码开始验收","rc-primary"):""}
			${d.stock?btn("stock","查看入库单","rc-primary"):""}</div></footer>`);
		refreshProgress(v);updateSelection(v);
	}
	function refreshProgress(v){
		const d=v.detail,n=d.lines.filter(completed).length,p=pct(n,d.lines.length),ex=d.lines.filter(issue);
		v.$.find("[data-progress]").html(`已核对 ${n} / ${d.lines.length} 项（${p}%）<progress max="100" value="${p}"></progress>`);
		const missing="缺少送货单", affected=ex.filter(r=>r.issues?.includes(missing));
		// A shared voucher is resolved once. Keep every independent row exception visible.
		const lines=ex.map(r=>({...r,issues:r.issues?.filter(x=>x!==missing)})).filter(issue);
		const shared=affected.length?`<div><span><b>整批缺少送货单</b>　影响 ${affected.length} 项。请核对配送批次的送货单，补齐后刷新验收明细。</span>${d.receipt?btn("proof","核对整批凭证","rc-light"):""}</div>`:"";
		v.$.find(".rc-exceptions").html(ex.length?`<h3>${icon("triangle-alert")} 异常与处理（涉及 ${ex.length} 项）</h3>${shared}${lines.map(r=>`<div><span><b>${esc(r.title)}</b>　${esc(issue(r))}${r.actual==null?"":" · 实收 "+qty(r.actual)+" / 应到 "+qty(r.expected)+" "+unit(r)}${r.reason?" · "+esc(r.reason):""}</span>
			${editable(v)?btn("row","处理 / 填写说明","rc-light",`data-line="${esc(r.id)}"`):""}</div>`).join("")}`:"").prop("hidden",!ex.length);
	}
	function refreshRow(v,r){
		v.$.find("tr[data-id]").filter((_,tr)=>tr.dataset.id===r.id).replaceWith(tableRow(v,r));refreshProgress(v);updateSelection(v);
	}
	function updateSelection(v){
		const count=v.picked.size,all=v.root.querySelector("[data-all]");
		if(all){all.checked=!!count&&count===v.detail.lines.length;all.indeterminate=count>0&&!all.checked;}
		v.$.find("[data-pick]").each((_,field)=>{field.checked=v.picked.has(field.value);});
		v.$.find("[data-selection]").text("已选择 "+count+" 项");v.$.find('[data-act=bulk]').prop("disabled",!count);
	}

	function editLine(v,r,choice=r.result){
		const ed=editable(v),fields=[
			{fieldname:"summary",fieldtype:"HTML",options:`<b>${esc(r.title)}</b>　应到 ${qty(r.expected)} ${unit(r)}<br><small>配送明细 ${esc(r.id)}　批号 ${esc(r.lot||r.trace||"—")}</small>`},
			{fieldname:"actual",fieldtype:"Float",label:"实收数量（"+__(r.unit)+"）",default:r.actual,read_only:!ed},
			{fieldname:"result",fieldtype:"Select",label:"质量检查",options:results,default:choice,read_only:!ed},
			{fieldname:"rejected",fieldtype:"Float",label:"其中拒收数量",default:r.rejected,depends_on:"eval:doc.result=='部分拒收'",read_only:!ed},
			{fieldname:"reason",fieldtype:"Small Text",label:"差异或拒收说明",default:r.reason,read_only:!ed},
			{fieldname:"hold",fieldtype:"Select",label:"异常跟进",options:["","暂存异常","待补货"],default:r.hold||"",read_only:!ed},
			{fieldname:"evidence",fieldtype:"HTML",options:`<p>票证状态　${esc(r.evidence||"待核对")}</p>`},
			{fieldname:"verified",fieldtype:"Check",label:"已人工核对本行票证",default:Number(r.verified),read_only:!ed},
			{fieldname:"note_exception",fieldtype:"Small Text",label:"送货单异常说明",default:r.note_exception,read_only:!ed},
			{fieldname:"weight",fieldtype:"Check",label:"登记现场称重",default:Number(r.weight),read_only:!ed},
			{fieldname:"gross",fieldtype:"Float",label:"毛重（kg）",default:r.gross,depends_on:"weight",read_only:!ed},
			{fieldname:"tare",fieldtype:"Float",label:"皮重（kg）",default:r.tare,depends_on:"weight",read_only:!ed}];
		const dlg=new frappe.ui.Dialog({title:ed?"核对食材":"验收明细",fields,primary_action_label:ed?"应用到明细":"完成",primary_action(x){
			if(!ed){dlg.hide();return;}
			const raw=dlg.fields_dict.actual.$input?.val(),actual=x.result==="未到货"?0:raw==null||raw===""?null:x.actual,rej=x.result==="拒收"?actual:x.result==="部分拒收"?Number(x.rejected):0;
			if(actual!=null&&(!Number.isFinite(actual)||actual<0))return frappe.msgprint("请填写有效的实收数量。");
			if(x.result!=="待检查"&&(actual==null||actual>r.expected||(!actual&&x.result!=="未到货")))return frappe.msgprint("请核对实收数量，零实收请选择未到货。");
			if(x.result==="部分拒收"&&!(rej>0&&rej<actual))return frappe.msgprint("部分拒收量须大于零且小于实收数量。");
			if(x.result!=="待检查"&&(actual!==r.expected||rej>0)&&!String(x.reason||"").trim())return frappe.msgprint("请填写差异或拒收原因。");
			if(x.weight && (!(x.gross>=x.tare)||x.tare<0))return frappe.msgprint("毛重须大于等于皮重，皮重不能为负数。");
			Object.assign(r,{actual,result:x.result,accepted:x.result==="待检查"?0:actual-rej,rejected:rej,reason:x.reason||"",note_exception:x.note_exception||"",hold:x.hold||"",
				verified:!!x.verified,weight:!!x.weight,gross:x.gross||0,tare:x.tare||0});changed(v,r);dlg.hide();draw(v);
		}});dlg.show();
	}
	function bulk(v){
		const rows=v.detail.lines.filter(r=>v.picked.has(r.id));
		const dlg=new frappe.ui.Dialog({title:"批量编辑已选明细",fields:[
			{fieldname:"scope",fieldtype:"HTML",options:`本次核对 <b>${rows.length}</b> 项。仅对现场已核实的实物使用批量登记。`},
			{fieldname:"use_expected",fieldtype:"Check",label:"按应到数量填入实收（仅填空白行）"},
			{fieldname:"pass",fieldtype:"Check",label:"已检查所选食材，标记为合格"},
			{fieldname:"verify",fieldtype:"Check",label:"已逐项核对所选食材的票证"}],primary_action_label:"应用到所选明细",primary_action(x){
			if(!x.use_expected&&!x.pass&&!x.verify)return frappe.msgprint("请选择本次核对内容。");
			if(x.pass&&rows.some(r=>(r.actual??(x.use_expected?r.expected:null))!==r.expected||r.rejected||r.hold||r.note_exception))
				return frappe.msgprint("所选明细含未清点、数量差异、拒收或暂存事项，请逐项处理。");
			for(const r of rows){if(x.use_expected&&r.actual==null)r.actual=r.expected;if(x.pass){r.result="合格";r.accepted=r.actual;r.rejected=0;}if(x.verify)r.verified=true;changed(v,r);}
			dlg.hide();draw(v);
		}});dlg.show();
	}
	function settings(v){
		const dlg=new frappe.ui.Dialog({title:"扫码验收设置",fields:[
			{fieldname:"mode",fieldtype:"Select",label:"食材条码处理",options:["连续累计","仅定位明细"],default:v.prefs.mode},
			{fieldname:"step",fieldtype:"Float",label:"每次累计的条码单位数量",default:v.prefs.step,reqd:1,description:"称重食材按实际读数填写。设置保存于当前账号的这台设备。"}],
			primary_action_label:"保存设置",primary_action(x){if(!(x.step>0&&Number.isFinite(x.step)))return frappe.msgprint("每次累计数量须大于零。");
				v.prefs={mode:x.mode,step:x.step};localStorage.setItem(settingsKey(),JSON.stringify(v.prefs));dlg.hide();focusScan(v);}});dlg.show();
	}
	function focusScan(v){v.root.querySelector("[name=scan]")?.focus({preventScroll:true});}
	function chooseLine(matches){
		if(matches.length===1)return Promise.resolve(matches[0]);
		return new Promise(resolve=>{
			let selection=null;
			const dlg=new frappe.ui.Dialog({title:"同一食材有多行，请选择批次",fields:[{fieldname:"id",fieldtype:"Select",label:"配送明细",options:matches.map(({r},i)=>({value:r.id,label:(i+1)+" · "+r.title+" · "+(r.lot||r.trace||r.id)+" · "+qty(r.expected)+" "+__(r.unit)})),reqd:1}],
				primary_action_label:"选用此行",primary_action(x){selection=matches.find(m=>m.r.id===x.id);dlg.hide();}});
			dlg.$wrapper.one("hidden.bs.modal",()=>resolve(selection));dlg.show();
		});
	}
	function scheduleScan(v,code,expected=null){
		code=String(code||"").trim();if(!code)return;
		v.queue=v.queue.then(()=>scan(v,code,expected)).catch(e=>{feedback(v,"识别失败，请核对条码后重试。",true);console.error(e);});return v.queue;
	}
	async function scan(v,code,expected){
		if(!active()||current!==v||v.saving)return;
		const d=v.detail,matches=[];
		if(!expected && !code.startsWith("TGY-MEAL:")){
			for(const r of d?.lines||[]){
				const a=r.aliases.find(b=>b.value===code);
				if(a||code===r.code||code===r.trace||code===r.id)matches.push({r,inc:a?a.increment:1,u:a?.unit||r.unit});
			}
		}
		if(matches.length){
			const entry=await chooseLine(matches);if(!entry||v.detail!==d)return;
			const {r,inc,u}=entry,tr=v.$.find("tr[data-id]").filter((_,e)=>e.dataset.id===r.id);
			v.$.find(".rc-located").removeClass("rc-located");tr.addClass("rc-located");tr[0]?.scrollIntoView({block:"nearest"});
			if(!editable(v)||v.prefs.mode==="仅定位明细"){feedback(v,"已定位 "+r.title+" · "+(r.lot||r.id));return;}
			if(!inc||/^(kg|g|gram|grams|kilogram|kilograms|lb|lbs|l|ml|千克|公斤|克|斤|升|毫升)$/i.test(u)){
				feedback(v,"已定位 "+r.title+"，请登记实测数量。");tr.find("[data-actual]").trigger("focus");return;
			}
			const next=Number(((r.actual||0)+inc*v.prefs.step).toFixed(9));
			if(next>r.expected+1e-9){feedback(v,r.title+" 累计将超过应到数量，请人工核对。",true);return;}
			r.actual=next;r.result="待检查";r.accepted=r.rejected=0;changed(v,r);refreshRow(v,r);feedback(v,r.title+" 已清点 "+qty(next)+" "+__(r.unit));focusScan(v);return;
		}
		if(!v.data.create||ro()){feedback(v,"当前账号可查看验收记录。",true);return;}
		if(!code.startsWith("TGY-MEAL:")&&(code.length<=20||code.length>=90)){feedback(v,"未匹配本批次食材，请核对条码或先扫描随货码。",true);return;}
		return discard(v,async()=>{
			const name=await frappe.xcall("tongjianyun.canteen_ops.purchasing.receiving_from_code",{code,expected_delivery:expected||undefined},"POST");
			const receipt=await frappe.db.get_value(TYPE,name,["delivery","docstatus"]),r=receipt.message||receipt;
			v.q={tab:r.docstatus?"history":"current",offset:0,limit:v.q.limit};v.root.querySelector(".rc-filter").reset();
			await load(v);await open(v,{name:r.delivery,receipt:name});feedback(v,"已打开配送批次 "+r.delivery);focusScan(v);
		});
	}
	function manual(v,expected=null){
		frappe.prompt([{fieldname:"code",fieldtype:"Data",label:expected?"完整随货码":"随货码、食材条码或食材编码",reqd:1}],
			x=>scheduleScan(v,x.code,expected),expected?"核对批次 "+expected:"手动输入条码","识别");
	}
	function camera(v){if(!navigator.mediaDevices?.getUserMedia)return manual(v);
		new frappe.ui.Scanner({dialog:true,multiple:false,on_scan:r=>{if(r?.decodedText)scheduleScan(v,r.decodedText);}});
	}
	function upload(v,r=null){
		const d=v.detail;
		new frappe.ui.FileUploader({doctype:TYPE,docname:d.receipt,allow_multiple:false,make_attachments_public:false,allow_toggle_private:false,
			restrictions:{allowed_file_types:["image/*"]},on_success(file){
				if(v.detail!==d)return;
				if(!localImage(file.file_url)||!file.file_url.startsWith("/private/files/"))return frappe.msgprint("请上传本单的私有现场照片。");
				if(r){r.photo=file.file_url;changed(v,r);}
				if(!r||!d.photo){d.photo=file.file_url;v.proof.photo=file.file_url;}
				draw(v);feedback(v,"现场照片已附在本单，请保存验收记录。");
			}});
	}
	function proof(v){
		const d=v.detail,ed=editable(v),p=d.policy,notes=d.notes||[];
		const photo=localImage(d.photo)?`<a href="${esc(d.photo)}" target="_blank" rel="noopener"><img class="rc-proof-photo" alt="整批现场照片" src="${esc(d.photo)}"></a>`:"尚无整批现场照片";
		const facts=`<p>验收单　${esc(d.receipt)}　现场验收员　${esc(d.inspector||"—")}</p><p>整批照片　${photo}</p><p>现场定位　${esc(d.position||"尚未记录")}</p>`+
			(d.state===0?`<p>本园要求　${[p.require_dual_review?"双人复核":"",p.require_photo?"现场照片":"",p.require_location?"现场定位":""].filter(Boolean).join("、")||"按食材票证和数量核对"}</p>`:"")+
			notes.filter(n=>localImage(n.file)).map(n=>`<p><a href="${esc(n.file)}" target="_blank" rel="noopener">查看送货单 ${esc(n.number||n.id)}</a>${n.expired?"（已过期）":""}</p>`).join("");
		const dlg=new frappe.ui.Dialog({title:"现场凭证",fields:[{fieldname:"facts",fieldtype:"HTML",options:facts},
			{fieldname:"note",fieldtype:"Select",label:"已人工核对的整批送货单",options:[{label:"未核对",value:""},...notes.filter(n=>!n.expired||n.id===d.note).map(n=>({value:n.id,label:n.number||n.id}))],default:d.note||"",read_only:!ed,hidden:!notes.length},
			{fieldname:"photo",fieldtype:"Button",label:"上传整批现场照片",hidden:!ed,click:()=>{dlg.hide();upload(v);}},
			{fieldname:"position",fieldtype:"Button",label:"获取现场定位",hidden:!ed,click:()=>{
				if(!navigator.geolocation)return frappe.msgprint("当前设备不支持定位。");
				navigator.geolocation.getCurrentPosition(({coords})=>{if(v.detail!==d)return;d.position=coords.latitude.toFixed(6)+","+coords.longitude.toFixed(6);
					Object.assign(v.proof,{position:d.position,accuracy:coords.accuracy,location_at:frappe.datetime.now_datetime()});dlg.hide();draw(v);feedback(v,"已取得现场定位，请保存草稿。");},()=>frappe.msgprint("未能获取定位，请核对浏览器定位权限。"));
			}}],primary_action_label:ed?"应用":"完成",primary_action(x){if(ed && notes.length && (x.note||"")!==(d.note||"")){d.note=x.note||"";v.proof.verified_delivery_note=d.note;}dlg.hide();draw(v);}});dlg.show();
	}
	function downloadCsv(filename,rows){
		const encode=x=>{let s=String(x??"");if(/^[=+@\-\t\r]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"';};
		const blob=new Blob(["\uFEFF",rows.map(row=>row.map(encode).join(",")).join("\r\n")],{type:"text/csv;charset=utf-8"});
		const url=URL.createObjectURL(blob),a=document.createElement("a");a.href=url;a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),3000);
	}
	function csvRows(text){
		const source=text.replace(/^\uFEFF/,""),sep=source.split(/\r?\n/,1)[0].includes("\t")?"\t":",",rows=[];
		let quoted=false,field="",row=[];
		for(let i=0;i<source.length;i++){
			const c=source[i];
			if(c==='"'){if(quoted&&source[i+1]==='"'){field+='"';i++;}else quoted=!quoted;}
			else if(!quoted&&c===sep){row.push(field.trim());field="";}
			else if(!quoted&&(c==="\n"||c==="\r")){row.push(field.trim());if(row.some(Boolean))rows.push(row);row=[];field="";if(c==="\r"&&source[i+1]==="\n")i++;}
			else field+=c;
		}
		if(quoted)throw Error("CSV 引号未闭合。");row.push(field.trim());if(row.some(Boolean))rows.push(row);return rows;
	}
	function importWeights(v){
		const d=v.detail,headers=["配送明细编号","食材名称","毛重kg","皮重kg"];
		const dlg=new frappe.ui.Dialog({title:"导入称重数据",fields:[
			{fieldname:"read_scale",fieldtype:"Button",label:"读取电子秤最新净重",async click(){
                if(!editable(v)||d!==v.detail)return;
                const weights=await api("scale_readings",{name:d.name,receipt:d.receipt});
                if(!editable(v)||d!==v.detail)return;
                const rows=d.lines.filter(r=>weights[r.id]&&!v.changes.has(r.id)&&r.actual==null);
                if(!rows.length)return frappe.msgprint("没有匹配的未填写明细。请核对电子秤上报的配送明细编号。");
                for(const r of rows){
                    const u=(r.unit||"").trim().toLowerCase(),factor=["kg","kilogram","kilograms","千克","公斤"].includes(u)?1:["g","gram","grams","克"].includes(u)?1000:u==="斤"?2:null;
                    const gross=weights[r.id].kg;
                    Object.assign(r,{weight:true,gross,tare:0,result:"待检查",accepted:0,rejected:0});
                    if(factor)r.actual=Number((gross*factor).toFixed(9));
                    changed(v,r);
                }
                dlg.hide();draw(v);feedback(v,"已读取 "+rows.length+" 行净重，请核对数量和质量后保存。");
            }},
            {fieldname:"template",fieldtype:"Button",label:"下载本批次模板",click:()=>downloadCsv(d.name+"-称重模板.csv",[headers,...d.lines.map(r=>[r.id,r.title,"",""])])},
			{fieldname:"file",fieldtype:"HTML",options:'<label>选择 UTF-8 CSV 文件<input type="file" accept=".csv,.tsv,text/csv"></label><p>按配送明细编号匹配。公斤、克和斤按净重填入实收数量，其他单位仅登记称重。导入后须核对质量。</p>'}],
			primary_action_label:"导入到当前草稿",async primary_action(){
				const file=dlg.$wrapper.find("input[type=file]")[0]?.files[0];if(!file)return frappe.msgprint("请选择称重文件。");
				if(v.detail!==d||!editable(v))return dlg.hide();
				try{
					const [head,...rows]=csvRows(await file.text()),cols=[headers[0],...headers.slice(2)].map(h=>head?.indexOf(h)??-1);
					if(cols.includes(-1))throw Error("文件缺少配送明细编号、毛重kg或皮重kg列。");
					const seen=new Set(),updates=[];
					for(const [ix,row] of rows.entries()){
						const [id,g,t]=cols.map(c=>row[c]??"");if(!g&&!t)continue;
						const r=line(v,id),gross=Number(g),tare=Number(t);
						if(!r||seen.has(id)||!g||!t||![gross,tare].every(Number.isFinite)||tare<0||gross<tare)
							throw Error("第 "+(ix+2)+" 行的编号重复、不属于本批，或重量无效。");
						seen.add(id);
						const u=(r.unit||"").trim().toLowerCase(),factor=["kg","kilogram","kilograms","千克","公斤"].includes(u)?1:["g","gram","grams","克"].includes(u)?1000:u==="斤"?2:null;
						updates.push([r,gross,tare,factor]);
					}
					if(!updates.length)throw Error("文件没有已填重量的明细。");
					if(v.detail!==d||!editable(v))return dlg.hide();
					for(const [r,gross,tare,factor] of updates){
						Object.assign(r,{weight:true,gross,tare,result:"待检查",accepted:0,rejected:0});if(factor)r.actual=Number(((gross-tare)*factor).toFixed(9));changed(v,r);
					}
					dlg.hide();draw(v);feedback(v,"已导入 "+updates.length+" 行称重，请核对质量后保存。");
				}catch(e){frappe.msgprint(esc(e.message));}
			}});dlg.show();
	}
	async function exportQueue(v){
		const args={...v.q,filters:v.list.get_filters_for_args(),limit:100},rows=[],seen=new Set();
		for(let offset=0;;offset+=100){
			const d=await api("board",{...args,offset});
			for(const r of d.rows){if(!seen.has(currentKey(r))){rows.push([r.name,r.receipt,r.vendor,r.site,r.at||r.expected,r.stage,r.done,r.total,r.issues]);seen.add(currentKey(r));}}
			if(d.offset!==offset||offset+d.rows.length>=d.total||!d.rows.length)break;
		}
		downloadCsv("食材扫码验收.csv",[["配送批次","验收单","供应商","食堂","到货或预计时间","状态","已核对项","明细项","异常项"],...rows]);
	}
	async function persist(v,submit=false){
		const d=v.detail;if(v.saving||!d?.receipt)return;
		if(!submit&&!dirty(v)){feedback(v,"草稿已是最新。");return;}
		const edits=d.lines.filter(r=>v.changes.has(r.id)).map(({id,actual,result,rejected,reason,verified,weight,gross,tare,note_exception,hold,photo})=>
			({id,actual,result,rejected,reason,verified:Number(verified),weight:Number(weight),gross,tare,note_exception,hold,photo}));
		v.saving=true;v.root.inert=true;
		try{
			const res=await api("save",{name:d.name,receipt:d.receipt,modified:d.modified,changes:edits,proof:v.proof,submit:Number(submit)});
			v.changes.clear();v.proof={};
			if(submit){v.q.tab="history";v.q.offset=0;v.q.period="";v.q.issues_only=0;v.root.querySelector("[name=issues]").checked=false;}
			await open(v,{name:d.name,receipt:res.receipt});await load(v);
			feedback(v,submit?(res.stock?"已提交验收，已生成入库单 "+res.stock:"已提交验收，本批无合格入库数量。"):"验收草稿已保存。");
		}finally{v.saving=false;v.root.inert=false;if(v.detail)draw(v);}
	}
	async function switchTab(v,tab,period="",issues=false){
		return discard(v,()=>{Object.assign(v.q,{tab,period,issues_only:Number(issues),offset:0});v.root.querySelector("[name=issues]").checked=issues;return load(v,true);});
	}
	async function act(v,el){
		const a=el.dataset.act,r=el.dataset.line&&line(v,el.dataset.line),d=v.detail;if(v.saving)return;
		switch(a){
			case "metric":{const key=el.dataset.metric;return ["today","month"].includes(key)?switchTab(v,"history",key):switchTab(v,"current","",key==="issues");}
			case "current":case "history":return switchTab(v,a);
			case "batch":{const b=v.data.rows[Number(el.dataset.index)];if(b&&currentKey(b)!==currentKey(d))return discard(v,()=>open(v,b));return;}
			case "prev":case "next":return discard(v,()=>{v.q.offset+=v.q.limit*(a==="next"?1:-1);return load(v,true);});
			case "filter":{const f=v.root.querySelector(".rc-filter");f.hidden=!f.hidden;el.setAttribute("aria-expanded",String(!f.hidden));if(!f.hidden)f.elements.search.focus();return;}
			case "retry":return load(v,true);
			case "settings":return settings(v);
			case "export":return exportQueue(v);
			case "manual":return manual(v);
			case "camera":return camera(v);
			case "start":return manual(v,d.name);
			case "proof":return proof(v);
			case "row":return editLine(v,r);
			case "row-photo":if(editable(v))return upload(v,r);return;
			case "bulk":if(editable(v)&&v.picked.size)return bulk(v);return;
			case "import":if(editable(v))return importWeights(v);return;
			case "save":if(editable(v))return persist(v);return;
			case "hold":{
				if(!editable(v))return;
				const rows=d.lines.filter(r=>v.picked.size?v.picked.has(r.id):issue(r));
				if(!rows.length)return frappe.msgprint("请先选择需要暂存的明细。");
				return frappe.confirm("将 "+rows.length+" 项标为暂存异常并保存草稿？",()=>{for(const r of rows){r.hold="暂存异常";changed(v,r);}draw(v);return persist(v);});
			}
			case "submit":
				if(d.lines.some(r=>!completed(r)||r.hold))return frappe.msgprint("请完成每行质量检查，并处理暂存异常或待补货事项。");
				return frappe.confirm("提交后将按已确认的合格数量入库，是否继续？",()=>persist(v,true));
			case "stock":return frappe.set_route("Form","Purchase Receipt",d.stock);
			case "print":if(dirty(v))return frappe.msgprint("请先保存草稿，再打印已保存的验收单。");
				window.open("/printview?doctype="+encodeURIComponent(TYPE)+"&name="+encodeURIComponent(d.receipt),"_blank","noopener");return;
		}
	}
	async function refresh(list){
		await Promise.all(["delivery_board","meal_purchase_order_list","receiving_board"].map(name=>{
			const path="/assets/tongjianyun/css/"+name+".css";return frappe.assets.load_asset(path,path+"?v=20261209.rc2");
		}));
		if(!active())return;
		list.page.main.addClass("po-list-host");list.page.wrapper?.addClass("po-list-page rc-list-page");
		current=views.get(list)||mount(list);return load(current,true);
	}
	window.addEventListener("beforeunload",e=>{if(current&&dirty(current)){e.preventDefault();e.returnValue="";}});
	frappe.tjyReceivingBoard={refresh};
	const listSettings=(frappe.listview_settings[TYPE]||={}),previousOnload=listSettings.onload;
	listSettings.onload=function(list){previousOnload?.call(this,list);list.make_new_doc=()=>{const v=views.get(list);if(v)camera(v);};};
	frappe.tjyMealDesk?.installLists();
})();
