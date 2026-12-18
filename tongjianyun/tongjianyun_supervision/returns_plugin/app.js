"use strict";

const $ = selector => document.querySelector(selector);
const form = $("#filters"), drawer = $("dialog"), login = $("#login");
const esc = value => String(value ?? "").replace(/[&<>"']/g, c =>
    ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const label = value => esc(value || "未记录");
const tag = value => {
    const style = {"采购退货":"good", "领料退库":"blue", "验收拒收":"amber", "已提交":"good", "草稿":"amber"};
    return `<span class="tag ${style[value] || ""}">${esc(value)}</span>`;
};
const money = value => value == null ? "待核价" : "¥ " + value.replace(/\B(?=(\d{3})+\.)/g, ",");
const price = doc => doc.money ? money(doc.amount) : "无金额权限";
let kind = "", current, applied, listVersion = 0, detailVersion = 0, historyIds = [];

async function request(path, options = {}) {
    const response = await fetch("api/" + path, {cache:"no-store", ...options});
    if (response.status === 401 && path !== "login") showLogin();
    if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw Error(data.error || "读取失败，请稍后刷新");
    }
    if (response.status === 204) return;
    return response.headers.get("Content-Type")?.includes("application/json") ?
        response.json() : response.blob();
}

function showLogin() {
    listVersion++;
    drawer.close();
    $("#loading").hidden = $("#logout").hidden = $("main").hidden = true;
    login.hidden = false;
    login.reset();
    form.reset();
    for (const element of form.querySelectorAll("select")) element.replaceChildren();
    for (const selector of ["tbody","article","#metrics","#kinds","#user","#notice","#scope","#total","#page"]) {
        $(selector).replaceChildren();
    }
    current = applied = null;
    kind = "";
    login.elements.login.focus();
}
const post = (path, payload) => request(path, {
    method:"POST", headers:{"Content-Type":"application/json","X-Returns":"1"}, body:JSON.stringify(payload)
});
login.onsubmit = async event => {
    event.preventDefault();
    $("#login-error").textContent = "";
    login.querySelector("button").disabled = true;
    try {
        await post("login", Object.fromEntries(new FormData(login)));
        login.reset();
        await load();
    } catch (err) {
        $("#login-error").textContent = err.message;
    } finally {
        login.querySelector("button").disabled = false;
    }
};
$("#logout").onclick = async () => {
    try {
        await post("logout");
        showLogin();
    } catch (err) { $("#notice").textContent = "退出失败，请重试"; }
};

function populate(options, params) {
    const choices = {school:"学校",canteen:"食堂",warehouse:"仓库",supplier:"供应商",state:"状态"};
    for (const [field,title] of Object.entries(choices)) {
        const el = form.elements[field];
        const rows = field === "school" ? options.schools.map(r => [r.code,r.title+" · "+r.code])
            : (field === "state" ? options.states : options[field]).map(value => [value,value]);
        el.replaceChildren(new Option("全部"+title,""), ...rows.map(([key,text]) => new Option(text,key)));
        el.value = params.get(field) || "";
    }
}
function metric(icon, title, value, masked=false) {
    return `<div class="metric">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="${icon}"/></svg>
        <span>${title}</span><b class="${masked?"masked":""}">${esc(value)}</b></div>`;
}
function render(data) {
    const summary = data.summary;
    $("#scope").textContent = "已授权 " + data.options.schools.length + " 所学校";
    $("#user").textContent = data.login;
    const value = summary.amount != null ? money(summary.amount) :
        summary.money ? summary.pending + " 单待核价" : "含未授权金额";
    $("#metrics").innerHTML = [
        metric("M5 5h14v16H5zM9 3h6v4H9zM9 11h6M9 15h4","退库单数", summary.count),
        metric("M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0M9 8l3 4 3-4m-6 5h6m-3-1v5","退库金额（元）",value,summary.amount==null),
        metric("M2 9l10-6 10 6M5 10v10h14V10m-16 10h18M10 20v-6h4v6","涉及学校",summary.schools),
        metric("M2 5h12v12H8m-4 0H2V5m12 4h4l4 5v3h-2m-4 0h-2M4 17a2 2 0 1 0 4 0 2 2 0 0 0-4 0m12 0a2 2 0 1 0 4 0 2 2 0 0 0-4 0","退货供应商",summary.suppliers)
    ].join("");
    $("#kinds").innerHTML = ["", ...data.options.kinds].map(k =>
        `<button data-kind="${esc(k)}" aria-pressed="${k===kind}" class="${k===kind?"active":""}">${esc(k||"全部记录")}<small>${k?data.counts[k]:Object.values(data.counts).reduce((a,b)=>a+b,0)}</small></button>`
    ).join("");
    $("tbody").innerHTML = data.rows.map(r => `<tr data-id="${r.id}">
        <td><button class="link">${esc(r.number)}</button><small>${r.day}</small></td>
        <td>${esc(r.title)}<small>${esc(r.canteen)}</small></td><td>${tag(r.kind)}</td>
        <td>${esc(r.warehouse||"—")}</td><td>${esc(r.supplier||"—")}</td><td class="num">${r.items}</td>
        <td class="num">${price(r)}</td><td>${tag(r.state)}</td><td><button class="link">详情 ›</button></td></tr>`).join("");
    $(".grid").scrollTop = 0;
    $("#empty").hidden = data.total !== 0;
    $("#empty").textContent = data.options.schools.length ? "暂无符合条件的单据" : "尚未授权学校，请联系插件管理员。";
    $("#total").textContent = `共 ${data.total} 张单据`;
    $("#page").textContent = `${data.page} / ${Math.max(1,Math.ceil(data.total/data.size))}`;
    $("#prev").disabled = data.page <= 1;
    $("#next").disabled = data.page * data.size >= data.total;
    $("#export").disabled = !data.exportable;
    $("#export").title = data.exportable ? "导出全部筛选明细" : "没有记录或部分学校未开通导出，请按学校筛选";
    if (data.total && !data.exportable) $("#notice").textContent = $("#export").title;
    if (data.exportable && !data.exportMoney) $("#notice").textContent = "部分学校未开通金额权限，导出将省略全部金额列。";
}

async function load(page=1) {
    const version = ++listVersion;
    const params = new URLSearchParams(new FormData(form));
    params.set("size", $("#size").value);
    params.set("page",page);
    params.set("kind",kind);
    $("#notice").textContent = "";
    $("#export").disabled = true;
    $(".ledger").setAttribute("aria-busy","true");
    try {
        const data = await request("list?"+params);
        if (version !== listVersion) return;
        applied = params;
        current = data;
        populate(data.options,params);
        render(data);
        $("#loading").hidden = login.hidden = true;
        $("main").hidden = $("#logout").hidden = false;
    } catch (err) {
        if (version !== listVersion) return;
        $("#loading").hidden = true;
        if ($("main").hidden) {
            showLogin();
            $("#login-error").textContent = err.message;
        } else {
            $("#notice").textContent = err.message;
            for (const s of ["tbody","#metrics","#total","#page","#kinds"]) $(s).replaceChildren();
            $("#prev").disabled = $("#next").disabled = true;
        }
    } finally {
        if (version === listVersion) $(".ledger").removeAttribute("aria-busy");
    }
}
function info(title, value) {
    return `<div><dt>${title}</dt><dd>${label(value)}</dd></div>`;
}
function contents(r) {
    const refs = {purchase:"采购订单",receipt:"入库单",issue:"领料单",acceptance:"验收单"};
    const sources = Object.entries(refs).filter(([key]) => r[key]).map(([key,title]) => {
        const source = r.sources[key];
        const caption = esc(title + " · " + r[key]);
        if (!source) return `<p class="reference">${caption}（仅单号）</p>`;
        return `<details><summary>${caption} · 查看原单快照</summary>
            <dl>${info("原单日期",source.day)}${info("经办人",source.operator)}</dl>
            ${source.lines.length ? `<div class="table-wrap"><table><thead><tr><th>原单行</th><th>食材</th>
                <th>批次</th><th class="num">原单数量</th></tr></thead><tbody>
                ${source.lines.map(item=>`<tr><td>${label(item.source_line)}</td><td>${esc(item.food)}</td>
                    <td>${label(item.lot)}</td><td class="num">${esc(item.qty)} ${esc(item.unit)}</td></tr>`).join("")}
            </tbody></table></div>` : "<p>未提供原单行</p>"}</details>`;
    }).join("");
    const files = !r.proof ? "未开通该校凭证查看权限" :
        r.files.map(f=>`<a class="related" href="api/doc/${r.id}/proof/${f.id}" download>↓ ${esc(f.title)}</a>`).join("") || "未附凭证";
    return `<div class="doc-title"><strong>${esc(r.number)}</strong>${tag(r.kind)}${tag(r.state)}</div>
        <dl>${info("学校 / 食堂",r.title+" · "+r.canteen)}${info("业务日期",r.day)}
        ${info("仓库",r.warehouse || (r.kind==="验收拒收"?"未入库":""))}${info("供应商",r.supplier || (r.kind==="领料退库"?"—":""))}
        ${info("经办人",r.operator)}${info("单据金额（元）",price(r))}${info("原因",r.reason)}${info("数据版本",String(r.revision))}</dl>
        <section><h2>食材明细 · ${r.items} 行</h2>
        <div class="table-wrap"><table><thead><tr><th>食材 / 规格</th><th>批次 / 原单行</th><th class="num">数量</th>
        ${r.money?'<th class="num">单价</th><th class="num">金额</th>':""}<th>原因</th></tr></thead><tbody>
        ${r.lines.map(line=>`<tr><td>${esc(line.food)}<small>${label(line.spec)}</small></td>
          <td>${label(line.lot)}<small>${esc(line.source_line||"—")}</small></td>
          <td class="num">${esc(line.qty)} ${esc(line.unit)}</td>
          ${r.money?`<td class="num">${esc(line.rate??"待核价")}</td><td class="num">${money(line.amount)}</td>`:""}
          <td>${label(line.reason||r.reason)}</td></tr>`).join("")}</tbody></table></div></section>
        <section><h2>原单追溯</h2>${sources}
        ${r.related.length?"<p>同校同来源记录（最近 20 张）</p>":""}
        ${r.related.map(t=>`<button class="related" data-id="${t.id}">${esc(t.number)} · ${esc(t.kind)} · ${t.day} · ${esc(t.state)} ›</button>`).join("")}
        </section><section><h2>相关凭证</h2><p>${files}</p></section>`;
}
async function openDoc(id) {
    const version = ++detailVersion;
    historyIds.push(id);
    $("#back").hidden = historyIds.length < 2;
    $("article").textContent = "正在读取详情…";
    if (!drawer.open) drawer.showModal();
    try {
        const r = await request("doc/"+id);
        if (version !== detailVersion || !drawer.open) return;
        $("article").innerHTML = contents(r);
        $("article").scrollTop = 0;
    } catch (err) {
        if (version === detailVersion) $("article").textContent = err.message;
    }
}
drawer.onclose = () => {
    detailVersion++;
    historyIds = [];
    $("article").replaceChildren();
    $("tr.selected")?.classList.remove("selected");
};
$("#back").onclick = () => { historyIds.pop(); openDoc(historyIds.pop()); };
$("#close").onclick = () => drawer.close();
$("article").onclick = e => {
    const row = e.target.closest("[data-id]");
    if (row) openDoc(row.dataset.id);
};
$("tbody").onclick = e => {
    const row = e.target.closest("[data-id]");
    if (row) { row.classList.add("selected"); openDoc(row.dataset.id); }
};
$("#kinds").onclick = e => {
    const tab = e.target.closest("button");
    if (tab) { kind = tab.dataset.kind; load(); }
};
form.onsubmit = event => { event.preventDefault(); load(); };
form.elements.q.oninput = () => {
    $("#export").disabled = true;
    $("#notice").textContent = "请按回车或点击查询，更新列表和导出范围。";
};
form.elements.q.onsearch = () => { if(!form.elements.q.value) load(); };
form.onchange = event => {
    if (event.target.name === "school") {
        for (const name of ["canteen","warehouse","supplier"]) form.elements[name].value="";
    }
    if (event.target.name !== "q") load();
};
$("#clear").onclick = () => { form.reset(); kind = ""; load(); };
$("#reload").onclick = () => load();
$("#size").onchange = () => load();
$("#prev").onclick = () => load(current.page-1);
$("#next").onclick = () => load(current.page+1);
$("#export").onclick = async () => {
    try {
        const blob = await request("export?" + applied);
        const anchor = document.createElement("a");
        anchor.href = URL.createObjectURL(blob);
        anchor.download = "退库监管明细.csv";
        anchor.click();
        setTimeout(()=>URL.revokeObjectURL(anchor.href),1000);
    } catch (err) { $("#notice").textContent = err.message; }
};
load();
