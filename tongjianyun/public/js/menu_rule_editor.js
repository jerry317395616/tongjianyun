frappe.tjyMenuRuleEditor = function (parent, context) {
    const root = $('<div class="tjy-recs">').appendTo(parent);
    const ages = ["2～3岁", "4～5岁", "6岁", "3～6岁"];
    const days = ["一", "二", "三", "四", "五"];
    const slots = ["早餐", "早点", "午餐", "午点", "晚餐"];
    const esc = (s) => frappe.utils.escape_html(String(s ?? ""));
    const icon = (s) => frappe.utils.icon(s, "sm");
    const button = (label, act, primary = false, disabled = false) =>
        `<button type="button" data-action="${act}" class="rec-button ${primary ? "rec-primary" : ""}" ${disabled ? "disabled" : ""}>${esc(label)}</button>`;
    const clone = (o) => JSON.parse(JSON.stringify(o));
    function equal(a, b) {
        if (a === b) return true;
        if (!a || !b || typeof a !== "object" || typeof b !== "object") return false;
        return Object.keys(a).length === Object.keys(b).length && Object.keys(a).every((k) => equal(a[k], b[k]));
    }
    const api = async (method, args, type = "POST") =>
        (await frappe.call({method: "tongjianyun.menu_recommendations." + method, args, type})).message;
    const info = (message) => frappe.show_alert({message, indicator: "green"});
    let company = context?.company || "", age = context?.age || ages[1], week = context?.week || "";
    let tab = context?.tab || "settings", meal = context?.slot || "午餐", key = context?.key || "";
    let data, config, trial, overrides = {}, busy = false, serial = 0, initialRoute;
    let contextBusy = false;
    const locked = new Set();
    const emptyPreferences = () => ({budget:"", seasonal:"", local:""});
    let preferences = emptyPreferences(), edits = {...preferences}, mode = "rotation";
    const pending = () => !equal(preferences, edits);
    const pinned = (keep) => Object.fromEntries(trial.cells.flatMap(c => c.dishes
        .filter(d => d.selected && keep(c, d)).map(d => [d.part, d.selected.bom])));
    root.html(`<div class="rec-context"><div class="rec-company"></div><div class="rec-week"></div>
        <label class="rec-age">儿童年龄组<select>${ages.map((a) => `<option ${a === age ? "selected" : ""}>${a}</option>`).join("")}</select></label></div>
        <div class="rec-body" aria-live="polite"></div>`);
    const body = root.find(".rec-body");
    function field(selector, label, options, onChange, query) {
        return frappe.ui.form.make_control({parent: root.find(selector), df: {
            fieldtype: "Link", fieldname: selector.slice(1), label, options, onchange: onChange, get_query: query
        }, render_input: true});
    }
    const companyField = !context && frappe.ui.form.make_control({
        parent: root.find(".rec-company"), render_input: true,
        df: {fieldtype: "Select", fieldname: "company", label: "园所", options: [], onchange: changeCompany}
    });
    async function changeCompany() {
        if (contextBusy) return;
        const next = companyField.get_value() || "";
        if (next === company) return;
        company = next;
        contextBusy = true;
        try { await weekField.set_value(""); } finally { contextBusy = false; }
        week = ""; tab = "settings"; await load();
    }
    const weekField = !context && field(".rec-week", "目标周食谱", "Meal Planning Week", async () => {
        if (contextBusy) return;
        week = weekField.get_value() || "";
        await load();
    }, () => ({filters: {company, docstatus: 0, review_pending: 0}}));
    root.find(".rec-age select").on("change", async function () {
        if (locked.size && !await confirm("切换年龄组将清除本次锁定和试排偏好，继续吗？")) {
            this.value = age; return;
        }
        age = this.value; await load();
    });
    if (context) {
        root.find(".rec-company,.rec-week").remove();
        root.find(".rec-context").addClass("rec-inline");
    }
    function signature() { return {company, age}; }
    function active() { return Boolean(data?.active && equal(config, data.active)); }
    async function load() {
        const ticket = ++serial;
        data = null; trial = null; overrides = {}; key = context?.key || "";
        preferences = emptyPreferences(); edits = {...preferences}; mode = "rotation"; locked.clear();
        if (!company) { body.text("请先选择园所。"); return; }
        body.text(tab === "preview" ? "正在生成本周推荐…" : "正在读取配餐规则…");
        try {
            const result = await api("settings", signature(), "GET");
            if (ticket !== serial) return;
            data = result; config = clone(week && tab === "preview" && data.active ? data.active : data.config);
            meal = [context?.slot, "午餐"].find(slot => config.slots.includes(slot)) || config.slots[0];
            await refreshTrial({}, ticket);
        } catch {
            if (ticket === serial) body.html(`<div class="rec-panel">无法读取规则或试排结果。${button("重新读取", "retry")}</div>`);
        }
    }
    async function refreshTrial(avoid = {}, ticket = ++serial) {
        if (!data.manage && !data.active) { trial = null; draw(); return; }
        const optimization = week && tab === "preview" ? {...preferences, avoid} : undefined;
        const result = await api("preview", {...signature(), week_name: week || undefined, config, overrides, optimization});
        if (ticket !== serial) return;
        if (result.alternatives?.length) {
            result.alternatives[0].cells = result.cells;
            result.cells = result.alternatives.find(o => o.mode === mode).cells;
        }
        trial = result;
        if (!trial.cells.some((c) => c.key === key)) {
            const first = trial.cells.find((c) => c.slot === meal && ["可填入", "待补充"].includes(c.status))
                || trial.cells.find((c) => c.slot === meal) || trial.cells[0];
            key = first.key;
        }
        draw();
    }
    async function start() {
        const requested = frappe.get_route()[1] || "";
        if (initialRoute === requested && data) { if (!busy) await load(); return; }
        initialRoute = requested;
        contextBusy = true;
        try {
            const choices = await api("company_choices", {}, "GET");
            companyField.df.options = ["", ...choices]; companyField.refresh();
            if (!choices.length) {
                company = ""; week = ""; data = null;
                root.find(".rec-context").hide();
                body.html(`<div class="rec-panel"><h3>尚未分配配餐园所</h3><p>请联系园所管理员，在「用户权限」为本账号分配对应的公司（园所），再重新读取。</p>${button("重新读取", "reload-scope")}</div>`);
                return;
            }
            root.find(".rec-context").show();
            const preferred = frappe.defaults.get_user_default("Company");
            let org = choices.includes(preferred) ? preferred : choices.length === 1 ? choices[0] : "";
            if (requested) {
                org = (await frappe.db.get_value("Meal Planning Week", requested, "company")).message?.company || "";
                if (!choices.includes(org)) {
                    company = ""; week = ""; data = null;
                    await companyField.set_value(""); await weekField.set_value("");
                    body.text("该周食谱所属园所不在当前账号的配餐范围。请选择有权限的园所。");
                    return;
                }
            }
            await companyField.set_value(org); company = org;
            await weekField.set_value(requested); week = requested;
            tab = requested ? "preview" : "settings";
        } catch {
            data = null;
            body.html(`<div class="rec-panel">未能载入配餐园所或目标周食谱，请检查网络和访问权限。${button("重新读取", "reload-scope")}</div>`);
            return;
        } finally { contextBusy = false; }
        await load();
    }
    const tabs = [["settings","规则设置"],["preview","试排预览"]];
    if (!context) tabs.push(["calendar","供餐周历"]);
    const pill = (s, tone = "") => `<span class="rec-pill ${tone}">${esc(s)}</span>`;
    const head = (ico, label, right = "") => `<div class="rec-head"><h3>${icon(ico)} ${label}</h3>${right}</div>`;
    function settingsView() {
        const locked = !data.manage ? "disabled" : "";
        const chip = (what, value, label, on) => `<button class="rec-chip ${on ? "chosen" : ""}" data-action="${what}" data-val="${esc(value)}" aria-pressed="${on}" ${locked}>${esc(label)}</button>`;
        const sample = trial?.cells.find((c) => c.slot === meal && c.dishes.length);
        return `<div class="rec-columns"><div class="rec-stack">
        <section class="rec-panel">${head("users", "适用范围", pill(age))}
          <label>每周供餐日</label><div class="rec-chips">${days.map((day, i) => chip("day", i, "周"+day, config.days.includes(i))).join("")}</div>
          <label>在园餐次</label><div class="rec-chips">${slots.map((s) => chip("slot", s, s, config.slots.includes(s))).join("")}</div></section>
        <section class="rec-panel">${head("list", "每餐搭配")}<div class="rec-chips">${config.slots.map((s) => `<button class="rec-chip ${s === meal ? "chosen" : ""}" data-action="meal" data-val="${s}">${s}</button>`).join("")}</div>
          <div class="rec-parts">${data.categories[meal].map((c) => [c,config.shape[meal][c]]).map(([c,n]) => `<div><b>${esc(c)}</b><span class="rec-step"><button aria-label="减少${esc(c)}" data-action="count" data-cat="${esc(c)}" data-val="-1" ${n === 0 ? "disabled" : locked}>−</button>${n}<button aria-label="增加${esc(c)}" data-action="count" data-cat="${esc(c)}" data-val="1" ${n === 3 ? "disabled" : locked}>＋</button></span></div>`).join("")}</div></section>
        <section class="rec-panel">${head("repeat", "菜品轮换", pill("优先考虑"))}
          ${[["no_repeat","相邻供餐日尽量不重复同一道菜","比较相同餐次，优先选择上个供餐日没出现过的菜品。"],["protein_rotation","荤菜优先轮换主食材","按配方中的禽肉、畜肉、水产及蛋类进行轮换。"]].map(([k,l,h]) => `<label class="rec-pref"><span><b>${l}</b><small>${h}</small></span><input data-action="pref" data-val="${k}" type="checkbox" role="switch" ${config[k] ? "checked" : ""} ${locked}></label>`).join("")}</section>
        </div><aside class="rec-stack"><section class="rec-panel rec-sample"><div class="rec-photo"><small>搭配预览</small><h2>${meal}怎么配</h2>${esc(age)}</div>
        <div class="rec-pad">${sample ? sample.dishes.map((d) => `<div class="rec-line">${pill(d.category)} <b>${esc(d.selected?.label || "待补充")}</b></div>`).join("") : '<p class="rec-muted">暂无可预览的推荐餐次。</p>'}
        ${button("查看整周试排", "preview")}</div></section>
        <section class="rec-panel">${head("shield", "必须满足")}<ul><li>本园已发布的适龄单份配方</li><li>菜品和配方均已启用</li><li>筛查已识别的禁用食材和做法</li><li>有特殊膳食安排的供餐日单独提示</li></ul><small>食材来源和现场做法由园方复核。</small></section></aside></div>`;
    }
    function planCard(option) {
        const s = option.summary;
        const selected = mode === option.mode;
        const amount = (value, unit) => value == null ? "资料待补" : esc(value) + " " + esc(unit);
        const row = (label, value) => `<div><dt>${label}</dt><dd>${value}</dd></div>`;
        const differences = option.cells.filter((c,i) => c.dishes.some((d,j) =>
            d.selected?.bom !== trial.cells[i].dishes[j]?.selected?.bom)).length;
        return `<button type="button" class="rec-plan" data-action="plan" data-val="${option.mode}" aria-pressed="${selected}">
            <div class="rec-head"><b>${esc(option.title)}优先</b>${pill(selected ? "当前方案" : differences ? differences+" 餐不同" : "与当前相同")}</div>
            ${s ? `<dl>
              ${row("周内重菜", s.repeated+" 种")}${row("与上周重复", s.overlap == null ? "无可比食谱" : s.overlap+" 种")}
              ${row("能量", amount(s.energy,"kcal"))}${row("蛋白质", amount(s.protein,"g"))}
              ${row("食材估价", s.cost == null ? "价格待补" : amount(s.cost.toFixed(2),s.currency))}
              ${row("需备食材",amount(s.ingredients,"种"))}
              ${preferences.budget ? row("超预算餐次", s.over == null ? "无法判断" : s.over+" 餐") : ""}
              ${row("库存未覆盖", s.shortage == null ? "待核对" : s.shortage+" 种")}
              ${row("纳入比较", s.meals+" 餐")}
            </dl><small>${s.estimated ? "含估算营养数据 · " : ""}${s.near.length ? "可核对临期批次 · "+esc(s.near.join("、")) : "请复核实际可用批次"}</small>`
            : "<small>暂无可完整比较的餐次，请核对权限和配方。</small>"}
        </button>`;
    }
    function optimizeView() {
        if (!trial.alternatives?.length) return "";
        const s = trial.alternatives.find(o => o.mode === mode).summary;
        const input = (field, label, example) => `<label>${label}<input class="form-control" data-pref="${field}"
            maxlength="${field === "budget" ? 8 : 100}" ${field === "budget" ? 'inputmode="decimal"' : ""}
            placeholder="${example}" value="${esc(edits[field]).replaceAll('"',"&quot;")}"></label>`;
        const detail = (label, items) => items?.length ? `<span><b>${label}</b> ${esc(items.join("、"))}</span>` : "";
        return `<section class="rec-optimization" aria-label="试排偏好和方案比较">
            <div class="rec-inputs">
                ${input("budget","人均每餐预算（本位币）","可选，如 6.50")}
                ${input("seasonal","应季食材","如 南瓜、萝卜")}
                ${input("local","本地可供应食材","如 青菜、苹果")}
                ${button("按偏好试排","optimize",true)}
            </div>
            <small>以上偏好仅本次有效，按手填食材名称匹配。预算用于优先排序，能量、蛋白质和估价均为人均每餐值。</small>
            <div class="rec-plans">${trial.alternatives.map(planCard).join("")}</div>
            <div class="rec-detail">${detail("周内重菜",s?.repeats)}${detail("上周也排过",s?.shared)}
                ${detail("偏好命中",s?.preferred)}${detail("补货待核对",s?.needed)}
                ${detail("缺少适用采购价",s?.unpriced)}</div>
            <details><summary>计算依据与缺失项</summary>
                <small>只比较已有及可填入的餐次。按菜品编码统计重菜种数，明细每组最多显示六种。能量和蛋白质按单人份配方取每餐平均值，达标情况请用周历的营养校验确认。</small>
                <small>成本按供餐日有效的默认采购价表、本位币和配方毛量估算，剔除厨房用水。缺价或采购属性不明确时不作预算结论。</small>
                <small>按计划人数和原料仓可追溯批次测算，扣除预留及其他周认领，优先核对有效期较短的批次。缺少权限、人数或批次依据时显示待核对。未抵扣在途、采购申请，实际补货请核对采购需求。</small>
            </details>
            <div class="rec-scope">${pill("本次已锁定 "+locked.size+" 道")}
              ${button("重排未锁定菜品","reroll")}${button("解除本次锁定","unlock",false,!locked.size)}
              <small>已编排餐次始终保留，关闭预览后解除本次锁定。</small>
            </div>
        </section>`;
    }
    function missingView() {
        const groups = new Map();
        for (const c of trial.cells) {
            if (c.status !== "待补充") continue;
            const missing = [...new Set(c.dishes.filter(d => !d.selected).map(d => d.category))];
            if (!missing.length) continue;
            const title = c.slot + "缺" + missing.join("、");
            if (!groups.has(title)) groups.set(title, {key:c.key,count:0});
            groups.get(title).count++;
        }
        if (!groups.size) return "";
        const links = Array.from(groups, ([title,g]) => `<button type="button" class="rec-link" data-action="gap"
            data-val="${esc(g.key)}">${esc(title)} · ${g.count} 餐 ›</button>`);
        return `<div class="rec-missing">${links.join("")}<span>未匹配到完整搭配，暂不填入。请核对配方的年龄、餐次、分类及限制条件。</span></div>`;
    }
    function previewView() {
        if (!trial) return '<section class="rec-panel"><h3>本年龄组还没有启用规则</h3><p>请由园务负责人或保健与食品安全员确认规则后启用。</p></section>';
        const cell = trial.cells.find((c) => c.key === key);
        const ready = trial.cells.filter((c) => c.status === "可填入").length;
        const gaps = trial.cells.filter((c) => c.status === "待补充").length;
        return `<div class="rec-band"><div><h3>${esc(trial.days[0])} — ${esc(trial.days.at(-1))}</h3><span>${esc(age)} · ${week ? esc(week) : "示例周 · 选择目标周食谱后可填入"}</span></div><b>${ready} 餐可填入 · ${gaps} 餐待补充</b></div>
        ${missingView()}
        ${optimizeView()}
        <div class="rec-columns rec-preview"><section class="rec-panel">${head("calendar", "本周餐表")}<div class="rec-scroll"><table><thead><tr><th>餐次</th>${trial.days.map((d,i) => `<th>周${days[i]}<small>${esc(d.slice(5))}</small></th>`).join("")}</tr></thead><tbody>
        ${slots.map((s) => `<tr><th>${s}</th>${trial.days.map((date) => {
            const c = trial.cells.find((v) => v.day === date && v.slot === s);
            const names = c.menu || c.dishes.map((d) => d.selected?.label || "缺"+d.category).join("、");
            const note = c.status === "已编排" ? "保留原餐" : c.dishes.some(d => locked.has(d.part)) ? "含锁定菜品" : c.status;
            return `<td><button type="button" class="rec-cell ${c.key === key ? "pick" : ""}" data-action="cell" data-val="${esc(c.key)}"><small>${esc(note)}</small>${esc(names)}</button></td>`;
        }).join("")}</tr>`).join("")}</tbody></table></div></section>
        <aside class="rec-panel">${head("list", esc(cell.day.slice(5))+" · "+esc(cell.slot), pill(cell.status))}
        ${cell.menu ? `<p>${esc(cell.menu)}</p><small>已保留当前编排。</small>` : ""}
        ${cell.dishes.map((d,i) => `<div class="rec-choice"><div>${pill(d.category)} <b>${esc(d.selected?.label || "缺少适龄配方")}</b><small>${esc(d.selected?.reason || "请在标准菜品库核对分类、餐次和配方发布状态。")}</small></div><div>
            ${trial.alternatives?.length && d.selected ? `<button type="button" class="rec-link" data-action="lock" aria-pressed="${locked.has(d.part)}" data-val="${i}">${locked.has(d.part) ? "解锁" : "锁定"}</button>` : ""}
            ${d.choices.length && !locked.has(d.part) ? `<button type="button" class="rec-link" data-action="swap" data-val="${i}">换菜</button>` : ""}</div></div>`).join("")}
        ${trial.alternatives?.length ? `<div class="rec-actions">${cell.dishes.length ? button("只重排本餐","reroll-meal") : ""}${button("只重排当天","reroll-day")}</div>` : ""}
        ${week && !trial.known_site ? '<div class="rec-note">周食谱尚未确定所属食堂，请另行核对特殊膳食安排。</div>' : ""}
        ${trial.special_days.includes(cell.day) ? '<div class="rec-note">当天有生效的特殊膳食安排，请单独核对特殊餐和交接。</div>' : ""}
        ${trial.can_fill && cell.status === "可填入" ? button("仅填入这一餐", "one") : ""}</aside></div>`;
    }
    function draw() {
        if (!data) return;
        const settings = tab === "settings";
        const canFill = trial?.can_fill && trial.cells.some((c) => c.status === "可填入") && (active() || data.manage);
        const status = active() ? "已启用 · V"+data.version : (equal(data.config,config) ? "草稿" : "未保存");
        body.html(`<div class="rec-title"><div><h2>${settings ? "配餐推荐规则" : "智能试排"} ${pill(settings ? status : "预览")}</h2>
        <p>${settings ? "设置每餐怎么搭配、菜品如何轮换，供周食谱编排时使用。" : "按规则推荐，选择方案后点击餐格换菜。确认后只填入草稿空餐。"}</p></div><div class="rec-actions">
        ${settings ? (data.manage ? button("保存草稿","save") : "") + button("试排一周","preview",!context)
            + (context && data.manage && !active() ? button("启用并查看推荐","activate",true) : "") :
            (data.manage && !active() ? button("仅启用规则","activate") : "") + button(active() ? "填入空白餐次" : "启用并填入周历", "apply",true,!canFill)}</div></div>
        <nav>${tabs.map(([k,n]) => `<button class="${tab === k ? "on" : ""}" data-action="${k}" ${k === "calendar" && !week ? "disabled" : ""}>${n}</button>`).join("")}</nav>
        ${trial?.catalog_message ? `<div class="rec-note" role="status">${esc(trial.catalog_message)}</div>` : ""}
        ${!settings && trial?.historical_days?.length ? `<div class="rec-note">${trial.historical_days.map(d => esc(d.slice(5))).join("、")} 为历史供餐日，请按当天实际情况核实。本次可填入其余供餐日。</div>` : ""}
        ${settings ? settingsView() : previewView()}`);
        editState();
    }
    function editState() {
        const dirty = pending();
        body.find('[data-action="optimize"]').text(dirty ? "更新方案" : "按偏好试排");
        body.find('[data-action="apply"],[data-action="one"]').prop("disabled", dirty || !trial?.can_fill ||
            !trial.cells.some(c => c.status === "可填入") || !(active() || data.manage));
    }
    root.on("input", "[data-pref]", function () {
        edits[this.dataset.pref] = this.value;
        editState();
    });
    async function changeConfig(action, value, category) {
        if (!data.manage) return;
        if (locked.size && !await confirm("修改搭配规则将重新试排并清除本次锁定，继续吗？")) { draw(); return; }
        const previous = clone(config);
        if (action === "day" || action === "slot") {
            const list = action === "day" ? "days" : "slots";
            const val = action === "day" ? Number(value) : value;
            const values = config[list];
            if (values.includes(val) && values.length === 1) { frappe.show_alert("请至少保留一项"); return; }
            const allowed = values.includes(val) ? values.filter((v) => v !== val) : [...values,val];
            config[list] = (action === "day" ? [0,1,2,3,4] : slots).filter((v) => allowed.includes(v));
            if (!config.slots.includes(meal)) meal = config.slots[0];
        } else if (action === "count") {
            config.shape[meal][category] += Number(value);
            if (!Object.values(config.shape[meal]).some(Boolean)) { config = previous; frappe.show_alert("每餐至少保留一道菜"); return; }
        } else { config[value] = !config[value]; }
        const previousOverrides = overrides;
        overrides = {};
        try { await refreshTrial(); locked.clear(); }
        catch (err) { overrides = previousOverrides; config = previous; draw(); throw err; }
    }
    function swap(cell, index) {
        const dish = cell.dishes[index];
        const dialog = new frappe.ui.Dialog({title: "替换"+dish.category, fields: [{fieldtype:"HTML",fieldname:"choices"}]});
        const box = dialog.fields_dict.choices.$wrapper.addClass("tjy-recs");
        box.html(`<div class="rec-band"><div><small>当前菜品</small><h3>${esc(dish.selected?.label)}</h3></div></div>` +
            dish.choices.map((d,i) => `<button type="button" class="rec-option" data-index="${i}"><b>${esc(d.label)}</b><small>${esc(d.reason)}</small></button>`).join(""));
        box.on("click", "button", async function () {
            const old = {...overrides};
            // Pin the other previewed portions so swapping one dish changes only that dish.
            overrides = pinned(() => true);
            overrides[dish.part] = dish.choices[Number(this.dataset.index)].bom;
            dialog.hide(); busy = true;
            try { await refreshTrial(); } catch { overrides = old; } finally { busy = false; }
        });
        dialog.show();
    }
    const confirm = (message) => new Promise((resolve) => frappe.confirm(message, () => resolve(true), () => resolve(false)));
    async function rearrange(action, cell, targetMode) {
        const old = {overrides, preferences, mode, trial};
        const reroll = action.startsWith("reroll");
        const targeted = (c, d) => !locked.has(d.part) &&
            (action === "reroll-meal" ? c.key === cell.key : action === "reroll-day" ? c.day === cell.day : true);
        const avoid = reroll ? pinned(targeted) : {};
        if (reroll && !Object.keys(avoid).length) return frappe.show_alert("没有可重排的菜品，请先核对锁定和适用餐次。");
        if (action === "plan") {
            const option = trial.alternatives.find(o => o.mode === targetMode);
            if (!option || targetMode === mode) return;
            const pins = pinned((_, d) => locked.has(d.part));
            const matches = option.cells.every(c => c.dishes.every(d => !pins[d.part] || pins[d.part] === d.selected?.bom));
            if (!matches) return frappe.show_alert("另一方案包含已锁定的不同菜品，请先重排未锁定菜品。");
            mode = targetMode; trial.cells = option.cells; draw(); return;
        }
        if (action === "optimize") preferences = {...edits};
        overrides = pinned((c, d) => !targeted(c, d));
        body.attr("aria-busy","true");
        try {
            await refreshTrial(avoid);
            const updated = pinned(targeted);
            if (reroll && Object.entries(avoid).every(([p,bom]) => updated[p] === bom))
                frappe.show_alert("当前规则和食材限制下没有其他可替换配方。");
        } catch {
            ({overrides, preferences, mode, trial} = old);
            draw();
            frappe.show_alert("试排未更新，已保留上次方案。请核对偏好和配方。");
        } finally { body.removeAttr("aria-busy"); }
    }
    async function handle(action, el) {
        if (action === "reload-scope") return start();
        if (action === "retry") return load();
        if (!data) return;
        const cell = trial?.cells.find(c => c.key === key);
        if (action === "lock") {
            const dish = cell.dishes[Number(el.dataset.val)];
            if (locked.has(dish.part)) locked.delete(dish.part); else locked.add(dish.part);
            draw(); return;
        }
        if (action === "unlock") { locked.clear(); draw(); return; }
        if (action === "plan" || action === "optimize" || action.startsWith("reroll"))
            return rearrange(action, cell, el.dataset.val);
        if (["day","slot","count","pref"].includes(action)) return changeConfig(action, el.dataset.val, el.dataset.cat);
        if (action === "meal") { meal = el.dataset.val; draw(); return; }
        if (action === "cell" || action === "gap") {
            key = el.dataset.val;
            draw();
            if (action === "gap") body.find(".rec-preview aside")[0]?.scrollIntoView({block:"nearest"});
            return;
        }
        if (action === "swap") return swap(trial.cells.find((c) => c.key === key), Number(el.dataset.val));
        if (action === "settings" || action === "preview") {
            if (action === "preview" && week && tab !== "preview" && !trial?.alternatives?.length) {
                tab = action;
                try { await refreshTrial(); } catch { tab = "settings"; draw(); }
                return;
            }
            tab = action; draw(); return;
        }
        if (action === "calendar") return frappe.set_route("Form", "Meal Planning Week", week);
        if (action === "save" || action === "activate") {
            if (action === "activate" && !await confirm("启用这组配餐规则，供本园后续编排选用？")) return;
            data = await api("save_rule", {...signature(), config, stamp: data.stamp, activate: action === "activate" ? 1 : 0});
            config = clone(data.config); draw(); info(action === "save" ? "规则草稿已保存" : "配餐规则已启用");
            if (context && action === "activate") await context.finish(false);
            return;
        }
        if (["one","apply"].includes(action) && week && trial) {
            if (pending() || !trial.can_fill) return;
            const selected = Object.fromEntries(trial.cells.filter((c) => c.status === "可填入" && (action === "apply" || c.key === key))
                .map((c) => [c.key,c.dishes.map((d) => d.selected.bom)]));
            const n = Object.keys(selected).length;
            if (!n || !await confirm(`${active() ? "" : "启用当前规则，并"}将推荐填入 ${n} 个空白餐次？已编排、停餐和待补充的餐次会保留。`)) return;
            const confirmed = pinned(c => Object.hasOwn(selected, c.key));
            const result = await api("apply",{...signature(),week_name:week,modified:trial.modified,selected,overrides:confirmed,
                version:data.version,stamp:data.stamp,activate_config:active() ? undefined : config});
            info(`已填入 ${result.count} 餐`);
            if (context) await context.finish(true);
            else await load();
        }
    }
    root.on("click", "[data-action]", async function () {
        if (busy) return;
        busy = true; root.find(".rec-context").prop("inert", true);
        try { await handle(this.dataset.action,this); } finally { busy = false; root.find(".rec-context").prop("inert", false); }
    });
    return context ? load : start;
};
