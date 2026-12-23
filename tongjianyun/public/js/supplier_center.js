(() => {
  "use strict";
  const menus = [
    ["home", "我的工作台", "home"],
    ["orders", "采购订单", "cart"],
    ["work", "待我报价", "quote", "quote"],
    ["sent", "报价记录", "list", "quote"],
    ["supply", "我的供货价", "wallet", "quote"],
    ["delivery", "备货与配送", "truck"],
    ["pack", "拆包分装", "list", "pack"],
    ["service", "验收与售后", "alert"],
    ["finance", "对账与发票", "wallet", "money"],
    ["stats", "供货统计", "school"],
    ["product", "我的商品", "list", "quote"],
    ["company", "企业档案", "school", "profile"],
    ["admission", "我的准入", "quote", "profile"],
    ["team", "人员岗位", "user", "team"],
  ];
  const available = (m) =>
    menus.filter(
      ([k, , , r]) => (!r || m.rights.includes(r)) && (!["supply", "admission"].includes(k) || m.urls[k])
    );
  function nav({ model, nav, portalUrl }) {
    const active =
      model.hub || (model.admission ? "admission" : model.supply ? "supply" : model.dashboard?.tab || "work");
    return available(model)
      .map(([k, title, i]) => nav(i, title, model.urls[k] || portalUrl({ tab: k }), active === k))
      .join("");
  }
  function mount({ root, model, safe: e, icon, portalUrl }) {
    const { supplier } = model,
      menu = available(model).find((x) => x[0] === model.hub) || menus[0],
      page = menu[0];
    const can = (k) => model.rights.includes(k),
      price = can("quote") || can("money"),
      url = (tab, extra = {}) => e(portalUrl({ tab, ...extra }));
    const sections = {
      home: { orders: "最新订单", deliveries: "配送进度" },
      orders: { orders: "全部订单", change: "调价申请" },
      delivery: { deliveries: "配送批次" },
      pack: { pack: "分装记录" },
      service: { inspected: "验收记录", ledger: "收货与退货", support: "售后申请" },
      finance: { statements: "在线对账", bill: "发票申请", invoices: "财务发票", payments: "付款明细" },
      stats: { summary: "按餐厅", school: "按学校", item: "按食材", ledger: "逐笔供货" },
      product: { product: "商品资料" },
      company: { company: "基本信息", cert: "资质证照", vehicle: "配送车辆", driver: "配送人员" },
      team: { team: "成员管理" },
    };
    const tabs = sections[page];
    if (!can("quote")) delete tabs.change;
    const params = new URLSearchParams(location.search);
    let tab = Object.hasOwn(tabs, params.get("view")) ? params.get("view") : Object.keys(tabs)[0],
      data,
      results = [],
      idx = 0,
      n = 15,
      busy = false,
      task;
    const selected = new Set(),
      filters = {
        q: params.get("q") || "",
        co: "",
        site: "",
        start: "",
        end: "",
        stage: params.get("stage") || "",
      };
    const $ = (s) => root.querySelector(s),
      site = (k) => data.sites[k]?.title || k || "—";
    const num = (v) => Number(v || 0).toLocaleString("zh-CN", { maximumFractionDigits: 6 });
    const cash = (v, c) =>
      v == null
        ? "—"
        : e(c || "CNY") +
          " " +
          Number(v).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 6 });
    const tag = (s) =>
      `<span class="vc-badge ${
        /待|差异|退回|拒收/.test(s) ? "warn" : /停用|作废|已关闭|撤回/.test(s) ? "off" : ""
      }">${e(s)}</span>`;
    const button = (id, t, i = "", hot = false) =>
      `<button type="button" class="vc-btn ${hot ? "hot" : ""}" data-vc="${id}" data-row="${i}">${t}</button>`;
    const link = (k, title, extra = {}) => `<a class="vc-btn" href="${url(k, extra)}">${title}</a>`;
    const select = (list, v, empty) =>
      `${empty ? `<option value="">${empty}</option>` : ""}${Object.entries(list)
        .map(([k, t]) => `<option value="${e(k)}" ${k === v ? "selected" : ""}>${e(t)}</option>`)
        .join("")}`;
    const pairs = (list) => Object.fromEntries([...new Set(list)].map((v) => [v, v]));
    const grid = (cols, rows) =>
      `<div class="vc-grid"><table><thead><tr>${cols.map((k) => `<th>${k}</th>`).join("")}</tr></thead><tbody>${
        rows
          .map(
            (r) =>
              `<tr>${r
                .map((x, j) => `<td${cols[j].startsWith("<") ? "" : ` data-label="${e(cols[j])}"`}>${x}</td>`)
                .join("")}</tr>`
          )
          .join("") || `<tr><td colspan="${cols.length}" class="vc-empty">${icon("inbox")} 暂无匹配记录</td></tr>`
      }</tbody></table></div>`;
    const table = (cols, rows) =>
      grid(
        cols,
        rows.map((r) => r.map((v) => e(v ?? "—")))
      );
    root.innerHTML =
      '<div class="vc-head"></div><div class="vc-notice" role="status"></div><div class="vc-over"></div><section class="vc-body"><div class="vc-controls"></div><div class="vc-rows"></div></section><dialog class="vc-dialog"></dialog>';
    const dialog = $("dialog");
    function notify(msg = "", bad = false) {
      let el = dialog.open ? $(".vc-error") : $(".vc-notice");
      el.textContent = msg;
      el.classList.toggle("bad", bad);
    }
    async function run(fn) {
      if (busy) return;
      busy = true;
      root.setAttribute("aria-busy", "true");
      notify();
      try {
        await fn();
      } catch (err) {
        notify(err.message || "操作失败，请刷新核对。", true);
      } finally {
        busy = false;
        root.removeAttribute("aria-busy");
      }
    }
    async function api(method, args = {}, write = false) {
      const params = { supplier, ...args };
      const res = await fetch(
        "/api/method/tongjianyun.tongjianyun_supplier.api." +
          method +
          (write ? "" : "?" + new URLSearchParams(params)),
        write
          ? {
              method: "POST",
              headers: { "Content-Type": "application/json", "X-Frappe-CSRF-Token": frappe.csrf_token },
              body: JSON.stringify(params),
            }
          : { cache: "no-store" }
      );
      const x = await res.json().catch(() => ({}));
      if (!res.ok || x.message == null) {
        let message = "暂时无法加载，请重新登录或刷新重试";
        try {
          message = JSON.parse(JSON.parse(x._server_messages)[0]).message.replace(/<[^>]*>/g, "");
        } catch {}
        throw Error(message);
      }
      return x.message;
    }
    const act = (d) => api("act", { data: JSON.stringify(d) }, true);
    async function commit(d) {
      const ans = await act(d);
      dialog.close();
      selected.clear();
      await refresh();
      notify(ans.message || "已保存");
    }
    const formField = (key, title, type = "text", v = "", optional = false) =>
      `<label>${e(title)}${
        type === "area"
          ? `<textarea rows="3" name="${e(key)}" required maxlength="300"></textarea>`
          : `<input name="${e(key)}" type="${type}" ${
              type === "file" ? 'accept=".png,.jpg,.jpeg,.pdf"' : `value="${e(v)}"`
            } ${type === "number" ? 'min="0.000001" step="0.000001"' : ""} ${optional ? "" : "required"}>`
      }</label>`;
    const dropdown = (key, title, list, value = "") =>
      `<label>${title}<select name="${key}" required>${select(list, value, "请选择")}</select></label>`;
    const attach = (required) => formField("file", "上传原件 · PDF、JPG 或 PNG，最大 3 MB", "file", "", !required);
    function show(title, body, submit = "", cb, tools = "") {
      task = cb;
      dialog.innerHTML = `<form><div class="vc-line"><h2>${e(title)}</h2>${button(
        "close",
        "关闭"
      )}</div><div class="vc-scroll">${body}</div><div class="vc-error" role="alert"></div><div class="vc-bar">${tools}${
        submit ? `<button class="vc-btn hot" type="submit">${submit}</button>` : ""
      }</div></form>`;
      if (!dialog.open) dialog.showModal();
    }
    dialog.oncancel = (ev) => {
      if (busy) ev.preventDefault();
    };
    dialog.onsubmit = (ev) => {
      ev.preventDefault();
      const form = ev.target;
      if (!task) return;
      run(async () => {
        const d = Object.fromEntries(new FormData(form)),
          file = d.file;
        delete d.file;
        if (file?.size) {
          if (file.size > 3 * 1024 * 1024) throw Error("文件不能超过 3 MB");
          d.ext = file.name.split(".").pop().toLowerCase().replace("jpeg", "jpg");
          d.file = await new Promise((ok, no) => {
            const f = new FileReader();
            f.onerror = () => no(Error("读取失败"));
            f.onload = () => ok(f.result.split(",")[1]);
            f.readAsDataURL(file);
          });
        }
        await task(d);
      });
    };
    const aggregated = () => ["summary", "school", "item"].includes(tab);
    function records() {
      if (aggregated()) return data.ledger;
      return data[tab] || data.records.filter((r) => r.kind === tab);
    }
    const needsPrep = (r) => ["已接单", "备货", "分拣"].includes(r.stage);
    function matches(r) {
      return (
        (!filters.co || filters.co === r.co) &&
        (!filters.site || filters.site === r.site) &&
        (!filters.stage || (tab === "deliveries" && filters.stage === "待备货" ? needsPrep(r) : filters.stage === r.stage)) &&
        (!filters.start || r.day >= filters.start) &&
        (!filters.end || r.day <= filters.end) &&
        (!filters.q ||
          [
            r.id,
            r.co,
            site(r.site),
            r.order,
            r.title,
            r.job,
            r.stage,
            r.code,
            r.number,
            r.batch,
            r.receipt,
            r.ref,
            ...Object.values(r.fields || {}),
          ]
            .join(" ")
            .toLowerCase()
            .includes(filters.q.trim().toLowerCase()))
      );
    }
    function aggregate(rows) {
      const groups = new Map();
      for (const r of rows) {
        const name = tab === "school" ? r.co : tab === "item" ? r.title : r.co + " · " + site(r.site);
        const key = JSON.stringify([
          name,
          tab === "summary" ? r.site : tab === "item" ? r.code : "",
          r.unit,
          r.currency,
        ]);
        if (!groups.has(key))
          groups.set(key, {
            name,
            code: tab === "item" ? r.code : "",
            unit: r.unit,
            currency: r.currency,
            bills: new Set(),
            qty: 0,
            back: 0,
            total: 0,
          });
        const g = groups.get(key);
        g.bills.add(r.id);
        if (r.stage === "退货") g.back -= Number(r.qty);
        else g.qty += Number(r.qty);
        g.total += Number(r.amount || 0);
      }
      return [...groups.values()].map((g) => ({ ...g, bills: g.bills.size }));
    }
    function sum(rows, field = "total") {
      const amounts = new Map();
      for (const r of rows)
        if (r[field] != null) amounts.set(r.currency, (amounts.get(r.currency) || 0) + Number(r[field]));
      return [...amounts].map(([c, v]) => cash(v, c)).join(" / ") || "—";
    }
    function metrics() {
      const accepted = data.orders.filter((r) => r.accepted && matches(r)),
        supply = data.ledger.filter(matches);
      const items =
        page === "home"
          ? [
              ["待接订单", data.orders.filter((r) => r.canAccept).length, "orders", "cart"],
              ["待备货", data.deliveries.filter(needsPrep).length, "delivery", "truck", {stage: "待备货"}],
              ["在途配送", data.deliveries.filter((r) => r.stage === "配送").length, "delivery", "truck", {stage: "配送"}],
              ...(can("quote") ? [["待我报价", data.pending, "work", "quote"]] : []),
              ...(can("money")
                ? [["待确认对账", data.statements.filter((r) => r.stage === "待确认").length, "finance", "wallet"]]
                : []),
            ]
          : page === "stats"
          ? [
              ["入库单数", new Set(supply.filter((r) => r.stage === "入库").map((r) => r.id)).size],
              ["退货单数", new Set(supply.filter((r) => r.stage === "退货").map((r) => r.id)).size],
              ["供货品类", new Set(supply.map((r) => r.code)).size],
              ...(price ? [["实际供货净额", sum(supply, "amount")]] : []),
            ]
          : tab === "orders"
          ? [
              ["筛选订单", data.orders.filter(matches).length],
              ["已接合计", accepted.length],
              ...(price ? [["已接订单金额", sum(accepted)]] : []),
              ["可接单", data.orders.filter((r) => r.canAccept && matches(r)).length],
            ]
          : page === "finance"
          ? [
              [
                "待核对",
                data.statements.filter((r) => r.write && !r.stage.includes("已确认") && matches(r)).length,
              ],
              ["已开票", sum(data.invoices.filter(matches))],
              ["待收款", sum(data.invoices.filter(matches), "outstanding")],
            ]
          : [];
      $(".vc-over").innerHTML = items
        .map(
          ([title, count, to, i, extra]) =>
            `<a ${to ? `href="${url(to, extra)}"` : ""}>${icon(i || "list")}<div>${title}<strong>${count}</strong></div>${
              to ? icon("chevron") : ""
            }</a>`
        )
        .join("");
    }
    function draw() {
      const local = !!data.fields[tab] || ["team", "pack"].includes(tab);
      const add = data.fields[tab] && !(tab === "company" && records().length);
      $(".vc-head").innerHTML = `<div><h1>${e(page === "home" ? "供应商协同中心" : menu[1])}</h1><small>${e(
        data.job
      )} · 同步于 ${e(data.now)}</small></div><div class="vc-tools">${button("reload", "刷新")}${
        add
          ? button("new", "+ 新增" + data.labels[tab], "", true)
          : tab === "pack"
          ? button("split", "+ 拆包分装", "", true)
          : tab === "support"
          ? link("orders", "从订单发起售后")
          : page === "home"
          ? link("orders", "查看全部订单")
          : ""
      }</div>`;
      const controls = `<div class="vc-tabs">${Object.entries(tabs)
        .map(([k, t]) => button("tab", t, k, k === tab))
        .join("")}</div>
 <div class="vc-filters">
 <input type="search" data-filter="q" aria-label="关键词" placeholder="${
   tab === "orders" ? "搜索订单号、学校或餐厅" : "搜索名称、单号等"
 }" value="${e(filters.q)}">
 ${
   local
     ? ""
     : `<select aria-label="学校" data-filter="co">${select(
         pairs(data.companies),
         filters.co,
         "全部学校"
       )}</select><select aria-label="餐厅" data-filter="site">${select(
         Object.fromEntries(
           Object.entries(data.sites)
             .filter(([, s]) => !filters.co || s.co === filters.co)
             .map(([k, s]) => [k, s.title])
         ),
         filters.site,
         "全部餐厅"
       )}</select>`
 }
 ${
   tab === "team"
     ? ""
     : `<select aria-label="状态" data-filter="stage">${select(
         pairs([...(tab === "deliveries" ? ["待备货"] : []), ...records().map((r) => r.stage)]),
         filters.stage,
         "全部状态"
       )}</select><span><input type="date" data-filter="start" aria-label="开始日期" value="${e(
         filters.start
       )}"> 至 <input type="date" data-filter="end" aria-label="结束日期" value="${e(filters.end)}"></span>`
 }
 ${button("clear", "重置")}</div>`;
      $(".vc-controls").innerHTML = controls;
      render();
    }
    const loc = (r) => `${e(r.co)}<small>${e(site(r.site))}</small>`;
    const orderCols = [
      "订单编号",
      "学校 / 餐厅",
      "下单日期",
      "需用日期",
      ...(price ? ["订单金额"] : []),
      "收货进度（按量）",
      "状态",
    ];
    const ledgerCols = [
      "日期",
      "学校",
      "餐厅",
      "收货单 / 退货单",
      "配送批次",
      "采购订单",
      "食材编码",
      "食材",
      "数量",
      "单位",
      ...(price ? ["币种", "净单价", "净额"] : []),
      "类型",
    ];
    const ledgerLine = (r) => [
      r.day,
      r.co,
      site(r.site),
      r.id,
      r.batch,
      r.order,
      r.code,
      r.title,
      r.qty,
      r.unit,
      ...(price ? [r.currency, r.rate, r.amount] : []),
      r.stage,
    ];
    const aggCols = [
      tabs[tab],
      "食材编码",
      "单据数",
      "入库量",
      "退货量",
      "净供货量",
      "单位",
      ...(price ? ["币种", "供货净额"] : []),
    ];
    const aggLine = (g) => [
      g.name,
      g.code,
      g.bills,
      num(g.qty),
      num(g.back),
      num(g.qty - g.back),
      g.unit,
      ...(price ? [g.currency, num(g.total)] : []),
    ];
    function layout() {
      if (aggregated()) return [[tabs[tab], ...aggCols.slice(1)], (r) => aggLine(r).map(e)];
      if (tab === "ledger") return [ledgerCols, (r) => ledgerLine(r).map(e)];
      const open = (i) => button("open", "查看", i);
      if (tab === "orders")
        return [
          ['<input type="checkbox" aria-label="选择当前页" data-all-orders>', ...orderCols, "操作"],
          (r, i) => [
            `<input aria-label="选择订单" type="checkbox" data-check="${i}" ${
              selected.has(r.id) ? "checked" : ""
            }>`,
            `<b>${e(r.id)}</b>`,
            loc(r),
            e(r.day),
            e(r.due),
            ...(price ? [cash(r.total, r.currency)] : []),
            `<progress max="100" value="${Number(r.percent)}"></progress> ${Number(r.percent || 0).toLocaleString("zh-CN", { maximumFractionDigits: 1 })}%`,
            tag(r.stage),
            open(i) + (r.canAccept ? button("accept", r.supplement ? "接补送单" : "接单", i, true) : ""),
          ],
        ];
      if (tab === "deliveries")
        return [
          ["配送批次", "学校 / 餐厅", "订单编号", "预计送达", "最后进度", "状态", "操作"],
          (r, i) => [
            e(r.id),
            loc(r),
            e(r.order),
            e(r.day),
            e(r.updated),
            tag(r.stage),
            `<button type="button" class="vc-btn" data-batch="${e(r.id)}">批次详情</button>`,
          ],
        ];
      if (tab === "team")
        return [
          ["姓名", "账号", "当前岗位", "操作"],
          (r, i) => [
            e(r.title),
            e(r.id),
            e(r.job),
            r.job === "供应商管理员" ? "平台管理" : button("open", "调整岗位", i),
          ],
        ];
      if (tab === "inspected")
        return [
          ["验收单", "学校 / 餐厅", "到货日", "配送批次", "入库单", "结果", "操作"],
          (r, i) => [e(r.id), loc(r), e(r.day), e(r.batch), e(r.receipt), tag(r.stage), open(i)],
        ];
      if (["invoices", "payments", "statements"].includes(tab))
        return [
          [
            "单号",
            "学校 / 餐厅",
            "日期",
            tab === "statements" ? "起始日" : "关联单号",
            "金额",
            ...(tab === "invoices" ? ["未付金额"] : []),
            "状态",
            "操作",
          ],
          (r, i) => [
            e(r.id) + (r.number ? `<small>${e(r.number)}</small>` : ""),
            loc(r),
            e(r.day),
            e(r.start || r.ref),
            cash(r.total, r.currency),
            ...(tab === "invoices" ? [cash(r.outstanding, r.currency)] : []),
            tag(tab === "statements" && r.stage === "已确认" ? "已确认，待园方复核" : r.stage),
            tab === "statements" ? open(i) : button("source", "查看来源", i),
          ],
        ];
      return [
        [data.labels[tab], "日期", "关联信息", "摘要", "状态", "操作"],
        (r, i) => [
          e(r.title),
          e(r.day),
          e(r.ref || r.fields.code || "—"),
          e(
            r.fields.reason ||
              r.fields.receipt ||
              r.fields.lot ||
              r.fields["到期日"] ||
              r.fields["规格"] ||
              r.fields["联系电话"] ||
              "—"
          ),
          tag(r.stage),
          open(i),
        ],
      ];
    }
    function render() {
      const all = records().filter(matches);
      if (tab === "deliveries" && filters.stage === "待备货")
        all.sort((a, b) => a.day.localeCompare(b.day) || a.id.localeCompare(b.id));
      results = aggregated() ? aggregate(all) : all;
      const [cols, format] = layout();
      idx = Math.min(idx, Math.max(0, Math.ceil(results.length / n) - 1));
      const first = idx * n,
        last = results.slice(first, first + n);
      const tools =
        tab === "orders"
          ? `已选 ${selected.size} 单 ${can("accept") ? button("many", "批量接单") : ""}${button(
              "print",
              "打印订单"
            )}${button("csv", "下载订单明细")}`
          : page === "stats" || tab === "ledger"
          ? button("csv", "下载报表")
          : "";
      const hint =
        page === "stats"
          ? "按入库过账日统计，退货冲减供货金额。数量按单位分开汇总。"
          : tab === "orders"
          ? "按下单日期筛选。已接按订单去重，未勾选时下载或打印筛选结果。"
          : tab === "pack"
          ? "先在备货与配送中登记批号和日期，再从同批食材分装。"
          : tab === "product"
          ? "维护自有商品及规格，标准食材由学校统一管理。"
          : tab === "team"
          ? "仅适用于已绑定的本企业账号，调整对所有合作学校生效。"
          : "";
      $(
        ".vc-rows"
      ).innerHTML = `<div class="vc-line"><small>${hint}</small><div class="vc-tools">${tools}</div></div>${grid(
        cols,
        last.map((r, i) => format(r, i + first))
      )}<div class="vc-line"><small>共 ${
        results.length
      } 条</small><div class="vc-tools"><select data-count aria-label="每页条数">${select(
        { 15: "每页 15 条", 30: "每页 30 条", 60: "每页 60 条" },
        String(n)
      )}</select>${idx ? button("prev", "上一页") : ""} 第 ${idx + 1} 页 ${
        first + n < results.length ? button("next", "下一页") : ""
      }</div></div>`;
      const check = $("[data-all-orders]");
      if (check) {
        check.checked = !!last.length && last.every((r) => selected.has(r.id));
        check.indeterminate = !check.checked && last.some((r) => selected.has(r.id));
      }
      metrics();
    }
    function reset() {
      idx = 0;
      selected.clear();
      Object.keys(filters).forEach((k) => (filters[k] = ""));
      draw();
    }
    async function refresh() {
      data = await api("overview");
      selected.clear();
      draw();
    }
    root.oninput = (ev) => {
      if (ev.target.dataset.filter === "q") {
        filters.q = ev.target.value;
        selected.clear();
        idx = 0;
        render();
      }
    };
    root.onchange = (ev) => {
      const { dataset: d, value: v, checked } = ev.target;
      if (d.filter && d.filter !== "q") {
        filters[d.filter] = v;
        if (d.filter === "co") filters.site = "";
        selected.clear();
        idx = 0;
        draw();
      }
      if (d.count != null) {
        n = Number(v);
        idx = 0;
        render();
      }
      if (d.check != null || d.allOrders != null) {
        const group = d.check != null ? [results[d.check]] : results.slice(idx * n, (idx + 1) * n);
        group.forEach((r) => (checked ? selected.add(r.id) : selected.delete(r.id)));
        const scroll = $(".vc-grid").scrollLeft;
        render();
        $(".vc-grid").scrollLeft = scroll;
      }
      if (ev.target.name === "receipt" && tab === "statements") {
        const net = ev.target.selectedOptions[0]?.text.split(" · ").pop();
        dialog.querySelector('[name="net"]').value = net || "";
        dialog.querySelector('[name="gross"]').value = net || "";
      }
    };
    const stamp = (r) => ({ id: r.id, version: r.version });
    function accept(rows) {
      if (!rows.length || rows.length > 40 || !rows.every((r) => r.canAccept))
        throw Error("请选择 1 至 40 张可以接单的订单。");
      show(
        "确认接单",
        `<p>已选 ${rows.length} 张。优先接收待接批次。补送只安排最早缺货日的差额，其他已接批次不变。</p>` +
          table(
            ["订单编号", "餐厅", "需用日期"],
            rows.map((r) => [r.id, site(r.site), r.accept_day || r.due])
          ) + rows.map((r, i) => r.overdue
            ? `<label class="vc-line">${e(r.id)} 已逾期，请填写与学校确认的到货日
                <input name="due${i}" type="date" required min="${e(data.today)}"></label>
                <small>仅调整已过期批次，保留原需用日分组。</small>`
            : "").join(""),
        "确认接单",
        async (form) => {
          const selection = rows.map((r, i) => ({ ...stamp(r), agreed_day: form["due" + i] }));
          await commit({ op: "accept", selection });
          notify("接单成功，请在「备货与配送」中办理后续配送。");
        }
      );
    }
    function save(href, name) {
      const a = document.createElement("a");
      a.href = href;
      a.download = name;
      a.click();
    }
    function csv(rows) {
      const field = (v) => {
        let s = String(v ?? "");
        if (typeof v === "string" && /^\s*[=+\-@]/.test(s)) s = "'" + s;
        return '"' + s.replace(/"/g, '""') + '"';
      };
      const blob = new Blob(["\ufeff" + rows.map((r) => r.map(field).join(",")).join("\r\n")], {
          type: "text/csv;charset=utf-8",
        }),
        u = URL.createObjectURL(blob);
      save(u, menu[1] + "-" + data.today + ".csv");
      setTimeout(() => URL.revokeObjectURL(u), 30000);
    }
    const lineHeaders = [
      "食材编码",
      "名称",
      "需用日期",
      "数量",
      "单位",
      "已收",
      ...(price ? ["单价", "金额"] : []),
    ];
    const line = (l) => [l.code, l.title, l.due, l.qty, l.unit, l.received, ...(price ? [l.rate, l.amount] : [])];
    async function orders(rows) {
      if (!rows.length) throw Error("暂无可用订单");
      const docs = [];
      for (let i = 0; i < rows.length; i += 50)
        docs.push(
          ...(await api("details", { selection: JSON.stringify(rows.slice(i, i + 50).map((r) => r.id)) }))
        );
      return docs.map((doc, i) => {
        const r = rows[i];
        if (r.version !== doc.version || r.id !== doc.id) throw Error("订单已更新，请刷新后查看");
        return { ...r, lines: doc.lines };
      });
    }
    function orderBody(r) {
      return `<article><h3>${e(r.id)} · ${e(r.stage)}</h3><p>${e(supplier)}　${e(r.co)} · ${e(
        site(r.site)
      )}　下单 ${e(r.day)}　${price ? cash(r.total, r.currency) : ""}</p>${table(
        lineHeaders,
        r.lines.map(line)
      )}</article>`;
    }
    function output(html) {
      const box = document.createElement("div");
      box.className = "vc-print";
      box.innerHTML = html;
      document.body.append(box);
      try {
        window.print();
      } finally {
        box.remove();
      }
    }
    async function download(rows, print) {
      const docs = await orders(rows);
      if (print) return output(docs.map(orderBody).join(""));
      csv([
        [
          "订单编号",
          "学校",
          "餐厅",
          "下单日期",
          "订单状态",
          ...(price ? ["币种", "订单总额"] : []),
          ...lineHeaders,
        ],
        ...docs.flatMap((r) =>
          r.lines.map((l) => [
            r.id,
            r.co,
            site(r.site),
            r.day,
            r.stage,
            ...(price ? [r.currency, r.total] : []),
            ...line(l),
          ])
        ),
      ]);
    }
    async function orderDetail(r, i) {
      const [doc] = await orders([r]);
      const batches = data.deliveries.filter((x) => x.order === r.id);
      show(
        "采购订单",
        orderBody(doc) +
          (batches.length
            ? table(
                ["配送批次", "预计送达", "状态"],
                batches.map((x) => [x.id, x.day, x.stage])
              )
            : ""),
        "",
        null,
        link("delivery", "配送进度", { q: r.id }) +
          (r.stage === "已取消" ? "" : button("support", "售后申请", i)) +
          (r.canChange ? button("change", "申请改价", i) : "") +
          button("single", "打印", i) +
          (r.canAccept ? button("accept", r.supplement ? "接补送单" : "接单", i, true) : "")
      );
    }
    async function request(r, kind) {
      const change = kind === "change";
      const fields = change
        ? dropdown(
            "line",
            "选择订单行",
            Object.fromEntries(
              (await orders([r]))[0].lines.map((l) => [
                l.id,
                l.title + " · " + l.due + " · " + l.rate + "/" + l.unit,
              ])
            )
          ) +
          formField("rate", "建议新单价", "number") +
          "<p>审核期间暂停配送。学校同意后按换单流程执行，原单价格保留。</p>"
        : "";
      show(
        (change ? "调价" : "售后") + " · " + r.id,
        fields + formField("reason", change ? "调价原因" : "问题与处理诉求", "area"),
        "提交学校",
        (d) => commit({ ...d, op: "case", order: r.id, version: r.version, kind })
      );
    }
    function ingredient(code) {
      const title = data.ledger.find(row => row.code === code && row.title)?.title;
      return title && title !== code ? title + " · " + code : code;
    }
    function statement(r, i) {
      const tools = r.write && r.stage === "待确认" ? button("confirm", "确认对账", i, true) : "";
      const rows = r.lines.map((l, j) => [
        e(l.receipt),
        e(ingredient(l.code)),
        num(l.qty),
        num(l.rate),
        num(l.amount),
        e(l.reason || l.invoice || "—"),
        r.write && r.stage !== "已确认" && !l.disputed ? button("dispute", "提出差异", i + "-" + j) : "",
      ]);
      const upload = Object.keys(r.receipts).length;
      show(
        "对账单 · " + r.id,
        `<p>${e(r.start)} 至 ${e(r.day)} · ${e(site(r.site))} · ${cash(r.total, r.currency)} ${tag(r.stage === "已确认" ? "已确认，待园方复核" : r.stage)}</p>` +
          grid(["入库单", "食材", "数量", "单价", "净额", "备注 / 发票", "操作"], rows) +
          (upload
            ? "<h3>上传发票</h3>" +
              dropdown(
                "receipt",
                "入库单 · 应开净额",
                Object.fromEntries(Object.entries(r.receipts).map(([k, v]) => [k, k + " · " + v]))
              ) +
              formField("number", "发票号码") +
              formField("issued", "开票日期", "date", data.today) +
              formField("net", "不含税金额", "number") +
              formField("gross", "价税合计", "number") +
              attach(true)
            : ""),
        upload ? "提交发票" : "",
        (d) => commit({ ...stamp(r), ...d, op: "upload" }),
        tools
      );
    }
    function profile(r, catalog) {
      const mapping =
        tab === "product" ? (r ? `<p>标准食材 · ${e(r.ref)}</p>` : dropdown("code", "标准食材", catalog)) : "";
      show(
        data.labels[tab],
        mapping +
          data.fields[tab]
            .map((k) => formField(k, k, k.endsWith("到期日") ? "date" : "text", r?.fields[k]))
            .join("") +
          attach(tab === "cert" && !r?.proof),
        "保存资料",
        (d) =>
          commit({
            op: "profile",
            kind: tab,
            ...(r ? stamp(r) : {}),
            code: r?.ref || d.code,
            fields: Object.fromEntries(data.fields[tab].map((k) => [k, d[k]])),
            file: d.file,
            ext: d.ext,
          })
      );
    }
    const fieldNames = {
      reason: "原因",
      item: "食材",
      title: "名称",
      old: "原价",
      rate: "新单价",
      unit: "单位",
      currency: "币种",
      replacement: "新订单",
      reviewer: "审核人",
      receipt: "入库单",
      number: "发票号",
      issued: "开票日",
      net: "未税金额",
      gross: "价税合计",
      invoice: "财务发票",
      statement: "对账单",
      lot: "批号",
      code: "食材",
      made: "生产日期",
      expires: "有效期",
      qty: "分装总量",
      fileNote: "检验报告编号",
    };
    function detail(r, i) {
      const fields = Object.entries(r.fields).filter(([k, v]) => v && !["parts", "version", "line"].includes(k));
      const label = r.kind === "pack",
        active = r.stage === "有效";
      show(
        data.labels[tab] + " · " + r.title,
        tag(r.stage) +
          `<dl>${fields.map(([k, v]) => `<dt>${e(fieldNames[k] || k)}</dt><dd>${e(v)}</dd>`).join("")}</dl>` +
          (label
            ? table(
                ["标签", "配送批次", "学校", "餐厅", "数量"],
                r.fields.parts.map((x) => [x.label, x.batch, x.co, site(x.site), x.qty])
              )
            : "") +
          table(
            ["时间", "办理人", "进度", "意见"],
            r.events.map((x) => [x.at, x.by, x.stage, x.note])
          ),
        "",
        null,
        (r.proof ? button("file", "下载原件", i) : "") +
          (data.fields[tab]
            ? button("edit", "编辑", i, true) +
              (tab !== "company" ? button("disable", active ? "停用" : "启用", i) : "")
            : "") +
          (label && active ? button("labels", "打印标签", i, true) + button("void", "作废", i) : "") +
          (["change", "support"].includes(tab) && r.stage === "待审核" ? button("withdraw", "撤回申请", i) : "")
      );
    }
    async function split() {
      const lots = await api("lots");
      if (!lots.length) throw Error("暂无可分装食材，请在备货与配送中接单并补录批号和日期。");
      const groups = new Map();
      for (const l of lots) {
        const k = [l.code, l.lot, l.unit, l.made, l.expires].join(" · ");
        if (!groups.has(k)) groups.set(k, []);
        groups.get(k).push(l);
      }
      show(
        "选择分装原料",
        dropdown(
          "index",
          "食材 · 批号 · 单位 · 生产日 · 有效期",
          Object.fromEntries([...groups.keys()].map((key, i) => [i, key]))
        ),
        "下一步",
        ({ index }) => {
          const list = [...groups.values()][index],
            l = list[0];
          show(
            "拆包分装 · " + l.code,
            `<p>批号 ${e(l.lot)} · ${e(l.unit)}。每包填一个数，同一餐厅拆成多包可填 2,3,5。空白行不分装。</p>` +
              formField("package", "原包编号") +
              formField("qty", "原包总量", "number") +
              formField("report", "检验报告编号（选填）", "text", "", true) +
              grid(
                ["学校 / 餐厅", "配送批次", "可分装", "各包数量"],
                list.map((x, i) => [loc(x), e(x.batch), num(x.qty), formField("qty" + i, "", "text", "", true)])
              ),
            "生成标签",
            (d) =>
              commit({
                op: "pack",
                lot: l.lot,
                qty: d.qty,
                package: d.package,
                report: d.report,
                parts: list.flatMap((x, i) =>
                  d["qty" + i]
                    .trim()
                    .split(/[,，\s]+/)
                    .filter(Boolean)
                    .map((qty) => ({ batch: x.batch, line: x.line, version: x.version, qty }))
                ),
              })
          );
        }
      );
    }
    function open(r, i) {
      if (tab === "orders") return orderDetail(r, i);
      if (tab === "team")
        return show("调整岗位 · " + r.title, dropdown("job", "岗位", pairs(data.jobs), r.job), "确认调整", (d) =>
          commit({ op: "assign", user: r.id, was: r.job, job: d.job })
        );
      if (tab === "inspected")
        return show(
          "验收明细 · " + r.id,
          table(
            ["食材", "单位", "应收", "实收", "拒收", "原因"],
            r.lines.map((l) => [ingredient(l.code), l.unit, l.expected, l.qty, l.rejected, l.reason])
          ),
          "",
          null,
          link("orders", "从订单发起售后", { q: data.deliveries.find((b) => b.id === r.batch)?.order || "" })
        );
      if (tab === "statements") return statement(r, i);
      return detail(r, i);
    }
    root.onclick = (ev) => {
      const btn = ev.target.closest("button[data-vc]");
      if (!btn) return;
      const { vc: k, row: i } = btn.dataset;
      const [index, j] = i.split("-"),
        r = results[index];
      run(async () => {
        switch (k) {
          case "close":
            return dialog.close();
          case "reload":
            return refresh();
          case "tab":
            tab = i;
            return reset();
          case "prev":
            idx--;
            return render();
          case "next":
            idx++;
            return render();
          case "clear":
            return reset();
          case "open":
            return open(r, i);
          case "accept":
            return accept([r]);
          case "many":
            return accept(results.filter((x) => selected.has(x.id)));
          case "print":
          case "csv":
            if (!results.length) throw Error("暂无记录");
            if (tab === "orders")
              return download(
                results.filter((x) => !selected.size || selected.has(x.id)),
                k === "print"
              );
            return csv([layout()[0], ...results.map(aggregated() ? aggLine : ledgerLine)]);
          case "single":
            return download([r], true);
          case "support":
          case "change":
            return request(r, k);
          case "new":
          case "edit":
            return profile(r, tab === "product" && !r ? await api("catalog") : null);
          case "disable":
            if (confirm("确认调整此记录的启用状态？"))
              return commit({ op: "profile", kind: tab, ...stamp(r), disable: true });
            return;
          case "file": {
            const f = await act({ op: "file", id: r.id });
            return save("data:application/octet-stream;base64," + f.content, r.id + "." + f.ext);
          }
          case "split":
            return split();
          case "labels": {
            const f = r.fields;
            return output(
              f.parts
                .map(
                  (x) =>
                    `<article><h2>${e(f.code)} · ${e(x.qty)} ${e(f.unit)}</h2><h3>${e(x.label)}</h3><p>${e(
                      supplier
                    )} → ${e(x.co)} · ${e(site(x.site))}</p><p>批号 ${e(f.lot)}　生产 ${e(f.made)}　有效至 ${e(
                      f.expires
                    )}</p><p>${e(x.order)} · ${e(x.batch)} · ${e(f.fileNote)}</p></article>`
                )
                .join("")
            );
          }
          case "void":
          case "dispute":
            return show(
              k === "void" ? "作废全部分装标签" : "反馈对账差异",
              formField("reason", "原因", "area"),
              "确认提交",
              (d) => commit({ op: k, ...stamp(r), line: r.lines?.[j]?.id, ...d })
            );
          case "confirm":
          case "withdraw":
            if (confirm(k === "withdraw" ? "确认撤回此申请？" : "已核对收货及退货金额，确认对账？"))
              return commit({ op: k, ...stamp(r) });
            return;
          case "source":
            tab = tab === "payments" ? "invoices" : "statements";
            reset();
            filters.q = r.ref;
            return draw();
        }
      });
    };
    $(".vc-head").innerHTML = "正在同步供应商单据…" + button("reload", "重新加载");
    run(refresh);
    document.querySelector(".mobile-nav .active")?.scrollIntoView({ block: "nearest", inline: "center" });
    setInterval(() => {
      if (
        !document.hidden &&
        !busy &&
        !dialog.open &&
        !root.ownerDocument.querySelector("dialog[open]") &&
        !selected.size &&
        !root.contains(document.activeElement)
      )
        run(refresh);
    }, 120000);
  }
  window.tjySupplier = { mount, nav };
})();
