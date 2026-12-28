(() => {
  "use strict";
  const root = document.querySelector("#mobile-work");
  if (!root) return;
  const q = (s) => root.querySelector(s),
    all = (s) => Array.from(root.querySelectorAll(s));
  const e = (x) =>
    String(x ?? "").replace(
      /[<>&"']/g,
      (v) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;", "'": "&#39;" }[v])
    );
  const fmt = (x) =>
    typeof x === "object" && x !== null
      ? Array.isArray(x)
        ? x.map(fmt).join("、")
        : Object.entries(x)
            .map(([k, v]) => k + " " + fmt(v))
            .join(" · ")
      : String(x ?? "");
  const fail = (s) => {
    throw Error(s);
  };
  async function rpc(name, args = {}, post = false) {
    try {
      return await request(name, args, post);
    } catch (err) {
      // Retry transient reads once. Never replay a write or an upload here.
      if (post || !err.network) throw err;
      await new Promise(resolve => setTimeout(resolve, 600));
      return request(name, args, false);
    }
  }
  async function request(name, args, post) {
    const path = "/api/method/tongjianyun.tongjianyun_mobile." + (name.includes(".")?name:"api."+name),
      body = new URLSearchParams(args);
    let r;
    try {
      r = await fetch(path + (post ? "" : "?" + body), {
        method: post ? "POST" : "GET",
        headers: { "X-Frappe-CSRF-Token": window.frappe?.csrf_token || window.csrf_token || "" },
        credentials: "same-origin",
        cache: "no-store",
        body: post ? body : undefined,
        signal: (typeof AbortSignal !== "undefined" && AbortSignal.timeout?.(60000)) || undefined,
      });
    } catch (err) {
      const timeout = ["TimeoutError","AbortError"].includes(err?.name);
      const hint = timeout ? "连接超时" : "网络不可用";
      throw Object.assign(Error(hint + (post ? "，请先核对办理记录" : "，请检查连接并刷新")), { network: true });
    }
    let data;
    try {
      data = await r.json();
    } catch {
      if (r.redirected || [401, 403].includes(r.status)) throw Error("请重新登录后核对当前岗位权限");
      const message = post ? "未收到提交结果，请先在记录中核对，避免重复提交" : "读取失败，请检查网络后刷新";
      throw Object.assign(Error(message), { network: true });
    }
    if (!r.ok || data.exc_type || !Object.hasOwn(data, "message")) {
      let msg = "";
      try {
        msg = JSON.parse(data._server_messages)
          .map((x) => JSON.parse(x).message)
          .join(" · ");
      } catch {}
      const err =
        msg ||
        data._error_message ||
        data.message?.message ||
        ([401,403].includes(r.status) ? "登录已失效或岗位权限不足" :
          r.status >= 500 ? (post ? "服务异常，请先核对办理记录" : "服务暂时不可用，请刷新重试") : "操作未完成，请核对现场信息");
      throw Object.assign(
        Error(
          String(err)
            .replace(/<[^>]*>/g, " ")
            .slice(0, 480)
        ),
        { network: r.status >= 502 || (!post && r.status === 500) }
      );
    }
    return data.message;
  }
  const submit = (data) => rpc("submit", { data: JSON.stringify(data) }, true);
  const paths = {
    home: "M3 10l9-7 9 7v10h-6v-7H9v7H3z",
    stock: "M3 7l9-5 9 5v10l-9 5-9-5z M3 7l9 5 9-5 M12 12v10 M8 4.5l9 5",
    photo: "M3 7h4l2-3h6l2 3h4v13H3z M16 13a4 4 0 1 1-8 0 4 4 0 0 1 8 0",
    safety: "M12 2l8 3v7q0 6-8 10-8-4-8-10V5z M8 12l3 3 5-6",
    mine: "M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M4 21v-2a8 6 0 0 1 16 0v2z",
    request: "M2 4h3l3 12h11l3-9H6 M10 20a1 1 0 1 0-2 0 1 1 0 1 0 2 0 M19 20a1 1 0 1 0-2 0 1 1 0 1 0 2 0",
    issue: "M13 4H4v16h9 M10 12h12l-5-5 M22 12l-5 5",
    accept: "M3 9V3h6 M15 3h6v6 M21 15v6h-6 M9 21H3v-6 M7 12h10",
    sample: "M3 7h18 M9 3h6v4 M5 7v14h14V7 M9 12h6v5H9z",
    visit: "M2 18h20 M4 15a8 8 0 0 1 16 0z M12 4v3",
    history: "M3 10a9 9 0 1 1 1 7 M3 5v5h5 M12 7v6l4 2",
    checks: "M5 4h14v17H5z M9 4V2h6v2 M8 13l3 3 5-6",
    devices: "M8 21H4V3h16v18H8 M7 7h10v5H7z M12 12l2-3 M8 17h1 M14 17h2",
    mealphoto: "M6 3v6h6V3 M9 3v18 M18 3v18 M18 3q-6 7 0 10",
    daily: "M3 5h18v16H3z M7 3v4 M17 3v4 M3 10h18 M8 15l3 3 5-5",
    refresh: "M20 9a8 8 0 1 0 0 7 M20 4v5h-5",
    back: "M15 5l-7 7 7 7",
    next: "M9 5l7 7-7 7",
    tasks:"M4 4h16v16H4z M7 9l1 1 2-2 M13 9h4 M7 15l1 1 2-2 M13 15h4",
    scan:"M3 8V4a1 1 0 0 1 1-1h4 M16 3h4a1 1 0 0 1 1 1v4 M21 16v4a1 1 0 0 1-1 1h-4 M8 21H4a1 1 0 0 1-1-1v-4 M3 12h18",
    apps:"M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
    messages:"M4 17h16l-2-4V9a6 6 0 1 0-12 0v4z M10 20q2 3 4 0 M12 2V1",
    staff:"M13 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M2 21v-2a7 5 0 1 1 14 0v2 M17 5a4 4 0 0 1 0 7 M18 15q4 1 4 6",
    reviews:"M7 3H4v18h16v-4 M8 16v-4l10-10 4 4-10 10z M16 4l4 4 M5 6h5",
    search:"M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0 M15 15l6 6",
    progress:"M3 5h6v5H3z M15 14h6v5h-6z M9 7h7v3 M15 17H7v-4",
    nutrition:"M12 4v17 M6 11v10 M18 8v13 M3 21h18",
    closure:"M4 3h16v18H4z M7 8l1 1 2-2 M13 8h4 M7 14l1 1 2-2 M13 14h4",
    publication:"M3 9h5l12-5v16L8 15H3z M6 15l1 6h4l-1-5 M8 9v6",
    forecast:"M4 3h16v18H4z M8 16v-3 M12 16V8 M16 16v-6",
    today_menu:"M12 6q-4-4-10-2v15q6-2 10 2 4-4 10-2V4q-6-2-10 2v15 M5 9l4 1 M15 10l4-1",
    supply:"M2 5h12v12H8 M4 17H2V5 M14 9h4l4 4v4h-2 M14 17h2 M8 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0 M20 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
    funds:"M4 5h16v15H4z M8 8l4 4 4-4 M9 12h6 M9 15h6 M12 12v5",
    assistant:"M10 3l2.5 6 6 2.5-6 2.5-2.5 6-2.5-6-6-2.5 6-2.5z M19 2v5 M16.5 4.5h5 M19 16v5 M16.5 18.5h5",
    classes:"M2 8l10-5 10 5-10 5z M6 11v6q6 4 12 0v-6 M22 9v8",
    tick:"M4 12l5 5L20 6", mic:"M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0z M5 10v1a7 7 0 0 0 14 0v-1 M12 18v4",
    warnings:"M12 3l10 17H2z M12 9v4 M12 16h.1",
    alarms:"M8 19h8 M5 15v-5a7 7 0 1 1 14 0v5l2 2H3z M10 21h4 M12 8v4 M2 6l2-3 M22 6l-2-3",
    places:"M20 10a8 8 0 0 0-16 0q0 6 8 12 8-6 8-12 M15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
    settings:"M3 6h18 M3 12h18 M3 18h18 M7 4v4 M17 10v4 M11 16v4",
    access:"M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h3v3h4v4h-3 M14 20h1",
    office:"M4 21V3h11v18 M15 8h5v13 M2 21h20 M8 7h3 M8 11h3 M8 15h3",
  };
  const icon = (k) =>
    `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${
      paths[k] ||
      paths[
        {
          kitchen:"mealphoto", sync:"refresh", log:"history", regional:"office", fix:"reviews", orders: "request", credential:"checks",
          inventory: "stock",
          in: "stock",
          out: "issue",
          return: "history",
          count: "checks",
          dispatch: "issue",
          loss: "stock",
          weekly: "daily",
          monthly: "daily",
          training: "checks",
          test: "sample",
          food: "checks",
        }[k]
      ] ||
      paths.safety
    }"/></svg>`;
  const url = new URL(location.href),
    tab0 = url.searchParams.get("tab");
  let opt,
    place = {},
    returnDay = "",
    desk,
    tab = ["apps","tasks","scan","mine"].includes(tab0)?tab0:["stock","safety","photo"].includes(tab0)?"apps":"home",
    extra = {},
    kind = "",
    panel = null,
    key = "",
    draft = {},
    queue,
    items = [],
    busy = false,
    syncing = false,
    dirty = false,
    seq = 0,
    online = navigator.onLine,
    noticeTimer;
  let scan = new URLSearchParams(url.hash.slice(1)).get("scan");
  if (scan) history.replaceState(null, "", url.pathname + url.search);
  const notice = document.createElement("div");
  notice.className = "mw-toast";
  notice.setAttribute("role", "status");
  document.body.append(notice);
  function tell(s) {
    clearTimeout(noticeTimer);
    notice.textContent = s;
    notice.hidden = false;
    noticeTimer = setTimeout(() => (notice.hidden = true), 4200);
  }
  function problem(err) {
    const msg = q("#mw-error");
    if (msg) {
      msg.textContent = err.message;
      msg.hidden = false;
      msg.setAttribute("role", "alert");
      msg.tabIndex = -1;
      msg.focus({preventScroll:true});
      msg.scrollIntoView({block:"center"});
    }
    tell(err.message);
  }
  const opts = (values, sel, placeholder = "请选择") =>
    (placeholder ? `<option value="">${e(placeholder)}</option>` : "") +
    (Array.isArray(values) ? values.map((x) => [x, x]) : Object.entries(values || {}))
      .map(([v, t]) => `<option value="${e(v)}" ${String(sel) === String(v) ? "selected" : ""}>${e(t)}</option>`)
      .join("");
  const btn = (text, act, cls = "", id = "") =>
    `<button type="button" class="${cls}" data-do="${e(act)}" data-id="${e(id)}">${text}</button>`;
  const hint = (s) => `<p class="hint">${e(s)}</p>`;
  const card = (title, body) => `<section><h2>${title}</h2>${body}</section>`;
  const empty = (s) => `<p class="quiet">${e(s)}</p>`;
  // A direct school QR always takes precedence. Only remember an explicit selector change.
  const lastSiteKey = () => "tjy.mw.site." + opt.user;
  function preferredSite() {
    try {
      const last = JSON.parse(localStorage.getItem(lastSiteKey()) || "{}");
      if (Object.hasOwn(opt.schools, last.company) && Object.hasOwn(opt.schools[last.company], last.canteen))
        return last;
    } catch {}
    return {};
  }
  function scope(co, site, day) {
    const schools = opt.schools;
    const company = Object.hasOwn(schools, co) ? co : (Object.keys(schools).find(name => !Object.hasOwn(schools[name], "__school__")) || Object.keys(schools)[0]),
      sites = schools[company];
    return { company, canteen: Object.hasOwn(sites, site) ? site : Object.keys(sites)[0], day: day || opt.today };
  }
  function queueRows() {
    return (
      items
        .map(
          ({ data, status, reason }, i) =>
            `<article><h3>${e(desk.actions[data.kind] || data.kind)}<em>${e(status)}</em></h3>${hint(
              [data.company, data.day, data.reason, reason].filter(Boolean).join(" · ")
            )}<div class="actions">${
              status === "草稿" ? btn("继续填写", "resume", "", i) : btn("重试原单", "retry", "", i)
            }${btn("移除", "removeLocal", "link", i)}</div></article>`
        )
        .join("") || empty("暂时没有本地记录")
    );
  }
  const carts = ["request", "issue", "in", "out", "count"];
  const binding = (obj, path) => path.split(".").reduce((v, k) => v?.[k], obj);
  function set(path, x) {
    const ks = path.split("."),
      last = ks.pop();
    let obj = draft;
    for (const k of ks) obj = obj[k] ??= {};
    obj[last] = x;
  }
  function input(label, path, type = "text", required = true, values = null, placeholder = "") {
    const val = binding(draft, path),
      attrs = `data-field="${e(path)}" ${required ? "required" : ""} aria-label="${e(label)}"`;
    let tag = values
      ? `<select ${attrs}>${opts(values, val, placeholder || "请选择")}</select>`
      : type === "area"
      ? `<textarea ${attrs} placeholder="${e(placeholder)}">${e(val)}</textarea>`
      : `<input type="${type}" ${attrs} ${
          type === "number" ? 'min="0" step="any" inputmode="decimal"' : ""
        } value="${e(val)}" placeholder="${e(placeholder)}">`;
    if (type === "check")
      return `<label class="tick"><input type="checkbox" ${attrs} ${val ? "checked" : ""}>${e(label)}</label>`;
    return `<label>${e(label)}${required ? " <i>*</i>" : ""}${tag}</label>`;
  }
  const pick = (label, path, values, required = true, placeholder) =>
    input(label, path, "select", required, values, placeholder);
  function proof(needed = false) {
    return `<div class="proof">${
      draft.photo
        ? `<img alt="现场照片预览" src="data:image/jpeg;base64,${e(draft.photo)}">${btn(
            "移除照片",
            "erase",
            "link"
          )}`
        : ""
    }<div class="pair">${["拍摄现场", "选择照片"]
      .map(
        (s, i) =>
          `<label>${icon("photo")}${s}${needed ? " *" : ""}<input type="file" accept="image/*" ${
            i ? "" : 'capture="environment"'
          }></label>`
      )
      .join("")}</div></div>`;
  }
  const now = () => panel.now.slice(11, 16);
  function preferredMeal(){
    const hour=Number(now().slice(0,2));
    return hour<9?"早餐":hour<11?"早点":hour<14?"午餐":hour<17?"午点":"晚餐";
  }
  function initDraft() {
    const v = { ...place, kind, user: opt.user, uid: crypto.randomUUID() };
    if (carts.includes(kind)) Object.assign(v, { store: panel.stores[0] || "", lines: [], due: opt.today });
    if (panel.spec) {
      v.fields = {};
      for (const f of panel.spec)
        if (f.type === "time") v.fields[f.label] = now();
        else if (["记录人", "取样人"].includes(f.label)) v.fields[f.label] = opt.label;
    }
    if (panel.labels)
      Object.assign(v, {
        version: panel.previous?.version || "",
        entry: panel.labels.map((f) => (f === "时间" ? now() : f === "经办人" ? opt.label : "")),
      });
    if (panel.controls) v.checks = {};
    if (panel.sources) {
      v.time=now();
      const preferred=preferredMeal();
      const choice=panel.sources.length===1?panel.sources[0]:place.day===opt.today?panel.sources.find(x=>x.slot===preferred):null;
      if(choice){v.slot=choice.slot;v.source=choice.day||choice.external;}
    }
    if(v.fields&&place.day===opt.today&&panel.spec.some(f=>f.label==="餐次"&&f.type==="select"))v.fields["餐次"]=preferredMeal();
    if (key) v.key = key;
    if (kind === "accept" && key) {
      const r = panel.receipt;
      Object.assign(v, {
        op: "save",
        key: r.receipt,
        version: r.modified,
        note: r.note || "",
        lines: r.lines.map(({ id, actual, result, reason, rejected, verified, note_exception, hold }) => ({
          id,
          actual,
          result: result || "待检查",
          reason,
          rejected,
          verified: verified ? 1 : 0,
          note_exception,
          hold,
        })),
      });
    }
    return v;
  }
  const submitBar = (label, canSave = true) =>
    `<div class="submit">${
      queue && canSave ? btn("存草稿", "saveLocal") : ""
    }<button type="submit" class="primary" ${panel?.defer && !draft.op ? "disabled" : ""}>${panel?.defer && !draft.op ? "待供餐阶段开放" : e(label)}</button></div>`;
  const form = (body, label, save = true) => `<form>${body}${submitBar(label, save)}</form>`;
  function meter(path, ref, purpose, unit) {
    const k = path ? path + "." : "",
      sel = binding(draft, k + "reading");
    const list = (panel.weights || []).filter((x) => x.purpose === purpose && x.ref === ref && !x.used);
    return `<div class="meter"><small>秤端关联码 · ${e(ref)}</small> ${btn("刷新称重", "weigh", "link")}${
      list.length || sel
        ? pick(
            "称重净重",
            k + "reading",
            Object.fromEntries(list.map((x) => [x.key, x.kg + " kg · " + x.at.slice(11, 19)])),
            false,
            "手动录入（" + unit + "）"
          ) + (sel ? input("修改称重原因", k + "override", "text", false) : "")
        : hint("暂无匹配读数，可手动录入")
    }</div>`;
  }
  const favoriteKey = () => "mw.freq." + opt.user + "." + place.canteen;
  function favorites() {
    try {
      return JSON.parse(localStorage.getItem(favoriteKey()) || "[]");
    } catch {
      return [];
    }
  }
  function stockLabel(b) {
    if (!b) return "";
    return "账面 " + e(b.qty) + " · 可追溯 " + e(b.traceable ?? "—") + " · 可领 " + e(b.issuable ?? "待核对");
  }
  function balance(code) {
    return panel.balances?.find((x) => x.store === draft.store && x.code === code);
  }
  function matches(row, s) {
    return JSON.stringify(row).toLowerCase().includes(s.trim().toLowerCase());
  }
  function foods(s) {
    if (kind === "out") {
      const rows = (panel.issues || []).filter(r => r.fields.库房 === draft.store);
      if (!rows.length) return empty("当前库房没有待领用的已审核申请。请核对业务日期、库房和出库申请。");
      return rows.filter(r => matches([r.id, r.fields, panel.foods[r.fields.食材]?.name], s))
        .map(r => {
          const f = r.fields;
          const name = panel.foods[f.食材]?.name || f.食材;
          return btn("<strong>" + e(name) + "<small>" + e(r.day + " · " + r.id + " · " + f.用途) +
            "</small></strong><span>" + e(f.申请量 + " " + f.单位) + "</span><b>＋</b>", "add-issue", "task", r.id);
        }).join("") || empty("未找到对应的出库申请");
    }
    const fav = favorites(),
      codes = Object.keys(panel.foods).filter((k) => matches([k, panel.foods[k].name], s));
    const query = s.trim().toLowerCase();
    const available = new Set((panel.balances || [])
      .filter(x => x.store === draft.store && Number(x.issuable ?? x.qty) > 0).map(x => x.code));
    const rank = new Map(codes.map(k => {
      const name = panel.foods[k].name.toLowerCase();
      const match = query && (name === query || k.toLowerCase() === query) ? 8 :
        query && name.startsWith(query) ? 4 : 0;
      return [k, match + (fav.includes(k) ? 2 : 0) + Number(available.has(k))];
    }));
    const collator = new Intl.Collator("zh-CN");
    codes.sort((a, b) => rank.get(b) - rank.get(a) || collator.compare(panel.foods[a].name, panel.foods[b].name));
    return (
      codes
        .slice(0, s ? 30 : 6)
        .map((k) => {
          const item = panel.foods[k],
            b = balance(k);
          return btn(
            `<strong>${fav.includes(k) ? "★ " : ""}${e(item.name)}<small>${e(k)}</small></strong><small>${
              stockLabel(b) + " "
            }${e(item.unit)}</small><b>＋</b>`,
            "add",
            "task",
            k
          );
        })
        .join("") || empty("未找到可用食材")
    );
  }
  function cartLines() {
    return (
      draft.lines
        .map((l, i) => {
          const k = "lines." + i,
            food = panel.foods[l.code],
            b = balance(l.code),
            act = { in: "入库", out: "出库", count: "盘点" }[kind];
          return `<article><h3>${e(food?.name || l.code)}${btn("移除", "drop", "link", i)}</h3>
 ${kind === "out" ? hint(l.issue ? "原申请 " + l.issue + " · 须按审核数量补录" : "旧草稿未关联原申请，请移除此行后从已审核申请重新选择。") : ""}
 <small>单位 · ${e(l.unit)}</small><div class="stepper">${btn("−", "less", "", i)}${input(
            "数量（" + l.unit + "）",
            k + ".qty",
            "number"
          )}${btn("＋", "more", "", i)}</div>
 <small>${stockLabel(b)}</small>
 ${kind === "out" && b && b.qty > b.traceable && desk.actions.in ?
    hint("部分账面库存没有有效批次，请先核对原入库日的补录记录和有效期。") + btn("核对补录入库","trace-stock","link") : ""}
 ${kind === "in" ? input("入库单位成本", k + ".rate", "number") : ""}${
            act ? meter(k, l.code, act, l.unit) : ""
          }</article>`;
        })
        .join("") || empty(kind === "out" ? "选择上方申请，自动带入食材和审核数量" : "点击上方食材加入清单")
    );
  }
  function cart() {
    const stock = ["in", "out"].includes(kind);
    if (!panel.stores.length) return empty("本食堂尚未关联可用库房，请联系管理员");
    if (kind === "out" && !draft.lines.length && !panel.issues?.some(r => r.fields.库房 === draft.store)) {
      const guide = panel.issues?.length
        ? "当前库房没有可补录的申请，其他库房有已审核申请，请切换库房查看。"
        : "暂无可补录的已审核申请。请核对业务日期和出库申请。若已补录，请在出库办理中查看历史补录待核对记录，避免重复出库。";
      return card(
        "选择已审核出库申请",
        pick("库房", "store", panel.stores) + hint(guide) +
          (desk.actions.issue ? btn("查看出库申请", "open", "task", "issue") : "") +
          (desk.actions.dispatch ? btn("查看出库办理", "open", "task", "dispatch") : "")
      );
    }
    return form(
      card(
        "作业信息",
        pick("库房", "store", panel.stores) +
          (kind === "request" ? input("需用日期", "due", "date") : "") +
          input(stock ? "补录原因" : "用途或说明", "reason")
      ) +
        card(
          kind === "out" ? "选择已审核出库申请" : "选择食材",
          '<input type="search" id="mw-search" placeholder="搜索食材名称或编码" aria-label="搜索食材"><div id="choices">' +
            foods("") +
            "</div>"
        ) +
        card("已选食材 · " + draft.lines.length, cartLines()) +
        (stock || kind === "count"
          ? card(
              "现场凭证",
              hint(
                stock
                  ? "保留业务日期及上传时间，由其他授权人员复核入账。"
                  : "盘点只登记实盘量，库存调整需另行复核。"
              ) + proof(stock)
            )
          : ""),
      stock ? "提交补录待复核" : kind === "count" ? "登记盘点" : "提交申请"
    );
  }
  function sourceForm() {
    const visit = kind === "visit",
      sources = panel.sources;
    const s = sources.find((x) => (x.day || x.external) === draft.source && x.slot === draft.slot);
    let content = visit
      ? pick("为已签到人员拍照", "booking", panel.visitors, false, panel.create ? "本人陪餐" : "请选择签到记录") +
        hint("代拍只上传照片，领导或家长本人评价后生成陪餐记录。")
      : "";
    if (!draft.booking) {
      if (!panel.create || !sources.length)
        return card(
          "现场登记",
          content +
            empty(!panel.create ? "当前岗位只可查看记录或为已签到人员拍照" : "当日暂无已确认实际供餐的餐次")
        );
      content +=
        `<label>供餐餐次 <i>*</i><select id="source" required>${opts(
          Object.fromEntries(sources.map((x, i) => [i, x.slot + " · " + (x.day || x.external)])),
          sources.indexOf(s)
        )}</select></label>` + input("现场时间", "time", "time");
      content += visit
        ? pick("陪餐评价", "evaluation", ["满意", "需改进", "发现食品安全问题"]) +
          input("意见反馈", "feedback", "area") +
          input("我已到场并实际参加陪餐", "attested", "check")
        : pick("留样菜品", "dish", s?.dishes || {}) +
          input("留样量（克）", "weight", "number") +
          input("存放位置", "place");
    }
    return form(card("现场登记", content + proof(true)), draft.booking ? "上传陪餐照片" : "提交记录");
  }
  function logForm() {
    if (panel.spec)
      return form(
        card(
          "新增记录",
          panel.spec
            .map((f) => {
              const p = "fields." + f.label,
                values = panel.options[f.type] || (f.type.includes("/") ? f.type.split("/") : null);
              return input(
                f.label,
                p,
                ["temp", "qty", "pct"].includes(f.type)
                  ? "number"
                  : ["date", "time"].includes(f.type)
                  ? f.type
                  : "text",
                f.required,
                values
              );
            })
            .join("") + proof(kind === "mealphoto")
        ),
        kind === "loss" ? "提交审核" : "上传记录"
      );
    if (panel.labels) {
      const prev = panel.previous;
      const receipt = prev?.id ? card("当日专项台账 · 已报送",
        hint([prev.reported, prev.reason ? "未发生 · " + prev.reason : "已登记 " + prev.entries.length + " 条"].join(" · ")) +
        (prev.reason ? hint("补录明细将替换当天的未发生说明，请核对日期和实际情况。") : "")) : "";
      return (
        receipt + form(
          card(
            "新增明细",
            panel.labels
              .map((x, i) =>
                input(
                  x,
                  "entry." + i,
                  x === "时间" ? "time" : /（克|（千克/.test(x) ? "number" : "text",
                  true,
                  x === "检查结果" ? ["正常", "异常"] : null,
                  x === "场所或器具" ? "餐厅、餐具、消毒柜等" : ""
                )
              )
              .join("") +
              input("异常与处置", "exception", "area", false) +
              proof() +
              hint("追加至当天台账。上传新照片会更新当日凭证。")
          ),
          "上传明细"
        ) +
        (prev?.entries
          ? card(
              "当日台账",
              prev.entries.map((v) => `<article>${e(v.join(" · "))}</article>`).join("") +
                (prev.photo ? btn("查看凭证", "photo", "", prev.id) : "")
            )
          : "")
      );
    }
    if (kind === "training" && !panel.create) return "";
    if (kind === "training")
      return form(
        card(
          "安全培训",
          pick("参加人员", "worker", panel.workers) +
            input("培训主题", "topic") +
            input("讲师", "trainer") +
            input("时长（小时）", "hours", "number") +
            pick("考核结果", "result", ["合格", "待补训", "未通过"]) +
            proof(true)
        ),
        "登记培训"
      );
    if (panel.controls) {
      const prior = panel.prior?.length
        ? card(
            "上期记录 · " + panel.prior.length,
            panel.prior
              .map((x) => hint([x.service_date, x.summary, x.signed_by, x.finding].filter(Boolean).join(" · ")))
              .join("")
          )
        : "";
      if (panel.rows.length || panel.create === false) return prior;
      return (
        prior +
        form(
          card(
            "逐项检查",
            panel.controls
              .map(
                (x) =>
                  `<article>${pick(x, "checks." + x + ".result", ["正常", "异常", "不适用"])}${input(
                    "检查说明",
                    "checks." + x + ".note",
                    "text",
                    false
                  )}</article>`
              )
              .join("") +
              input("检查总结", "note", "area") +
              pick("异常整改责任人", "worker", panel.workers, false) +
              input("整改期限", "due", "date", false) +
              proof()
          ),
          "本人签字上报"
        )
      );
    }
    return "";
  }

  function incoming() {
    const r = panel.receipt;
    if (!r)
      return form(
        card(
          "配送批次",
          input("随货码", "token", "text", true, null, "请输入或扫描批次码") +
            btn(icon("scan")+"扫一扫", "scan") +
            hint("扫描随货单上的批次二维码，或使用扫码枪。")
        ),
        "打开验收单",
        false
      );
    const body =
      card(
        e(r.vendor),
        hint(r.name + " · " + r.receipt) +
          hint("随货票证 " + (fmt(r.notes) || "暂无")) +
          (r.has_photo ? btn("查看现场凭证", "photo", "", r.receipt) : "")
      ) +
      card(
        "验收明细 · " + r.lines.length,
        '<input type="search" id="filter-lines" placeholder="输入食材名称、条码或编码">' +
          r.lines
            .map((l, i) => {
              const p = "lines." + i;
              return `<details class="inspection" data-line="${i}"><summary>${e(l.title)} · ${e(l.expected)} ${e(
                l.unit
              )} <em>${e(draft.lines[i].result)}</em></summary>
 ${hint([l.code, l.lot, fmt(l.issues)].filter(Boolean).join(" · "))}
 ${input("实收量", "lines." + i + ".actual", "number", false)}
 ${meter(p, l.id, "采购", l.unit)}
 ${pick("质量结果", p + ".result", ["待检查", "合格", "部分拒收", "拒收", "未到货"])}
 ${input("拒收数量", p + ".rejected", "number", false)}${input("差异原因", p + ".reason", "text", false)}
 ${input("已核验票证", p + ".verified", "check", false)}${input(
                "票证异常说明",
                p + ".note_exception",
                "text",
                false
              )}
 </details>`;
            })
            .join("")
      ) +
      card(
        "到货凭证",
        input("已核验送货单号", "note", "text", false) +
          btn("采集当前位置", "geo") +
          hint(draft.position || r.position || "未采集位置") +
          proof()
      );
    return (
      (r.writable ? form(body, "保存验收现场") : `<fieldset disabled>${body}</fieldset>`) +
      (r.submit
        ? card(
            "复核入库",
            hint("仅对已保存的验收信息生效，修改后请先保存。") + btn("复核并提交入库", "post", "primary")
          )
        : "")
    );
  }
  function returnForm() {
    if (!panel.receipt)
      return card("选择采购入库单", input("入库单号", "key") + btn("调取入库明细", "lookup", "primary"));
    const r = panel.receipt.find((x) => x.id === draft.line);
    return form(
      card(
        e(key),
        pick(
          "退库食材",
          "line",
          Object.fromEntries(
            panel.receipt.map((x) => [x.id, [x.title, x.lot || "原单行 " + x.idx,
              x.store, "原收 " + x.qty + " " + x.unit, "可退上限 " + (x.remaining ?? "待核对")].join(" · ")])
          )
        ) +
          (r ? hint("原单行 " + r.idx + " · " + (r.lot || "未记录批号") +
            " · " + r.store + " · 可退上限 " + (r.remaining ?? "待核对") + " " + r.unit + "，以复核时库存为准") : "") +
          input("退库数量", "qty", "number") +
          (r ? meter("", r.id, "退库", r.unit) : "") +
          input("退库原因", "reason", "area") +
          proof()
      ),
      "提交退库待复核"
    );
  }
  function devices() {
    return (
      card(
        "设备在线状态",
        panel.devices
          .map(
            (x) =>
              `<article><h3>${e(x.title)}<em>${x.online ? "在线" : "离线"}</em></h3>${hint(
                x.kind + " · " + (x.seen || "暂无上报")
              )}</article>`
          )
          .join("") || empty("暂无已接入设备")
      ) +
      card(
        "电子秤记录",
        panel.weights
          .map(
            (x) =>
              `<article><h3>${e(x.purpose)} · ${e(x.kg)} kg<em>${x.used ? "已关联" : "待关联"}</em></h3>${hint(
                [x.ref, x.title, x.at, x.gross != null ? "毛重 " + x.gross + " · 皮重 " + x.tare : ""].join(" · ")
              )}</article>`
          )
          .join("") || empty("暂无当日称重")
      )
    );
  }
  const facts = (fields) =>
    `<dl>${Object.entries(fields || {})
      .filter(([, v]) => v != null && v !== "")
      .map(([f, v]) => `<dt>${e(f)}</dt><dd>${e(fmt(v))}</dd>`)
      .join("")}</dl>`;
  function record(r, i) {
    const detail = (r.lines || [])
      .map(
        (l) =>
          `<article><h3>${e(l.title || panel.foods?.[l.code]?.name || l.code)}<b>${e(l.qty)} ${e(
            l.unit
          )}</b></h3>${hint(
            [
              l.code,
              l.store,
              l.due,
              l.price != null ? "单价 " + l.price : "",
              l.book != null ? "账面 " + l.book : "",
            ]
              .filter(Boolean)
              .join(" · ")
          )}</article>`
      )
      .join("");
    const repeat =
      r.lines?.length && ["orders", "issue", "request"].includes(kind) && desk.actions.request && kind !== "issue";
    return `<article class="record" data-ref="${e(r.id)}"><h3>${e(r.title)}<em>${e(r.state)}</em></h3>${hint(
      [r.operation, r.id].filter(Boolean).join(" · ")
    )}${facts(r.fields && r.food_name ?
      { ...r.fields, 食材: r.food_name + " · " + r.fields.食材 } : r.fields || r.payload)}
 ${
   detail
     ? `<details><summary>查看明细 · ${r.lines.length} 项</summary>${detail}${
         repeat ? btn("复制为采购申请", "copy", "", i) : ""
       }</details>`
     : ""
 }
 <div class="actions">${r.inspect ? btn("核对验收", "inspect", "", r.id) : ""}${
      r.photo ? btn("查看照片", "photo", "", r.id) : ""
    }${kind === "sample" ? btn("打印标签", "print","",r.id) : ""}
 ${kind === "dispatch" && r.review_issue ? btn("核对原申请", "review-issue", "", i) : ""}
 ${
   kind === "history" && r.title === "入库" && r.purchase && desk.actions.return
     ? btn("办理退库", "return", "", r.id)
     : ""
 }
 ${(r.actions || []).map((act, j) => btn(e(act), "act", "", i + "-" + j)).join("")}</div></article>`;
  }
  function records(s = "") {
    const rows = panel.rows;
    const html = rows.map((r, i) => (matches(r, s) ? record(r, i) : "")).join("");
    if (!html && !s && kind === "orders")
      return empty(panel.order_start
        ? "这30天没有可见的采购订单。可将顶部日期改为更早的下单日。"
        : "当前范围没有可见的采购订单。可查看近30天，或在顶部选择下单日。");
    return html || empty(s ? "没有匹配记录" : "暂无记录");
  }
  function orderFilter() {
    const history = Boolean(panel.order_start);
    const message = history
      ? `按下单日期查询 · ${panel.order_start} 至 ${place.day}`
      : `按下单日期查询 · ${place.day}${place.day === opt.today ? "，另含此前未收齐的有效订单" : ""}。到货日可能与下单日不同。`;
    return `<div class="modes">${btn("所选日", "order-period", history ? "" : "active")}
      ${btn("近30天", "order-period", history ? "active" : "", "history30")}</div>` + hint(message);
  }
  function actionForm() {
    const row = panel.rows.find((x) => x.id === draft.key);
    if (!row) return empty("记录已更新，请刷新");
    if (kind === "in") {
      const legacy = draft.op === "补全批次";
      return form(card(legacy ? "补全批次 · 不重复入库" : "核验批次并入库",
        record({...row, actions:[]},0) +
        hint("请核对原单、实物和票证。同一食材多批次请拆单。") +
        pick("供应商", "supplier", panel.vendors || {}) +
        row.lines.map((r,i) => {
          const path = "lots." + i + ".";
          return card(e(r.title || r.code) + " · " + e(r.qty) + " " + e(r.unit),
            input("实物批号",path+"number") + input("生产日期",path+"made","date") +
            input("到期日期",path+"expires","date") + input("数量、票证、批号和质量已核验合格",path+"checked","check"));
        }).join("") + input("核验依据与说明","note","area") + hint("上传票证及批次标签照片") + proof(true)),
        legacy ? "确认补全批次" : "复核并入库", false);
    }
    if (kind === "dispatch" && draft.op === "核对并关联") {
      return form(
        card("核对历史补录", record({ ...row, review_issue: false, actions: [] }, 0) +
          hint("匹配凭证 " + draft.entry + " · " + draft.posted + " · 仅关联已提交的历史出库单，不会再次扣减库存。") +
          input("已核对原申请、库房、食材和出库数量", "checked", "check")),
        "核对并关联", false
      );
    }
    const dispatch = kind === "dispatch",
      newFood = kind === "food" && row.operation === "新增食材" && draft.op === "审核通过";
    return form(
      card(
        e(draft.op === "dispose" ? "到期处置" : draft.op),
        record({ ...row, actions: [] }, 0) +
          (dispatch
            ? input("实际出库量", "qty", "number") + meter("", draft.key, "出库", row.fields.单位) + proof()
            : (newFood
                ? input("每百克营养数据来源", "source") +
                  Object.entries(panel.nutrients)
                    .map(([k, [t, u]]) =>
                      input(
                        t + "（" + u + "）",
                        "values." + k,
                        "number",
                        ["energy", "protein", "fat", "carbohydrate"].includes(k)
                      )
                    )
                    .join("")
                : "") +
              input(
                "办理意见或说明",
                "note",
                "area",
                !["复核提交", "生成调整草稿", "生成损耗出库"].includes(draft.op)
              ) +
              (draft.op === "提交整改" ? proof(true) : ""))
      ),
      "确认办理",
      false
    );
  }
  function content() {
    if(Object.hasOwn(ui.ws.special,kind))return ui.ws.specialView(kind);
    if(kind==="credential")return '<div id="mw-credential"></div>';
    if(desk.features?.[kind])return ui.tools.view(kind,panel);
    if (draft.op && kind !== "accept") return actionForm();
    if (kind === "devices") return devices();
    let top = carts.includes(kind)
      ? cart()
      : kind === "accept"
      ? incoming()
      : kind === "return"
      ? returnForm()
      : panel.sources
      ? sourceForm()
      : logForm();
    if (panel.labels || (kind === "accept" && key)) return top;
    const rows = card(
      (kind === "inventory"
        ? "实时结存"
        : kind === "accept"
        ? "待办批次"
        : kind === "food"
        ? "待处理申请"
        : kind === "history" ? "本园当前食堂出入库记录"
        : ["in", "out", "return"].includes(kind) ? "移动作业记录"
        : "业务记录") +
        " · " +
        panel.rows.length,
      (kind === "orders" ? orderFilter() : "") +
      (panel.rows.length ? '<input type="search" id="filter" placeholder="搜索名称、单号、经办人">' : "") +
        '<div id="records">' +
        records() +
        "</div>"
    );
    return top
      ? `<div class="modes">${btn("现场填写", "mode", !showRows ? "active" : "", "")}${btn(
          "查看记录 " + panel.rows.length,
          "mode",
          showRows ? "active" : "",
          "1"
        )}</div>` + (showRows ? rows : top)
      : rows;
  }
  let showRows = false;
  function render() {
    const title=kind?desk.actions[kind]||desk.features?.[kind]||ui.ws.special[kind]:tab==="home"?"移动工作台":ui.ws.tabs[tab];
    const hasBack=!!kind;
    root.dataset.page=kind||tab;
    root.innerHTML=`<header><div class="line">
      ${hasBack?btn(icon("back")+"返回","back","link mw-back"):'<span class="brand">'+icon("visit")+'</span>'}
      <h1>${e(title)}</h1>
      ${!kind?btn(ui.ws.badge()+"<span>消息</span>","ws.open","link mw-notice","messages"):""}
      ${btn(icon("refresh")+"<span>刷新</span>","refresh","link mw-top-refresh")}
    </div><div class="scope">
      <select id="co" aria-label="学校">${opts(Object.keys(opt.schools),place.company,"")}</select>
      <select id="site" aria-label="食堂">${opts(opt.schools[place.company],place.canteen,"")}</select>
      <input id="day" type="date" aria-label="业务日期" value="${e(place.day)}" ${planningPages.includes(kind)?'':'max="'+e(opt.today)+'"'}>
    </div></header>
    <div class="sync ${online?"":"offline"}">${e(syncText())}</div><div id="mw-error" role="alert" hidden></div>
    ${kind&&panel.notice?card("办理提示",hint(panel.notice)):""}
    ${kind==="daily"&&draft.place?hint("检查点 · "+(draft.placeTitle||"已选")):""}
    ${kind?content():ui.ws.dashboard()}
    ${kind?"":ui.ws.nav()}`;
    if(kind==="credential")window.tjyMobileCredential(q("#mw-credential"),place,panel,value=>{dirty=value;});
  }
  function syncText() {
    return (
      (online ? "已同步 " + (panel?.now||desk.now).slice(11, 19) : "当前离线") +
      "　·　" +
      (queue ? items.length + " 条本机暂存" : "仅在线办理")
    );
  }

  function chooseKind() {tab="mine";}
  async function pageFor(k,id,next,params){
    if(!k)return null;
    if(k==="log"){
      const query={period:params.period||7,offset:params.offset||0};
      return {...await rpc("workbench.panel",{...next,kind:k,...query}),...query};
    }
    if(Object.hasOwn(ui.ws.special,k))return {};
    if(desk?.features?.[k]){
      const page=k==="reviews"&&id?await rpc("reviews.detail",{company:next.company,canteen:next.canteen,category:params.category,key:id}):
        await rpc("workbench.panel",{...next,kind:k,key:id,group:params.group||"",slot:params.slot||""});
      return {...page,stage:params.stage,uid:crypto.randomUUID()};
    }
    return rpc("panel",{...next,kind:k,key:id});
  }
  async function load(k = "", id = "", next = place, resume = null, recordsOnly = false, quiet = false, params={}) {
    if (!k && next === place && returnDay) next = {...place, day:returnDay};
    const current = ++seq,
      old = place,
      followToday = !k && next.day === opt.today;
    // Let the site clock advance an idle workbench. Never roll an open form or a selected historical date.
    if (!quiet) root.setAttribute("aria-busy", "true");
    try {
      const [home, page] = await Promise.all([
        rpc("home", followToday ? {...next, day:""} : next),
        pageFor(k,id,next,params),
      ]);
      if (current !== seq || (quiet && (busy || dirty))) return;
      if(home.user&&home.user!==opt.user)fail("登录账号已变化，请刷新页面。");
      if (k && !home.actions[k]&&!home.features?.[k]&&!ui.ws.special[k]) fail("当前岗位未开通这项作业");
      if (
        resume &&
        (resume.user !== opt.user ||
          resume.company !== next.company ||
          resume.canteen !== next.canteen ||
          (resume.version &&
            resume.version !== page?.receipt?.modified &&
            resume.version !== page?.previous?.version))
      )
        fail("草稿关联信息已变化，请核对原单");
      ui.ai.stop();ui.scan.reset();
      if (!k && home.now) {
        opt.today = home.now.slice(0, 10);
        if (followToday && home.date && home.date !== next.day) next = {...next, day:home.date};
      }
      const switched = next.company !== old.company || next.canteen !== old.canteen;
      if (switched || next.day !== old.day) ui.ws.reset();
      // A dated task can open an earlier week. Return to the operator's original work day.
      if (!k || switched) returnDay = "";
      else if (params.day && old.day !== next.day && !returnDay) returnDay = old.day;
      place = next;
      extra=params;
      desk = home;
      panel = page;
      kind = k;
      key = id;
      showRows = recordsOnly;
      dirty = false;
      online = true;
      if (panel && k === "inventory")
        panel.rows = panel.balances.map((l) => ({
          title: panel.foods[l.code]?.name || l.code,
          id: l.code,
          state: l.qty + " " + l.unit,
          fields: { 仓库: l.store, 可追溯: l.traceable, 可领: l.issuable ?? "待核对", 预留: l.reserved, 库存更新: l.at },
        }));
      draft = resume || (k && desk.actions[k] ? initDraft() : {});
      if(k==="accept"&&params.token)draft.token=params.token;
      if(k==="daily"&&params.place){draft.place=params.place;draft.placeTitle=params.placeTitle;}
      ui.ws.initPage(k);
      if (scan && kind === "accept" && !key) {
        draft.token = scan;
        scan = "";
      }
      if (queue) items = await queue.list();
      if (current !== seq) return;
      render();
      ui.ws.report();
      if ((!kind || kind === "messages") && !params.deferFeed) ui.ws.hydrate(true).catch(()=>{});
      if (!quiet) {
        window.scrollTo(0, 0);
        const ref=params.code||params.target;
        if(ref&&root.querySelectorAll){
          const target=all("[data-ref]").find(el=>el.dataset.ref===ref);
          if(target){target.classList.add("mw-highlight");target.querySelector("details")?.setAttribute("open","");target.scrollIntoView({block:"center"});}
          if(params.code&&q("#filter")){q("#filter").value=params.code;q("#records").innerHTML=records(params.code);}
        }
      }
    } catch (err) {
      if (current !== seq) return;
      place = old;
      if (err.network) online = false;
      if (!quiet) {
        if (!desk) root.innerHTML = empty(err.message) + btn("重新加载", "reload");
        else if(!dirty)render();
        throw err;
      }
    } finally {
      if (current === seq) root.removeAttribute("aria-busy");
    }
  }
  const leave = () => !dirty || confirm("当前填写内容尚未保存，确认离开？");
  const planningPages = ["classes","today_menu","publication","nutrition","closure","progress"];
  const ui = {
    root,q,all,e,fmt,btn,icon,opts,hint,card,empty,tell,fail,problem,rpc,render,locked,popup,compress,queueRows,leave,
    changed:value=>{dirty=value;},flush:()=>flush(true),
    get:()=>({opt,desk,tab,place,kind,key,panel,draft,items,dirty,queue}),
    today:()=>load("","",{...place,day:opt.today}),reload:()=>load(kind,key,place,null,showRows,false,extra),
    go:id=>{
      ui.ai.stop();ui.scan.reset();
      tab=id;kind="";panel=null;key="";draft={};dirty=false;extra={};
      render();window.scrollTo(0,0);
      if(["home","tasks"].includes(id))ui.ws.hydrate(true).catch(problem);
    },
    open:async (k,id="",params={})=>{
      if(k==="scan"){ui.go("scan");return;}
      const preferredDay = params.day || place.day;
      const day = preferredDay > opt.today && !planningPages.includes(k) ? opt.today : preferredDay;
      const dest = day !== place.day ? scope(place.company,place.canteen,day) : place;
      return load(k,id,dest,null,!!params.rows,false,params);
    }
  };
  ui.ws=window.tjyWorkspace(ui);
  ui.scan=window.tjyMobileScanner(ui);
  ui.tools=window.tjyMobileTools(ui);
  ui.ai=window.tjyMobileAssistant(ui);
  const isEntry = (d) => (!d.op || d.op === "save") && !["food", "dispatch", "fix"].includes(d.kind);
  async function remember(data, status, reason = "") {
    if (!queue) fail("请联网操作，当前浏览器不支持本地存储");
    await queue.save(data, status, reason);
    items = await queue.list();ui.ws.report();
  }
  async function flush(force=false) {
    if (!queue || syncing || (!force&&busy) || !navigator.onLine) return;
    syncing = true;
    let n = 0;
    try {
      for (const item of await queue.list()) {
        if (item.status !== "待同步" || !isEntry(item.data) || (!force&&busy)) continue;
        try {
          await submit(item.data);
          await queue.remove(item.data.uid);
          n++;
        } catch (err) {
          if (err.network) break;
          await remember(item.data, "需核对", err.message);
        }
      }
      items = await queue.list();
      if(n)ui.ws.report(true);
      if (n) tell("已同步 " + n + " 条作业");
    } finally {
      syncing = false;
    }
  }
  async function send(data) {
    if (syncing) fail("正在同步本机记录，请稍后重试");
    const auto = isEntry(data);
    if (
      !confirm(
        [
          desk.actions[data.kind] || data.kind,
          data.op && !["save", "scan", "post"].includes(data.op)
            ? data.op === "dispose"
              ? "到期处置"
              : data.op
            : "",
          data.company,
          opt.schools[data.company]?.[data.canteen],
          data.day,
          data.lines?.length ? data.lines.length + " 项" : "",
          data.kind === "request" && data.due ? "需用 " + data.due : "",
          panel?.labels && panel.previous?.reason ? "提交将替换当日已报送的未发生说明" : "",
          data.op === "post"
            ? "确认复核并入库？"
            : data.op === "scan"
            ? "打开验收单？"
            : navigator.onLine
            ? "确认提交本次作业？"
            : auto
            ? "确认保存待同步记录，联网后自动提交？"
            : "当前离线，结果需联网后手动核对。",
        ]
          .filter(Boolean)
          .join(" · ")
      )
    )
      return;
    let result;
    try {
      result = await submit(data);
    } catch (err) {
      if (!err.network || !queue) throw err;
      online = false;
      await remember(data, auto ? "待同步" : "需核对", auto ? "网络中断" : "请先核查原单处理结果");
      dirty = false;
      tab = "mine";
      kind = "";
      draft = {};
      panel = null;
      render();
      tell(auto ? "已保存，联网后将自动重试" : "结果尚未确认，核对后再手动重试");
      return;
    }
    dirty = false;
    if (queue) {await queue.remove(data.uid);items=await queue.list();ui.ws.report(true);}
    const dest = data.kind;
    if (carts.includes(dest))
      try {
        localStorage.setItem(
          favoriteKey(),
          JSON.stringify([...new Set([...(data.lines || []).map((l) => l.code), ...favorites()])].slice(0, 16))
        );
      } catch {}
    const msg = result.state + " · " + (result.receipt || result.id);
    const next = { company: data.company, canteen: data.canteen, day: data.day };
    const ref = dest === "accept" && ["scan", "save"].includes(data.op) ? result.id : "";
    draft = {};
    root.innerHTML = empty(msg) + btn("返回首页", "reload");
    try {
      await load(dest, ref, next, null, !ref && dest !== "accept");
      tell(msg);
    } catch {
      root.innerHTML = empty(msg + "，请刷新查看最新状态") + btn("刷新", "reload");
    }
  }
  async function compress(file) {
    if (!file || file.size > 24 * 1024 * 1024 || !file.type.startsWith("image/")) fail("请选择 24 MB 以内的照片");
    const img = new Image(),
      url = URL.createObjectURL(file);
    try {
      img.src = url;
      await img.decode();
      const c = document.createElement("canvas"),
        r = Math.min(1, 1500 / Math.max(img.width, img.height));
      c.width = Math.max(1, Math.round(img.width * r));
      c.height = Math.max(1, Math.round(img.height * r));
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      return c.toDataURL("image/jpeg", 0.84).split(",")[1];
    } finally {
      URL.revokeObjectURL(url);
    }
  }
  function popup(html) {
    const d = document.createElement("dialog");
    d.className = "mw-popup";
    d.innerHTML = html + '<button type="button">关闭</button>';
    document.body.append(d);
    d.querySelector("button").onclick = () => d.close();
    d.onclose = () => d.remove();
    d.showModal();
    return d;
  }
  function add(code, n = 1) {
    const food = panel.foods[code];
    if (!food) fail("食材不可用，请重新选择");
    const old = draft.lines.find((l) => l.code === code);
    if (old) old.qty = +((Number(old.qty) || 0) + n).toFixed(6);
    else draft.lines.push({ code, qty: n, unit: food.unit });
    dirty = true;
  }
  function redraw() {
    const top = scrollY,
      search = q("#mw-search")?.value,
      details = all(".inspection[open]").map((x) => x.dataset.line);
    render();
    if (search && q("#mw-search")) {
      q("#mw-search").value = search;
      q("#choices").innerHTML = foods(search);
    }
    all(".inspection").forEach((d) => (d.open = details.includes(d.dataset.line)));
    window.scrollTo(0, top);
  }
  function readWeight(path, id) {
    const item = path.includes(".") ? binding(draft, path.slice(0, -8)) : draft;
    const index = Number(path.split(".")[1]),
      l =
        kind === "accept"
          ? panel.receipt.lines[index]
          : kind === "return"
          ? panel.receipt.find((x) => x.id === draft.line)
          : kind === "dispatch"
          ? { unit: panel.rows.find((x) => x.id === draft.key).fields.单位 }
          : item;
    const grams =
      panel.foods?.[l.code]?.grams ||
      { kg: 1000, g: 1, 克: 1, 千克: 1000, 公斤: 1000, 斤: 500 }[String(l.unit).toLowerCase()];
    const weight = panel.weights.find((x) => x.key === id);
    item.override = "";
    if (weight && grams) item[kind === "accept" ? "actual" : "qty"] = +((weight.kg * 1000) / grams).toFixed(6);
    else if (id) {
      item.reading = "";
      tell("该单位无法折算，请手工核实");
    }
  }
  async function click(b) {
    const { do: act, id } = b.dataset;
    if(act==="ws.segment"){panel.filter=id;render();return;}
    if(act==="ws.aimode")return ui.ai.switchMode(id);
    if(act.startsWith("ws."))return ui.ws.click(act.slice(3),id);
    if(act.startsWith("sc."))return ui.scan.click(act.slice(3),id);
    if(act.startsWith("op."))return ui.tools.click(act.slice(3),id);
    if(act.startsWith("ai."))return ui.ai.click(act.slice(3),id);
    if (act === "reload") return location.reload();
    if (act === "logout" && leave()) {
      const r = await fetch("/api/method/logout", {
        method: "POST",
        headers: { "X-Frappe-CSRF-Token": window.frappe?.csrf_token || window.csrf_token || "" },
      });
      if (r.ok) {
        dirty = false;
        location.replace("/login");
      } else fail("退出未完成，请重试");
      return;
    }
    if (act === "trace-stock") {
      if (leave()) await load("in", "", place, null, true);
      return;
    }
    if (act === "order-period" && kind === "orders") {
      if (id !== key) await load("orders", id);
      return;
    }
    if (act === "review-issue" && kind === "dispatch") {
      const row = panel.rows[id];
      if (!row?.review_issue || !desk.actions.issue || row.actions?.length) fail("申请状态已变更，请刷新");
      if (!row.version) fail("历史凭证已变化，请刷新核对");
      if (!leave()) return;
      const match = await rpc("issue_match", { ...place, day:row.day, key:row.id, version:row.version });
      if (!match?.entry || row !== panel?.rows?.[id]) fail("申请状态已变更，请重新核对");
      draft = { ...place, kind, user: opt.user, uid: crypto.randomUUID(), op: "核对并关联",
        key: row.id, version: row.version, entry: match.entry, posted:match.date };
      render();
      window.scrollTo(0, 0);
      return;
    }
    if (act === "open" && leave()) {
      await load(
        id,
        "",
        place,
        null,
        b.classList.contains("task") && !["daily", "weekly", "monthly", "accept"].includes(id)
      );
      return;
    }
    if (act === "refresh" && leave()) {
      if (!kind) await flush(true);
      await ui.reload();
      return;
    }
    if (act === "back" && leave()) {
      if (place.day > opt.today && !key && !returnDay) await ui.today();
      else if (key && desk.features?.[kind]) await load(kind);
      else if (key || (draft.op && kind !== "accept")) await load(kind, "", place, null, true);
      else await load();
      return;
    }
    if (act === "mode") {
      showRows = !!id;
      render();
      return;
    }
    if (act === "saveLocal") {
      if (syncing) fail("正在同步，请稍后重试");
      await remember(draft, "草稿");
      dirty = false;
      tab = "mine";
      panel = null;
      kind = "";
      draft = {};
      render();
      window.scrollTo(0, 0);
      tell("已保存本机草稿");
      return;
    }
    if (act === "removeLocal" && confirm("移除本机记录？服务器已处理的单据将保留。")) {
      await queue.remove(items[id].data.uid);
      items = await queue.list();
      render();
      return;
    }
    if (act === "retry") {
      return send(items[id].data);
    }
    if (act === "resume") {
      const data = { ...items[id].data };
      if (items[id].status === "草稿" && ["request", "issue"].includes(data.kind) && !data.op && data.day !== opt.today) {
        const expired = data.kind === "request" && data.due < opt.today;
        if (!confirm("这是 " + data.day + " 的申请草稿。是否按今天 " + opt.today +
          " 继续填写？将保留原食材和数量。" + (expired ? "原需用日期已过，请重新选择。" : ""))) return;
        data.day = opt.today;
        if (expired) data.due = "";
      }
      chooseKind(data.kind);
      return load(data.kind, data.key || "", scope(data.company, data.canteen, data.day), data);
    }
    if (act === "add-issue" && kind === "out") {
      const source = panel.issues.find(x => x.id === id && x.fields.库房 === draft.store);
      if (!source) fail("申请已更新，请刷新");
      const f = source.fields;
      if (draft.lines.some(x => x.code === f.食材)) fail("同种食材的不同申请请分单补录");
      draft.lines.push({code:f.食材, qty:f.申请量, unit:f.单位, issue:id, version:source.version});
      dirty = true;
      redraw();
      return;
    }
    if (act === "add") {
      add(id);
      redraw();
      tell("已添加 " + panel.foods[id].name);
      return;
    }
    if (["more", "less", "drop"].includes(act)) {
      const line = draft.lines[id];
      if (act === "drop") draft.lines.splice(+id, 1);
      else line.qty = Math.max(0, +(Number(line.qty || 0) + (act === "more" ? 1 : -1)).toFixed(6));
      dirty = true;
      redraw();
      return;
    }
    if (act === "erase") {
      delete draft.photo;
      dirty = true;
      redraw();
      return;
    }
    if (act === "photo") {
      const photo = await rpc("image", { ...place, kind, key: id }, true);
      popup(`<img alt="现场照片" src="data:image/jpeg;base64,${e(photo)}">`);
      return;
    }
    if (act === "print") {
      const label=await rpc("management.label",{company:place.company,canteen:place.canteen,kind:"sample",key:id});
      const path=label.matrix.map((r,y)=>r.map((x,i)=>x===1?"M"+i+" "+y+"h1v1h-1z":"").join("")).join("");
      const article=b.closest("article"),size=label.matrix.length+8;
      const qr=document.createElement("div");qr.className="mw-print-tag";
      qr.innerHTML=`<svg role="img" aria-label="留样码" viewBox="-4 -4 ${size} ${size}" shape-rendering="crispEdges"><path fill="black" d="${path}"/></svg>`;
      article.prepend(qr);article.classList.add("printed");
      try{window.print();}finally{qr.remove();article.classList.remove("printed");}
      return;
    }
    if (act === "geo") {
      if (!navigator.geolocation) fail("浏览器不支持定位");
      const pos = await new Promise((resolve, reject) =>
        navigator.geolocation.getCurrentPosition(resolve, reject, { enableHighAccuracy: true, timeout: 16000 })
      );
      draft.position = pos.coords.latitude + "," + pos.coords.longitude;
      draft.accuracy = pos.coords.accuracy;
      dirty = true;
      redraw();
      return;
    }
    if (act === "scan" && leave()) return ui.go("scan");
    if (act === "weigh") {
      const data = await rpc("panel", { ...place, kind: "devices" });
      Object.assign(panel, { weights: data.weights, devices: data.devices, now: data.now });
      redraw();
      tell("已更新可用称重读数");
      return;
    }
    if (act === "post") {
      if (dirty) fail("请先保存验收现场");
      return send({
        ...place,
        user: opt.user,
        uid: crypto.randomUUID(),
        kind,
        key,
        version: panel.receipt.modified,
        op: "post",
      });
    }
    if (act === "lookup") {
      if (!draft.key) fail("请输入采购入库单号");
      return load(kind, draft.key.trim());
    }
    if (act === "inspect" && leave()) return load(kind, id);
    if (act === "return" && leave()) return load("return", id, scope(place.company, place.canteen, opt.today));
    if (act === "copy" && leave()) {
      const lines = panel.rows[id].lines;
      await load("request", "", scope(place.company, place.canteen, opt.today));
      let skip = 0;
      for (const x of lines)
        if (panel.foods[x.code]?.unit === x.unit && x.qty > 0) add(x.code, Number(x.qty));
        else skip++;
      render();
      tell("已复制，请核对数量" + (skip ? "，跳过 " + skip + " 项不可用或单位不同的食材" : ""));
      return;
    }
    if (act === "act" && leave()) {
      const [i, j] = id.split("-"),
        r = panel.rows[i],
        op = r.actions[j];
      draft = {
        ...place,
        kind,
        user: opt.user,
        uid: crypto.randomUUID(),
        op: op === "到期处置" ? "dispose" : op,
        key: r.id,
        version: r.version,
        job: r.job,
      };
      if (kind === "dispatch") draft.qty = r.fields.申请量;
      render();
      window.scrollTo(0, 0);
    }
  }

  async function locked(fn) {
    if (busy) return;
    busy = true;
    root.setAttribute("aria-busy", "true");
    try {
      await fn();
    } catch (err) {
      problem(err);
    } finally {
      busy = false;
      root.removeAttribute("aria-busy");
    }
  }
  root.addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-do]");
    if (b) locked(() => click(b));
  });
  root.addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (kind === "accept" && !key) draft.op = "scan";
    locked(async () => {
      if (draft.op === "核对并关联" && !draft.checked) fail("请先核对申请和补录凭证");
      if (panel?.defer && !draft.op) fail(panel.notice);
      if (kind === "out" && !draft.op) {
        if (!draft.lines.length) fail("请先选择已审核出库申请");
        for (const l of draft.lines) {
          const r = panel.issues.find(x => x.id === l.issue && x.version === l.version);
          if (!r || r.fields.库房 !== draft.store || r.fields.食材 !== l.code)
            fail("请移除失效的食材行，重新选择当前库房的已审核申请");
          if (Number(l.qty) !== Number(r.fields.申请量)) fail("补录数量须与原申请一致");
        }
      }
      if (carts.includes(kind) && !draft.op && !draft.lines.length) fail("请先添加食材");
      if (!draft.op && ["in", "out", "sample", "mealphoto", "visit", "training"].includes(kind) && !draft.photo)
        fail("请上传现场照片");
      if (kind === "accept" && !key) draft.op = "scan";
      await send(structuredClone(draft));
    });
  });
  root.addEventListener("input", (ev) => {
    const t = ev.target,
      p = t.dataset.field;
    ui.ws.input(t);ui.tools.input(t);
    if(t.id==="ai-text"||t.id==="ai-query") {
      dirty=true;
      if(t.id==="ai-query"){panel.question=t.value;if(panel.report)panel.outdated=true;}
      else panel.memo=t.value;
    }
    if (t.id === "mw-search") q("#choices").innerHTML = foods(t.value);
    if (t.id === "filter") q("#records").innerHTML = records(t.value);
    if (t.id === "filter-lines")
      all(".inspection").forEach((x, i) => (x.hidden = !matches(panel.receipt.lines[i], t.value)));
    if (p) {
      set(p, t.type === "checkbox" ? Number(t.checked) : t.value);
      dirty = true;
      if (p.endsWith(".result") && kind === "accept")
        t.closest("details").querySelector("em").textContent = t.value;
    }
  });
  root.addEventListener("change", (ev) => {
    const t = ev.target,
      p = t.dataset.field;
    if(t.dataset.extra){
      const ext=t.dataset.extra;
      if(ext==="topic"){
        ui.ai.stop();panel.topic=t.value;panel.run=null;panel.report=null;panel.answer="";render();return;
      }
      if(["scanfile","proof","reload","vision","ocr"].includes(ext))return locked(()=>ext==="scanfile"?ui.scan.file(t):["vision","ocr"].includes(ext)?ui.ai.file(t):ui.tools.change(t));
      return;
    }
    if (["co", "site", "day"].includes(t.id)) {
      if (busy || !leave() || !q("#day").value) {
        q("#co").value=place.company;q("#site").value=place.canteen;q("#day").value=place.day;
        return;
      }
      const next = scope(q("#co").value, q("#site").value, q("#day").value);
      if (t.id !== "day" && next.day>opt.today) next.day=opt.today;
      locked(async () => {
        await load(t.id === "day" ? kind : "", t.id === "day" && kind === "orders" ? key : "", next, null, showRows);
        if (t.id !== "day" && place === next) {
          try {
            localStorage.setItem(lastSiteKey(), JSON.stringify({ company: next.company, canteen: next.canteen }));
          } catch {}
        }
      });
      return;
    }
    if (t.type === "file" && t.files[0])
      return locked(async () => {
        draft.photo = await compress(t.files[0]);
        dirty = true;
        redraw();
      });
    if (t.id === "source") {
      const s = panel.sources[t.value];
      draft.slot = s?.slot;
      draft.source = s?.day || s?.external;
      draft.dish = "";
      dirty = true;
      redraw();
      return;
    }
    if (!p) return;
    set(p, t.type === "checkbox" ? Number(t.checked) : t.value);
    if (p === "fields.食材" && kind === "loss") draft.fields.单位 = panel.foods[t.value]?.unit || "";
    if (p === "line") {
      delete draft.reading;
      delete draft.qty;
      delete draft.override;
    }
    if (p.endsWith("reading")) readWeight(p, t.value);
    if (p.endsWith("reading") || ["booking", "store", "line", "fields.食材"].includes(p)) redraw();
  });
  async function refresh() {
    if (!desk || document.hidden || syncing || busy || root.getAttribute("aria-busy") === "true") return;
    try {
      await flush();
      if (
        !dirty &&
        !kind && ["home","tasks","mine"].includes(tab) && !q("#ws-search")?.value &&
        (!root.contains(document.activeElement) || document.activeElement.tagName === "BUTTON")
      )
        await load("", "", place, null, false, true);
      else if (
        !dirty &&
        kind &&
        ["history", "inventory", "orders", "devices"].includes(kind) &&
        !(kind === "orders" && key === "history30") &&
        !root.contains(document.activeElement) &&
        !q("#filter")?.value &&
        !q("details[open]")
      )
        await load(kind, key, place, null, showRows, true);
      else if (kind && panel.weights && !showRows && document.activeElement?.tagName !== "SELECT") {
        const orig = panel,
          updated = await rpc("panel", { ...place, kind: "devices" });
        if (orig !== panel || busy) return;
        const changed =
          JSON.stringify(updated.weights) !== JSON.stringify(panel.weights) ||
          JSON.stringify(updated.devices) !== JSON.stringify(panel.devices);
        Object.assign(panel, { weights: updated.weights, devices: updated.devices, now: updated.now });
        online = true;
        if (changed) {
          if (!root.contains(document.activeElement)) redraw();
          else tell("读数更新，点击刷新称重");
        }
      }
    } catch (err) {
      if (err.network) online = false;
    }
    if (q(".sync")) q(".sync").textContent = syncText();
  }
  window.addEventListener("beforeunload", (ev) => {
    if (dirty) {
      ev.preventDefault();
      ev.returnValue = "";
    }
  });
  window.addEventListener("online", refresh);
  document.addEventListener("visibilitychange", refresh);
  window.addEventListener("offline", () => {
    online = false;
    if (q(".sync")) q(".sync").textContent = syncText();
  });
  setInterval(refresh, 20000);
  async function start() {
    opt = await rpc("options");
    if (opt.user !== root.dataset.account) fail("账号已切换，请刷新");
    const day=url.searchParams.get("day");
    const requested = url.searchParams.get("company"), site = url.searchParams.get("canteen");
    const handoff = url.searchParams.get("task") || "";
    const saved = requested || site ? {} : preferredSite();
    place = scope(requested || saved.company, site || saved.canteen,/^\d{4}-\d{2}-\d{2}$/.test(day)&&day<=opt.today?day:null);
    try {
      queue = await window.tjyMobileQueue.open(opt.user);
      await flush();
    } catch {
      queue = null;
    }
    const jump = tab==="tasks" && !scan && requested===place.company && site===place.canteen && /^[0-9a-f]{24}$/.test(handoff);
    await load("", "", place, null, false, false, {deferFeed:jump});
    if(root.dataset.worker&&navigator.serviceWorker&&window.isSecureContext)
      navigator.serviceWorker.register(root.dataset.worker,{scope:"/mobile_work"}).catch(()=>{});
    if ((requested && place.company !== requested) || (site && place.canteen !== site)) {
      scan = "";
      problem(Error("链接中的学校或食堂已不可用，请先确认当前学校和食堂。"));
      return;
    }
    const dest=url.searchParams.get("open");
    if(scan){
      const code=scan;scan="";ui.go("scan");
      if(desk.features?.scan)await ui.scan.read(code).catch(problem);
    } else if (jump) await ui.ws.openEvent(handoff).catch(problem);
    else if(dest&&ui.ws.accessible(dest))await ui.open(dest).catch(problem);
  }
  start().catch((err) => {
    root.innerHTML = empty(err.message) + btn("重新加载", "reload");
  });
})();
