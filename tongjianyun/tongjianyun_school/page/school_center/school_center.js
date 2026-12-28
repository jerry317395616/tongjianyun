(() => {
  const PAGE = "school-center",
    ROOT = "tongjianyun.tongjianyun_school.";
  const esc = (v) =>
    String(v ?? "").replace(
      /[&<>"']/g,
      (x) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[x])
    );
  const button = (act, label, key = "", cls = "") =>
    `<button type="button" class="${cls}" data-do="${act}" data-key="${esc(key)}">${esc(label)}</button>`;
  const empty = (label) => `<div class="sc-empty">${esc(label)}</div>`;
  const options = (obj, value) =>
    Object.entries(obj)
      .map(([k, title]) => `<option value="${esc(k)}" ${k === value ? "selected" : ""}>${esc(title)}</option>`)
      .join("");
  const select = (name, title, obj, value) =>
    `<select data-filter="${name}" aria-label="${title}">${options(obj, value)}</select>`;
  const group = (title, body, more = "") =>
    `<section class="sc-box"><header><h3>${esc(title)}</h3>${more}</header>${body}</section>`;
  const table = (headers, rows, actions = null) =>
    rows.length
      ? `<div class="sc-table"><table><thead><tr>${headers.map((h) => `<th>${esc(h)}</th>`).join("")}${
          actions ? "<th>操作</th>" : ""
        }</tr></thead><tbody>${rows
          .map(
            (r, i) =>
              `<tr>${r.map((v) => `<td>${esc(v ?? "—")}</td>`).join("")}${
                actions ? `<td>${actions(i)}</td>` : ""
              }</tr>`
          )
          .join("")}</tbody></table></div>`
      : empty("该范围内暂无记录");
  const call = async (method, args = {}, post = false) =>
    (await frappe.call({ method: ROOT + method, args, type: post ? "POST" : "GET" })).message;
  const safeCSV = (value) => {
    const str = String(value ?? "");
    return '"' + (/^[\s]*[=+\-@\t\r\n]/.test(str) ? "'" : "") + str.replaceAll('"', '""') + '"';
  };
  const printGrid = (title, grid, desc, mode) => {
    if (mode === "导出") {
      const csv = [grid.headers, ...grid.rows].map((row) => row.map(safeCSV).join(",")).join("\r\n");
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob(["\ufeff", csv], { type: "text/csv;charset=utf-8" }));
      a.download = title + ".csv";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
      return;
    }
    const frame = document.createElement("iframe");
    frame.style.cssText = "position:fixed;width:1px;height:1px;bottom:0;border:0";
    frame.onload = () => {
      frame.contentWindow.focus();
      frame.contentWindow.print();
      setTimeout(() => frame.remove(), 60000);
    };
    frame.srcdoc = `<!doctype html><html lang="zh"><meta charset="utf-8"><title>${esc(
      title
    )}</title><style>@page{size:landscape;margin:12mm}body{font:13px sans-serif}table{border-collapse:collapse;width:100%;font-size:11px}th,td{border:1px solid #aaa;padding:6px;overflow-wrap:anywhere}tr{break-inside:avoid}img{max-width:130px;max-height:100px}</style><h2>${esc(
      title
    )}</h2><p>${esc(desc)}</p>${table(grid.headers, grid.rows)}<p>${esc(grid.notes?.join(" "))}</p>${
      grid.photo
        ? `<img alt="凭证" style="max-height:250px;max-width:350px" src="data:image/jpeg;base64,${esc(
            grid.photo
          )}">`
        : ""
    }</html>`;
    document.body.appendChild(frame);
  };
  const hints = {
    review: "整单评价只显示已全部验收入库的订单。部分到货请在验收时记录差异。",
    binding: "按本校和食堂登记品种，九折请填 90。复核后在本校供货价中维护执行价格。",
    loss: "记录损耗原因和数量。通过复核后由库管核对原单并办理库存扣减。",
    issue: "提交领用需求，经复核后由库管办理出库。",
    checks: "登记当天晨午检。异常须填写原因和处置。检查结果同步监管记录，照片仅供校内查阅。",
    contacts: "保存学校接收人名单。未配置短信通道时仅可用本机短信应用确认发送。",
    panels: "工作台按选定日期统计已提交记录，整改按到期日统计。",
    mealphoto: "保存校内留档照片，照片不会自动公示。",
    visit: "安排陪餐时间与人员，可在陪餐预约与审核中办理预约。",
    plan: "维护分项采购计划。按带量食谱采购请使用食谱转采购。",
  };
  const shortcuts = { nutrition: "meal", stock: "inbound", safety: "samples" };
  function takeIssueTarget() {
    const query = new URLSearchParams(window.location?.search || "");
    const params = frappe.route_options || {};
    if (!query.has("tjy_issue") && !Object.hasOwn(params, "tjy_issue")) return;
    const target = {};
    for (const field of ["company", "canteen", "day", "issue"]) {
      const name = "tjy_" + field;
      target[field] = query.get(name) ?? params[name];
      query.delete(name);
      delete params[name];
    }
    if (window.location?.search) {
      const { pathname, hash } = window.location;
      window.history.replaceState(window.history.state, "", pathname + (query.size ? "?" + query : "") + hash);
    }
    return target;
  }
  const accounts = {
    users: "用户管理",
    positions: "岗位与权限",
    review: "权限检查",
    handover: "离职交接",
    history: "操作日志",
  };
  function setup(wrapper) {
    const page = frappe.ui.make_app_page({ parent: wrapper, title: "学校管理中心", single_column: true });
    const guide = frappe.tjySuite?.setupGuide?.(page, PAGE);
    if (guide) {
      wrapper.scShow = guide;
      return;
    }
    const root = document.createElement("div");
    root.className = "tjy-sc";
    page.main.empty().append(root);
    const ui = {
      company: "",
      canteen: "",
      day: "",
      start: "",
      end: "",
      key: "home",
      tab: "todos",
      panel: "",
      find: "",
    };
    let opt,
      data,
      area,
      links,
      serial = 0,
      grid,
      entries,
      plans,
      dialog,
      busy = false;
    const scope = () => ({ company: ui.company, canteen: ui.canteen });
    const range = () => ({ ...scope(), start: ui.start, end: ui.end });
    const school = () => opt.schools.find((v) => v.name === ui.company);
    const site = () => school().sites.find((v) => v.name === ui.canteen);
    const getReport = (k) => Object.values(data.reports).find((g) => Object.hasOwn(g, k))?.[k];
    const native = (labels) =>
      labels
        .filter((label) => links.has(label))
        .map((label) => `<a href="${esc(links.get(label))}">${esc(label)}<span>›</span></a>`)
        .join("");
    function tools() {
      const extra = [];
      const org = data.organization;
      if (ui.key === "profile" && org?.view) {
        extra.push(button("org", "部门 · 组织架构", "tree"));
        if (org.staff) extra.push(button("org", "员工档案", "staff"));
        if (org.jobs) extra.push(button("org", "岗位管理", "jobs"));
        if (org.attendance) extra.push(button("org", "员工考勤", "attendance"));
      }
      if (ui.key === "stock" && area.links.includes("实时库存与效期"))
        for (const [dt, title] of [
          ["Warehouse", "库房管理"],
          ["Stock Entry", "出库与调拨"],
          ["Stock Reconciliation", "盘点历史"],
        ])
          if (frappe.model?.can_read?.(dt)) extra.push(button("list", title, dt));
      if (area.key === "people") {
        if (data.accounts) {
          for (const [k, title] of Object.entries(accounts)) {
            if (k !== "users" || !org?.view) extra.push(button("accounts", title, k));
          }
        }
        if (data.menus) extra.push(button("menus", "角色与菜单权限"));
      }
      if (["nutrition", "purchase"].includes(ui.key) && data.procure)
        extra.push(button("panel", "食谱转采购", "procure", ui.panel === "procure" ? "on" : "primary"));
      if (getReport(shortcuts[ui.key]))
        extra.push(
          button(
            "panel",
            { nutrition: "查看食谱成本", stock: "进销存报表", safety: "监管局报表" }[ui.key],
            shortcuts[ui.key]
          )
        );
      for (const [k, v] of Object.entries(data.registers))
        if (v.area === ui.key) extra.push(button("panel", v.label, k, ui.panel === k ? "on" : ""));
      const labels = ["profile","people"].includes(ui.key)
        ? area.links.filter(x => x !== "部门" && !(org?.view && ["职务","员工档案"].includes(x))) : area.links;
      return extra.join("") + native(labels);
    }
    function top() {
      return `<div class="sc-top"><div><h2>${esc(area.title)}</h2><small>更新于 ${esc(
        data.now.slice(11)
      )}</small></div><div class="sc-tools">${data.supplier ? button("vendor", "供应商协同") : ""}${data.mobile ? button("mobile", "移动工作台") : ""}${data.publishing ? button("publish", "家校公示管理", "", "primary") : ""}${select(
        "company",
        "选择学校",
        Object.fromEntries(opt.schools.map((r) => [r.name, r.name])),
        ui.company
      )}${
        site()
          ? select(
              "canteen",
              "选择食堂",
              Object.fromEntries(school().sites.map((r) => [r.name, r.label])),
              ui.canteen
            )
          : ""
      }<input aria-label="业务日期" type="date" value="${ui.day}" data-filter="day">${button(
        "reload",
        "刷新"
      )}</div></div>
 <nav aria-label="学校管理">${data.areas
   .map((r) => button("go", r.title, r.key, r.key === ui.key ? "on" : ""))
   .join("")}</nav>`;
    }
    function taskList(key) {
      if (key === "late") return late();
      if (key === "waiting") return data.waiting.filter(t => !t.blocked);
      if (key === "blocked") return data.waiting.filter(t => t.blocked);
      if (key === "review") return data.todos.filter(t =>
        /审核|复核|审批/.test(t.action?.label || t.title) || /^(审核|复核|审批)/.test(t.title));
      return data[key];
    }
    function tasks() {
      const ts = taskList(ui.tab);
      return group(
        "工作任务",
        `<div class="sc-list">${
          ts
            .map(
              (t, i) =>
                `<article><div><strong>${esc(t.title)}</strong><small>${esc(t.detail)}</small></div><span class="${
                  isOverdue(t) && ui.tab !== "completed" ? "warn" : ""
                }">${esc(t.date?.slice(5) || "")}</span>${
                  t.action?.kind === "form" && t.action.name && t.action.doctype
                    ? button("task", t.action.label || "查看", i, "link")
                    : native(["我的工作台"])
                }</article>`
            )
            .join("") || empty("当前没有该类任务")
        }</div>`,
        `<div class="sc-inline">${[
          ["todos", "待我办理"],
          ["review", "待复核"],
          ["waiting", "等待他人"],
          ["blocked", "前置未完成"],
          ["late", "已逾期"],
          ["completed", "已完成"],
        ]
          .map(([key, title]) =>
            button(
              "queue",
              title + " " + taskList(key).length,
              key,
              ui.tab === key ? "on" : "link"
            )
          )
          .join("")}</div>`
      );
    }
    function home() {
      const overdue = late().length;
      const stats = [
        ["待我办理", data.todos.length, "todos"],
        ["已逾期", overdue, "late"],
        ["前置未完成", taskList("blocked").length, "blocked"],
        ["近期完成", data.completed.length, "completed"],
      ];
      return `<div class="sc-metrics">${stats
        .map(
          ([name, n, key]) =>
            `<button data-do="queue" data-key="${key}"><span>${name}</span><b>${n}</b><span>›</span></button>`
        )
        .join("")}</div>
 ${
   data.nodes.length
     ? group(
         "供餐周进度",
         `<div class="sc-flow">${data.nodes
           .map(
             (n, i) =>
               `<div data-state="${esc(n.state)}"><i>${i + 1}</i><strong>${esc(n.title)}</strong><small>${esc(
                 n.label
               )}</small></div>`
           )
           .join("")}</div>`,
         native(["我的工作台"])
       )
     : ""
 }
 <div class="sc-columns"><div class="sc-main" data-queue>${tasks()}</div><aside>${
        data.safety.length
          ? group(
              "当日食安",
              `<div class="sc-safety">${data.safety
                .map(
                  (s) =>
                    `<div class="${s.warn ? "warn" : ""}">${esc(s.label)}<b>${s.count}</b><small>${esc(
                      s.hint
                    )}</small></div>`
                )
                .join("")}</div>`,
              button("go", "查看", "safety", "link")
            )
          : ""
      }${group(
        "常用入口",
        `<div class="sc-links">${native(area.links) || empty("请在上方选择业务")}</div>`
      )}</aside></div>
 ${
   data.days.length
     ? `<div class="sc-days">${data.days
         .map((d) => button("day", d.date.slice(5) + " · " + d.status, d.date, ui.day === d.date ? "on" : ""))
         .join("")}</div>`
     : ""
 }`;
    }

    function organizationHeader() {
      const secondary = tools();
      const schools = Object.fromEntries(opt.schools.map((r) => [r.name, r.name]));
      return `<div class="sc-top so-top"><div><h2>${esc(area.title)}</h2><small>更新于 ${esc(data.now.slice(11))}</small></div>
        <div class="sc-tools">${select("company", "选择学校", schools, ui.company)}
          ${data.accounts ? button("accounts", accounts.users, "users") : ""}
          ${secondary ? '<button type="button" data-do="org-tools" aria-expanded="false">更多设置 ▾</button>' : ""}
          ${button("reload", "刷新")}
        </div></div>
        ${secondary ? `<div class="sc-box sc-catalog so-more" hidden><div class="sc-links">${secondary}</div></div>` : ""}
        <div data-content class="sc-main"></div>`;
    }
    function draw() {
      if (ui.key === "people" && data.organization?.view) {
        root.innerHTML = organizationHeader();
        return;
      }
      const rep =
        ui.key === "reports"
          ? Object.entries(data.reports)
              .map(
                ([title, group]) =>
                  `<div class="sc-links"><strong>${esc(title)}</strong>${Object.entries(group)
                    .map(([k, n]) => button("panel", n, k, k === ui.panel ? "on" : ""))
                    .join("")}</div>`
              )
              .join("")
          : "";
      const content = tools();
      root.innerHTML =
        top() +
        (!ui.canteen && ui.key !== "people" ? empty("当前学校暂无可用食堂，您可以先维护学校基础资料。") : "") +
        (ui.key === "home"
          ? home()
          : `<div class="sc-box sc-catalog">${rep}<div class="sc-links">${
              content || (!rep ? empty("本岗位暂无可用入口") : "")
            }</div></div><div data-content class="sc-main"></div>`);
      root.querySelector("nav .on")?.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
    function showGrid() {
      const target = root.querySelector("[data-result]");
      if (!target) return;
      const term = ui.find.toLowerCase().trim(),
        indices = [];
      grid.rows.forEach((row, i) => {
        if (!term || row.join(" ").toLowerCase().includes(term)) indices.push(i);
      });
      target.innerHTML = table(
        grid.headers,
        indices.map((i) => grid.rows[i]),
        entries
          ? (i) => button("record", "查看", indices[i], "link")
          : plans
          ? (i) =>
              button(
                "plan",
                plans[indices[i]].quotes.length
                  ? "生成订单草稿"
                  : plans[indices[i]].request
                  ? "查看进度"
                  : "生成采购申请",
                indices[i],
                "link"
              )
          : null
      );
      root.querySelector("[data-count]").textContent = "共 " + indices.length + " 条";
    }
    function asGrid(result, spec) {
      const keys = spec.fields.map((f) => f.label);
      const business = ui.panel === "binding" ? ["折后单价"] : [];
      return {
        headers: ["日期", ...keys, ...business, "状态", "登记人", "更新时间", ...(spec.image ? ["图片"] : [])],
        rows: result.rows.map((row) => [
          row.day,
          ...spec.fields.map((f) => result.options[f.type]?.[row.values[f.label]] || row.values[f.label]),
          ...business.map((k) => row.values[k]),
          row.stock_status || row.state,
          row.owner,
          row.version.slice(0, 19),
          ...(spec.image ? [row.image ? "已上传" : "—"] : []),
        ]),
      };
    }
    async function panel(target) {
      const k = ui.panel,
        spec = data.registers[k],
        report = getReport(k),
        host = root.querySelector("[data-content]");
      if (!host || !k) return;
      const id = ++serial;
      grid = entries = plans = null;
      host.innerHTML = empty("正在读取记录…");
      try {
        const result = await (spec
          ? call("registers.read", { ...range(), kind: k })
          : report
          ? call("reports.read", { ...range(), view: k })
          : call("api.plans", range()));
        if (id !== serial) return;
        if (spec) {
          entries = result;
          grid = asGrid(result, spec);
        } else if (report) grid = result;
        else {
          plans = result;
          grid = {
            headers: ["供餐周起始", "周食谱", "采购申请", "当前环节", "下一步", "可用报价"],
            rows: plans.map((p) => [p.day, p.week, p.request || "—", p.stage, p.next_step, p.quotes.length]),
          };
        }
        const selectors =
          report && ui.key !== "reports"
            ? select(
                "panel",
                "报表类型",
                Object.values(data.reports).find((g) => g[k]),
                k
              )
            : "";
        const hint =
          hints[k] ||
          grid.notes?.join(" ") ||
          (plans ? "仅显示已提交的周食谱。有已确认报价时可生成订单草稿，其余先办理申请和询价。" : "");
        host.innerHTML = `<section class="sc-box sc-grid"><header><h3>${esc(
          spec?.label || report || "食谱转采购"
        )} <small data-count></small></h3><div class="sc-tools">${selectors}${
          spec?.static
            ? ""
            : `<input aria-label="开始日期" data-filter="start" type="date" value="${ui.start}"> 至 <input aria-label="结束日期" data-filter="end" type="date" value="${ui.end}">`
        }<input type="search" placeholder="筛选当前表格" aria-label="筛选当前表格" value="${esc(
          ui.find
        )}" data-search>${plans ? "" : button("print", "打印") + button("export", "导出")}${
          spec ? button("edit", "＋ 新增", "", "primary") : ""
        }</div></header>${hint ? `<p>${esc(hint)}</p>` : ""}<div data-result></div></section>`;
        showGrid();
        if (target) {
          const index = entries.rows.findIndex((row) => row.key === target.issue && row.day === target.day);
          const row = entries.rows[index];
          if (row?.candidate && row.stock_status === "待核对补录" && !row.stock) detail(index);
          else frappe.show_alert("原申请状态已变化或暂无可核对的补录单，请查看当日出库申请。");
        }
      } catch (e) {
        if (id === serial) host.innerHTML = empty("暂时无法加载，请核对权限和起止日期后刷新。");
        throw e;
      }
    }
    function close() {
      if (dialog) {
        dialog.close();
        dialog.remove();
        dialog = null;
      }
    }
    function modal(title, body, footer = "") {
      close();
      dialog = document.createElement("dialog");
      dialog.className = "tjy-sc sc-dialog";
      dialog.innerHTML = `<header><h3>${esc(title)}</h3>${button(
        "close",
        "关闭"
      )}</header><div class="sc-scroll">${body}</div><footer>${footer}</footer>`;
      root.append(dialog);
      dialog.showModal();
      dialog.addEventListener("cancel", close);
    }
    function form(index) {
      const spec = data.registers[ui.panel],
        row = entries.rows[index];
      const controls = spec.fields
        .map(({ label, type, required }) => {
          const val = row?.values[label] || "",
            attrs = `name="${esc(label)}" ${required ? "required" : ""}`;
          const choices =
            entries.options[type] ||
            (type.includes("/") ? Object.fromEntries(type.split("/").map((v) => [v, v])) : null);
          if (choices && ["food", "product"].includes(type) && Object.keys(choices).length > 24) {
            return `<label>${esc(label)}<input ${attrs} value="${esc(
              val
            )}" list="sc-items" autocomplete="off" placeholder="搜索名称或编号，选择匹配项"><datalist id="sc-items">${Object.entries(
              choices
            )
              .map(([id, title]) => `<option value="${esc(id)}" label="${esc(title)}"></option>`)
              .join("")}</datalist></label>`;
          }
          if (choices)
            return `<label>${esc(label)}<select ${attrs}><option value="">${
              Object.keys(choices).length ? "请选择" : "暂无可选项，请先维护档案"
            }</option>${options(choices, val)}</select></label>`;
          const number = ["qty", "temp", "score", "pct", "count"].includes(type),
            input = number ? "number" : type === "phone" ? "tel" : type;
          return `<label>${esc(label)}${required ? "" : "（选填）"}<input type="${input}" ${attrs} value="${esc(
            val
          )}" maxlength="140" ${number ? 'step="any" min="0"' : ""}></label>`;
        })
        .join("");
      modal(
        (row ? "编辑" : "新增") + spec.label,
        `<form><label>业务日期<input type="date" name="day" required value="${esc(
          row?.day || ui.day
        )}"></label>${controls}${
          spec.image
            ? `<label>凭证图片（4 MB 以内）<input type="file" accept="image/jpeg,image/png,image/webp" name="image" ${
                ui.panel === "mealphoto" && !row?.image ? "required" : ""
              }></label>`
            : ""
        }<p>${esc(hints[ui.panel] || "")}</p></form>`,
        button("close", "取消") + button("save", spec.review ? "保存草稿" : "保存", index, "primary")
      );
    }
    function detail(i) {
      const row = entries.rows[i],
        k = ui.panel,
        spec = data.registers[k];
      const details = grid.headers
        .map((name, j) => `<div><small>${esc(name)}</small>${esc(grid.rows[i][j])}</div>`)
        .join("");
      const actions = [];
      if (row.edit && ["草稿", "在用", "已退回"].includes(row.state)) {
        actions.push(button("edit", "编辑", i));
        if (spec.review) {
          if (row.state === "草稿") actions.push(button("change", "删除草稿", i));
          actions.push(button("change", "提交", i, "primary"));
        }
      }
      if (
        row.edit &&
        ((row.state === "在用" && (spec.static || ["visit", "plan"].includes(k))) ||
          (k === "binding" && row.state === "已审核"))
      )
        actions.push(button("change", "停用", i));
      if (row.state === "待审核" && spec.approve && !row.self_review)
        actions.push(button("change", "退回", i), button("change", "审核通过", i, "primary"));
      if (row.image) actions.push(button("photo", "查看图片", i), button("proof", "带图打印", i));
      if (k === "contacts") actions.push(`<a href="sms:${esc(row.values["联系手机"])}">打开短信应用</a>`);
      if (spec.stock && row.state === "已审核") {
        if (row.candidate) {
          actions.push(button("inspect-issue", "查看补录单", i), button("match-issue", "核对并关联", i, "primary"));
        } else if (row.stock_status !== "待核对补录") {
          actions.push(button("stock", row.stock ? "查看出库单" : "生成出库草稿", i, "primary"));
        }
      }
      if (k === "review") actions.push(button("order", "查看订单", i));
      if (k === "binding" && row.state === "已审核") actions.push(native(["本校供货价"]));
      modal(
        k === "issue" ? spec.label + " · " + row.key : spec.label,
        (row.stock_status === "待核对补录"
          ? "<p>发现匹配的历史补录" + esc(row.candidate || "") + "，已暂停再次出库。请由库管核对原单、数量和用途。</p>" : "") +
        `<div class="sc-fields">${details}</div><div data-photo></div><h3>操作记录</h3>${row.history
          .map((h) => `<p>${esc([h.at, h.actor, h.action, h.note].join(" · "))}</p>`)
          .join("")}`,
        actions.join("")
      );
    }
    function plan(i) {
      const p = plans[i];
      const body = `<p>${esc(p.week + " · " + p.stage)}</p><strong>${esc(p.next_step)}</strong>${
        p.quotes.length
          ? `<form><label>已确认的报价<select name="quotation">${options(
              Object.fromEntries(
                p.quotes.map((q) => [q.name, q.supplier + " · " + q.name + " · " + q.rows + " 行"])
              )
            )}</select></label><label>确认的预计到货日<input type="date" min="${
              opt.today
            }" name="arrival"></label><p>仅用于需用日期已过的明细，请先向供应商确认。</p></form>`
          : ""
      }`;
      modal(
        "食谱转采购",
        body,
        button("week", "查看食谱", i) +
          (p.request ? button("request", "查看申请", i) : button("procure", "生成采购申请草稿", i, "primary")) +
          (p.order ? button("existing", "查看订单", i) : "") +
          (p.reuse ? button("reuse", "复制历史品种", i) : "") +
          (p.quotes.length ? button("procure", "生成订单草稿", i, "primary") : "")
      );
    }

    async function reuse(i, preview = false) {
      const p = plans[i],
        args = {
          ...scope(),
          week: p.week,
          request: p.request,
          ...Object.fromEntries(new FormData(dialog.querySelector("form"))),
        };
      const active = dialog;
      const result = await call("api.history", args);
      if (dialog !== active) return;
      if (!preview) {
        if (!Object.keys(result.orders).length) return frappe.show_alert("本食堂暂无该供应商的历史采购订单");
        modal(
          "复制历史订单品种",
          `<form><input type="hidden" name="quotation" value="${esc(
            args.quotation
          )}"><label>同一供应商的历史订单<select name="source">${options(
            result.orders
          )}</select></label></form><p>仅复制与本次申请和已确认报价匹配的品种。数量、日期和单价按本周最新数据计算。</p>`,
          button("plan", "返回", i) + button("preview", "预览明细", i, "primary")
        );
        return;
      }
      modal(
        "核对本次采购明细",
        `<form><input type="hidden" name="quotation" value="${esc(
          args.quotation
        )}"><input type="hidden" name="source" value="${esc(
          args.source
        )}"><input type="hidden" name="selected" value="${esc(
          JSON.stringify(result.rows)
        )}"><label>确认的预计到货日<input type="date" min="${
          opt.today
        }" name="arrival"></label></form><p>仅复制匹配品种，共 ${
          result.rows.length
        } 行。原需用日期已过时须确认到货日期。</p>${table(
          ["品种", "需求量", "单位", "需用日期"],
          result.rows.map((r) => [r.item_name || r.item_code, r.qty, r.uom, r.schedule_date])
        )}`,
        button("plan", "返回", i) + button("procure", "生成订单草稿", i, "primary")
      );
    }
    async function output(mode) {
      const id = serial,
        spec = data.registers[ui.panel],
        kind = ui.panel;
      const result = spec
        ? asGrid(await call("registers.read", { ...range(), kind, action: mode }, true), spec)
        : await call("reports.output", { ...range(), view: kind, action: mode }, true);
      if (id !== serial) return;
      result.rows = result.rows.filter((r) => r.join(" ").toLowerCase().includes(ui.find.trim().toLowerCase()));
      if (!result.rows.length) return frappe.show_alert("暂无可输出的记录");
      printGrid(
        spec?.label || getReport(kind),
        result,
        [ui.company, site().label, spec?.static ? "" : ui.start + " 至 " + ui.end, ui.find]
          .filter(Boolean)
          .join(" · "),
        mode
      );
    }
    async function save(index) {
      const f = dialog.querySelector("form");
      if (!f.reportValidity()) return;
      const { day, image, ...fields } = Object.fromEntries(new FormData(f)),
        row = entries.rows[index];
      const args = {
          ...scope(),
          kind: ui.panel,
          day,
          fields: JSON.stringify(fields),
          key: row?.key || "",
          version: row?.version || "",
        },
        id = serial;
      if (image?.size) {
        if (image.size > 4 * 1024 * 1024) return frappe.msgprint("图片上限 4 MB");
        args.image = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(reader.result.split(",")[1]);
          reader.onerror = reject;
          reader.readAsDataURL(image);
        });
      }
      if (id !== serial) return;
      await call("registers.save", args, true);
      if (id !== serial) return;
      close();
      if (day < ui.start || day > ui.end) ui.start = ui.end = day;
      frappe.show_alert("记录已保存");
      await panel();
    }
    async function change(i, action) {
      const row = entries.rows[i];
      const note = action === "退回" ? window.prompt("填写退回原因") : "";
      if (note === null || (!note && action === "退回")) return;
      if (!window.confirm("确认" + action + "这条记录？")) return;
      const id = serial;
      await call(
        "registers.change",
        { ...scope(), kind: ui.panel, key: row.key, version: row.version, action, note },
        true
      );
      if (id !== serial) return;
      close();
      await panel();
    }
    async function procure(i) {
      const p = plans[i],
        f = dialog.querySelector("form"),
        params = f ? Object.fromEntries(new FormData(f)) : {};
      if (f && !f.reportValidity()) return;
      if (!params.source && p.quotes.find((q) => q.name === params.quotation)?.past_due && !params.arrival) {
        f.elements.arrival.required = true;
        f.reportValidity();
        return;
      }
      const id = serial;
      const result = await call("api.procure", { ...scope(), week: p.week, request: p.request, ...params }, true);
      if (id !== serial) return;
      close();
      frappe.show_alert(result.created ? "草稿已生成" : "已找到关联单据");
      frappe.set_route("Form", result.doctype, result.name);
    }
    const resetDates = () => {
      ui.start = ui.day.slice(0, 8) + "01";
      ui.end = ui.day;
      ui.find = "";
    };
    let organization;
    async function refresh(reset = false, target) {
      organization?.dispose();
      organization = null;
      const id = ++serial;
      close();
      root.innerHTML = empty("正在读取学校数据…");
      try {
        if (!opt || reset) {
          const response = await call("api.options");
          if (id !== serial) return;
          opt = response;
        }
        if (target) {
          const { company, canteen, issue, day } = target;
          const siteAllowed = opt.schools.find((r) => r.name === company)?.sites.some((s) => s.name === canteen);
          if (!siteAllowed || !canteen || !issue || typeof issue !== "string" ||
              typeof day !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(day) ||
              day > opt.today || !Number.isFinite(Date.parse(day)) || new Date(day).toISOString().slice(0, 10) !== day) {
            root.innerHTML = empty("出库申请链接无效或已无该食堂权限。请返回移动工作台刷新待办。");
            return;
          }
          Object.assign(ui, { company, canteen, day, start: day, end: day, panel: "issue", find: "" });
        }
        if (!school()) ui.company = opt.schools.find((r) => r.name === opt.default)?.name || opt.schools[0].name;
        if (!site()) ui.canteen = school().sites[0]?.name || "";
        if (!ui.day) {
          ui.day = opt.today;
          resetDates();
        }
        const model = await call("api.dashboard", { ...scope(), day: ui.day });
        if (id !== serial) return;
        data = model;
        if (target && (!data.areas.some((v) => v.key === "stock") ||
                       data.registers.issue?.area !== "stock" || !data.registers.issue.stock)) {
          root.innerHTML = empty("当前岗位不能核对该食堂的出库申请，请联系库管。");
          return;
        }
        frappe.tjyKitchenWatch?.(root, frappe.tjyKitchenWaitingDay(data.waiting), () => {
          if (ui.key !== "home" || id !== serial || root.querySelector(".sc-drawer:not([hidden])")) return false;
          return refresh();
        });
        if (ui.tab === "blocked" && !data.waiting.some(t => t.blocked)) ui.tab = "todos";
        links = new Map(
          (frappe.tjySuite?.schoolLinks() || [])
            .filter((l) => l.href.startsWith("/desk/"))
            .map((l) => [l.label, l.href])
        );
        area = data.areas.find((r) => r.key === ui.key) || data.areas[0];
        ui.key = area.key;
        if (
          !ui.panel ||
          !(
            (ui.panel === "procure" && data.procure) ||
            data.registers[ui.panel]?.area === ui.key ||
            getReport(ui.panel)
          )
        )
          ui.panel =
            ui.key === "reports"
              ? Object.keys(Object.values(data.reports)[0] || {})[0] || ""
              : Object.keys(data.registers).find((k) => data.registers[k].area === ui.key) ||
                (getReport(shortcuts[ui.key]) ? shortcuts[ui.key] : "");
        draw();
        if (ui.key === "people" && data.organization?.view) {
          await frappe.require("/assets/tongjianyun/js/school_organization.js?v=20261225.open.js");
          if (id !== serial) return;
          organization = frappe.tjyOrganization({
            host: root.querySelector("[data-content]"), company: ui.company, day: ui.day,
            start: frappe.get_route()[2] || "tree", call, esc, printGrid, empty,
          });
          await organization.load();
          return;
        }
      } catch (e) {
        if (id === serial)
          root.innerHTML = empty("学校数据未加载，请核对当前权限或重试。") + button("reload", "重试");
        throw e;
      }
      if (ui.panel) await panel(target);
    }
    async function click(el) {
      const { do: action, key: k } = el.dataset;
      switch (action) {
        case "reload":
          return refresh(true);
        case "org-tools": {
          const panel = root.querySelector(".so-more");
          panel.hidden = !panel.hidden;
          el.setAttribute("aria-expanded", String(!panel.hidden));
          el.textContent = panel.hidden ? "更多设置 ▾" : "收起设置 ▴";
          return;
        }
        case "org":
          return frappe.set_route(PAGE, "people", k);
        case "go":
          return frappe.set_route(PAGE, ...(k === "home" ? [] : [k]));
        case "day":
          ui.day = k;
          resetDates();
          return refresh();
        case "panel":
          ui.panel = k;
          ui.find = "";
          draw();
          return panel();
        case "queue":
          ui.tab = k;
          root.querySelector("[data-queue]").innerHTML = tasks();
          return;
        case "task": {
          const a = taskList(ui.tab)[k].action;
          if (a.doctype === "Payment Entry" && a.view === "payment-review") {
            await frappe.require("/assets/tongjianyun/js/payment_review.js");
            return frappe.tjyPaymentReview(a.name);
          }
          if (a.doctype === "Meal Kitchen Day" && a.view) frappe.tjyKitchenOpen = {...a};
          return frappe.set_route("Form", a.doctype, a.name);
        }
        case "accounts":
          await frappe.require("/assets/tongjianyun/js/regional_accounts.js?v=20261226.teachers.js");
          return frappe.tjySchoolAccounts(ui.company, k, () => refresh(true));
        case "list":
          frappe.route_options = { company: ui.company };
          return frappe.set_route("List", k);
        case "inspect-issue":
          return frappe.set_route("Form", "Stock Entry", entries.rows[k].candidate);
        case "match-issue": {
          const current = entries.rows[k], id = serial;
          if (!window.confirm("已核对补录单 " + current.candidate + " 与原申请 " + current.key +
              " 的食材、数量及用途一致？关联后不会再次扣减库存。")) return;
          await call("registers.reconcile_issue", { ...scope(), key: current.key,
            version: current.version, entry: current.candidate }, true);
          if (id !== serial) return;
          close();
          frappe.show_alert("已关联原出库单，库存未变动");
          return panel();
        }
        case "stock": {
          const current = entries.rows[k],
            id = serial;
          if (!current.stock && !window.confirm("按已审核数量生成出库草稿？提交出库单后才会扣减库存。")) return;
          const name = await call(
            "registers.stock_draft",
            { ...scope(), kind: ui.panel, key: current.key, version: current.version },
            true
          );
          if (id === serial) {
            close();
            return frappe.set_route("Form", "Stock Entry", name);
          }
          return;
        }
        case "vendor":
          frappe.route_options = scope();
          return frappe.set_route("supplier-desk");
        case "mobile":
          frappe.route_options = scope();
          return frappe.set_route("mobile-work");
        case "publish":
          frappe.route_options = scope();
          return frappe.set_route("family-publishing");
        case "menus":
          return frappe.set_route("school-role-menus");
        case "record":
          return detail(k);
        case "edit":
          return form(k);
        case "save":
          return save(k);
        case "change":
          return change(k, el.textContent);
        case "close":
          return close();
        case "order":
          return frappe.set_route("Form", "Purchase Order", entries.rows[k].values["订单"]);
        case "proof": {
          const active = dialog;
          const photo = await call(
            "registers.photo",
            { ...scope(), kind: ui.panel, key: entries.rows[k].key },
            true
          );
          if (active === dialog && /^[a-zA-Z0-9+/=]+$/.test(photo))
            printGrid(
              data.registers[ui.panel].label,
              { headers: ["项目", "内容"], rows: grid.headers.map((label, j) => [label, grid.rows[k][j]]), photo },
              [ui.company, site().label].join(" · "),
              "打印"
            );
          return;
        }
        case "photo": {
          const dest = dialog.querySelector("[data-photo]");
          const photo = await call(
            "registers.photo",
            { ...scope(), kind: ui.panel, key: entries.rows[k].key },
            true
          );
          const img = new Image();
          img.alt = "校内图片凭证";
          img.src = "data:image/jpeg;base64," + photo;
          dest.replaceChildren(img);
          return;
        }
        case "plan":
          return plan(k);
        case "week":
          return frappe.set_route("Form", "Meal Planning Week", plans[k].week);
        case "request":
          return frappe.set_route("Form", "Material Request", plans[k].request);
        case "existing":
          return frappe.set_route("Form", "Purchase Order", plans[k].order);
        case "reuse":
          return reuse(k);
        case "preview":
          return reuse(k, true);
        case "procure":
          return procure(k);
        case "print":
          return output("打印");
        case "export":
          return output("导出");
      }
    }
    function isOverdue(t) {
      const today = data.now?.slice(0, 10) || opt.today;
      return Boolean(!t.waiting && t.deadline && t.date && t.date < today);
    }
    function late() {
      return data.todos.filter(isOverdue);
    }
    root.addEventListener("submit", (e) => e.preventDefault());
    root.addEventListener("click", async (e) => {
      const el = e.target.closest("button[data-do]");
      if (!el || busy) return;
      busy = true;
      el.disabled = true;
      try {
        await click(el);
      } finally {
        busy = false;
        el.disabled = false;
      }
    });
    root.addEventListener("input", (e) => {
      if (e.target.matches("[data-search]")) {
        ui.find = e.target.value;
        showGrid();
      }
    });
    root.addEventListener("change", (e) => {
      if (e.target.name === "食材" || e.target.name === "供应品种") {
        const food = e.target.name === "食材",
          description = entries?.options[food ? "food" : "product"]?.[e.target.value],
          unit = e.target.form?.elements[food ? "单位" : "计价单位"];
        if (unit && description) unit.value = description.split(" · ").at(-2) || "";
        return;
      }
      const name = e.target.dataset.filter;
      if (!name || busy) return;
      if (!e.target.value) {
        e.target.value = ui[name];
        return;
      }
      ui[name] = e.target.value;
      if (name === "day") resetDates();
      if (name === "company" || name === "canteen") {
        ui.panel = "";
        ui.tab = "todos";
        ui.find = "";
      }
      if (["start", "end", "panel"].includes(name)) {
        if (ui.end < ui.start) ui[name === "start" ? "end" : "start"] = ui[name];
        return panel();
      }
      refresh();
    });
    wrapper.scShow = () => {
      const route = frappe.get_route()[1] || "home";
      if (route !== ui.key) {
        ui.key = route;
        ui.panel = "";
        ui.find = "";
      }
      return refresh(true, route === "stock" ? takeIssueTarget() : undefined);
    };
    const hide = () => {
      organization?.dispose();
      organization = null;
      close();
      serial++;
      root.replaceChildren();
      grid = entries = plans = data = null;
      opt = null;
    };
    if (window.jQuery) window.jQuery(wrapper).on("hide", hide);
    frappe.router.on("change", () => {
      if (frappe.get_route()[0] !== PAGE) hide();
    });
  }
  frappe.pages[PAGE].on_page_load = setup;
  frappe.pages[PAGE].on_page_show = (wrapper) => wrapper.scShow();
})();
