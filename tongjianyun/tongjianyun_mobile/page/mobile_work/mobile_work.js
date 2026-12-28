(() => {
  "use strict";
  const PAGE = "mobile-work",
    BASE = "tongjianyun.tongjianyun_mobile.",
    SHELL = "移动工作台";
  const headings = {
    "": "移动概览",
    access: "手机访问",
    work: "手机工作台",
    roles: "岗位首页",
    shortcuts: "常用功能",
    permissions: "移动菜单权限",
    messages: "消息通知",
    operations: "移动作业记录",
    sync: "离线同步",
    devices: "设备接入",
  };
  const e = (v) =>
    String(v ?? "").replace(
      /[&<>"']/g,
      (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch],
    );
  const options = (values, selected) =>
    Object.entries(values)
      .map(([v, t]) => `<option value="${e(v)}" ${v === selected ? "selected" : ""}>${e(t)}</option>`)
      .join("");
  const choices = (list) => Object.fromEntries(list.map((t) => [t, t]));
  const select = (name, values, selected, title) =>
    `<select data-control="${name}" aria-label="${e(title)}">${options(values, selected)}</select>`;
  const button = (name, title, id = "", cl = "") =>
    `<button type="button" class="${cl}" data-op="${name}" data-key="${e(id)}">${e(title)}</button>`;
  const check = (name, title, value, checked, disabled = false) =>
    `<label class="mwd-choice"><input type="checkbox" data-check="${name}" value="${e(value)}" ${checked ? "checked" : ""} ${disabled ? "disabled" : ""}><span>${e(title)}</span></label>`;
  const section = (title, body, tools = "", cls = "") =>
    `<section class="mwd-card ${cls}"><div class="mwd-title"><h3>${e(title)}</h3>${tools}</div>${body}</section>`;
  const empty = (t) => `<div class="mwd-empty">${e(t)}</div>`;
  const note = (t) => `<p class="mwd-note">${e(t)}</p>`;
  const badge = (t, alert = false) => `<span class="mwd-badge ${alert ? "attention" : ""}">${e(t)}</span>`;
  const table = (header, rows, fallback) =>
    rows.length
      ? `<div class="mwd-table"><table><thead><tr>${header.map((h) => "<th>" + e(h) + "</th>").join("")}</tr></thead><tbody>
    ${rows.map((row) => "<tr>" + row.map((cell) => "<td>" + cell + "</td>").join("") + "</tr>").join("")}</tbody></table></div>`
      : empty(fallback);
  function qr(matrix) {
    const size = matrix.length + 8;
    const path = matrix
      .map((r, y) => r.map((v, x) => (v === 1 ? "M" + x + " " + y + "h1v1h-1z" : "")).join(""))
      .join("");
    return `<svg aria-label="扫码图形" role="img" viewBox="-4 -4 ${size} ${size}" shape-rendering="crispEdges"><rect x="-4" y="-4" width="${size}" height="${size}" fill="white"/><path fill="#132e25" d="${path}"/></svg>`;
  }
  const metric = (name, value, caption, key, style = "") =>
    `<button class="mwd-metric ${style}" data-op="route" data-key="${key}"><span>${e(name)}</span><b>${e(value)}</b><small>${e(caption)}</small></button>`;
  const rpc = async (method, args = {}, type = "GET") =>
    (await frappe.call({ method: BASE + method, args, type })).message;
  const status = (message, indicator = "green") => frappe.show_alert({ message, indicator });
  frappe.pages[PAGE].on_page_load = (wrapper) => {
    const page = frappe.ui.make_app_page({ parent: wrapper, title: SHELL, single_column: true });
    const guide = frappe.tjySuite?.setupGuide?.(page, PAGE);
    if (guide) {
      wrapper.mwdShow = guide;
      return;
    }
    const root = document.createElement("div");
    root.className = "mwd";
    page.main.empty().append(root);
    const q = (s) => root.querySelector(s),
      all = (s) => Array.from(root.querySelectorAll(s));
    const val = (k) => q('[data-control="' + k + '"]')?.value || "";
    const current = (k) => q('[data-check="' + k + '"]')?.checked || false;
    const ticked = (k) => all('[data-check="' + k + '"]:checked').map((x) => x.value);
    const off = (k) => all('[data-check="' + k + '"]:not(:checked)').map((x) => x.value);
    let optionsData,
      company,
      canteen,
      d,
      tab = "",
      generation = 0,
      day,
      period = "7",
      offset = 0,
      kind = "",
      role = "",
      entry,
      pins = [],
      dirty = false,
      busy = false,
      deviceMode = "devices",
      dialog;
    let preview = "",
      taskRef = "";
    const context = () => ({ company, canteen, user: optionsData.user });
    const leave = () => !dirty || window.confirm("本页设置尚未保存，确定放弃本次修改？");
    const saveControls = (key, t = "保存设置") =>
      `<div class="mwd-controls">${button("save", t, key, "primary")}</div>`;
    const launch = (dest, section = "home") =>
      "/mobile_work?" +
      new URLSearchParams({
        company,
        canteen,
        tab: section,
        ...(dest ? { open: dest } : {}),
        ...(section === "tasks" && taskRef ? { task: taskRef } : {}),
      });
    const jump = (dest = "", section = "home") =>
      `<a class="mwd-direct" href="${e(launch(dest, section))}" target="_blank" rel="noopener">独立打开 ↗</a>`;
    const reset = () => {
      role = "";
      kind = "";
      offset = 0;
      preview = "";
      taskRef = "";
      dirty = false;
      deviceMode = "devices";
    };
    function toolbar() {
      const sites = optionsData.schools[company];
      return `<div class="mwd-bar"><div class="mwd-main-title"><h2>${headings[tab]}</h2>
        ${select("company", choices(Object.keys(optionsData.schools)), company, "学校")}
        ${select("canteen", sites, canteen, "食堂")}</div>
        <div class="mwd-actions"><span class="mwd-stamp">${e(d.now.slice(11, 19))} 更新</span>
        ${button("refresh", "刷新")}${tab === "work" ? (preview === "tasks" ? jump("", "tasks") : jump(preview)) : button("route", "打开工作台", "work", "primary")}</div></div>`;
    }
    function accessCard(compact = false) {
      return section(
        "手机扫码访问",
        `<div class="mwd-code ${compact ? "compact" : ""}">${qr(d.matrix)}<div>
        <h4>${e(company)}</h4><span>${e(d.title)}</span>
        ${note("扫码后用本人童健云账号登录，按岗位和学校权限访问。")}
        ${compact ? "" : `<code>${e(d.launch)}</code>`}
        <div class="mwd-actions">${button("copy", "复制地址") + button("label", "打印二维码", "access")}</div></div></div>`,
        compact ? button("route", "使用说明 ›", "access", "text") : jump(),
      );
    }
    function instructions() {
      return section(
        "使用方式",
        [
          ["手机浏览器", "用手机相机扫描左侧二维码，登录后选择学校、食堂和业务日期。"],
          ["添加到主屏幕", "在浏览器菜单中选择安装应用或添加到主屏幕，也可通过「我的 → 安装与使用」操作。"],
          ["钉钉工作台", "将访问地址配置为本校钉钉应用的工作台地址。人员关联与账号授权仍由学校管理。"],
          ["微信小程序", "在本校已发布的童健云小程序内打开工作台。未接入时可在微信内访问手机网页。"],
          ["断网与换机", "换机前完成同步，待审批和入账操作需联网确认。本机保留的草稿不会自动转移。"],
        ]
          .map(([a, b], i) => `<div class="mwd-instruction"><i>${i + 1}</i><div><b>${a}</b>${note(b)}</div></div>`)
          .join(""),
      );
    }
    function history(rows) {
      return table(
        ["办理时间", "移动业务", "关联单号", "业务日期", "办理人"],
        rows.map((x) => [e(x.at), e(x.title), e(x.ref || "—"), e(x.day), e(x.actor)]),
        "所选时间范围内暂无移动作业记录",
      );
    }
    function overview() {
      const pending = d.pending.filter((r) => !r.waiting),
        rev = pending.filter((r) => r.kind === "reviews").length;
      const need = d.sync.reduce((a, x) => a + x.uncertain + x.pending, 0);
      const jobs = d.personal.jobs.join(" · ");
      const n = pending.filter((x) => x.kind !== "reviews").reduce((a, x) => a + (x.count || 1), 0);
      return `<div class="mwd-metrics">
        ${metric("我的待办", n, "含预警提醒", "tasks", "green")}
        ${metric("待我审批", rev, "仅计可独立复核的单据", "reviews", "gold")}
        ${metric("今日办理", d.own, "我的移动办理记录", "operations")}
        ${metric("待同步与需核对", need, "近 7 天上报的 " + d.sync.length + " 台设备", "sync", need ? "gold" : "")}</div>
        ${d.incomplete.length ? note(d.incomplete.join("、") + " 暂未完整读取，请刷新核对。") : ""}
        <div class="mwd-columns"><div>
        ${section(
          "工作事项",
          `<div class="mwd-assignment">${badge(jobs)}${note("按本人当前权限显示")}</div>` +
            (d.pending.length
              ? d.pending
                  .slice(0, 5)
                  .map(
                    (x) => `<button class="mwd-event" data-op="event" data-key="${e(x.event)}">
            <div><b>${e(x.title)}${x.count > 1 ? " · " + e(x.count) : ""}</b><small>${e([x.group, x.info || x.detail, x.day].filter(Boolean).join(" · "))}</small></div>
            ${badge(x.state || (x.waiting ? "等待中" : "待办理"), x.late || x.alert)}<span>›</span></button>`,
                  )
                  .join("")
              : empty("当前没有待处理事项")),
          button("route", "全部待办 ›", "tasks", "text"),
        )}
        ${section("最近办理", history(d.rows.slice(0, 6)), button("route", "全部记录 ›", "operations", "text"))}
        </div><div>${accessCard(true)}
        ${section("常用功能", `<div class="mwd-shelf">${d.personal.hot.map((k) => button("app", d.actions[k], k)).join("") || empty("暂无可用功能")}</div>`, button("route", "调整顺序 ›", "shortcuts", "text"))}
        </div></div>`;
    }
    function work() {
      const view = preview === "tasks" ? "tasks" : "home",
        dest = preview === "tasks" ? "" : preview;
      return `<div class="mwd-frame"><iframe title="手机工作台" allow="camera 'self'; geolocation 'self'; microphone 'self'; clipboard-write 'self'" src="${e(launch(dest, view))}"></iframe></div>`;
    }
    function operations() {
      return section(
        "办理明细 · " + d.total + " 条",
        `<div class="mwd-actions mwd-filters">
        <label>截至 <input aria-label="截止日期" type="date" data-control="date" value="${e(day)}" max="${e(optionsData.today)}"></label>
        ${select("period", { 1: "当天", 7: "近 7 日", 30: "近 30 日" }, period, "记录范围")}
        ${select("kind", { "": "全部业务", ...d.labels }, kind, "业务类型")}</div>` +
          history(d.rows) +
          `<div class="mwd-pagination">${offset ? button("offset", "上一页", Math.max(0, offset - 30)) : ""}
        第 ${Math.floor(offset / 30) + 1} 页 ${offset + 30 < d.total ? button("offset", "下一页", offset + 30) : ""}</div>`,
        badge(d.manager ? "当前食堂" : "仅本人"),
      );
    }
    function sync() {
      return section(
        "近 7 天上报的设备",
        note(
          "仅汇总各设备最近一次报告的数量。超过一小时未更新的记录请登录原设备核实。草稿内容和照片只保存在本机。",
        ) +
          table(
            ["账号", "设备尾号", "草稿", "待同步", "需核对", "上次同步", "状态上报"],
            d.sync.map((x) => [
              e(x.actor),
              e(x.device),
              e(x.drafts),
              x.pending ? badge(x.pending, true) : "0",
              x.uncertain ? badge(x.uncertain, true) : "0",
              e(x.last_sync || "—"),
              e(x.reported) + (x.stale ? " " + badge("待更新", true) : ""),
            ]),
            "暂未收到设备状态。使用手机工作台后会在这里显示。",
          ),
        badge(d.manager ? "当前食堂" : "仅本人"),
      );
    }
    const selectedPost = () => d.posts.find((x) => x.job === role) || d.posts[0];
    function readPost() {
      const post = selectedPost();
      role = post.job;
      const old = d.policy.roles?.[role] || {};
      entry = {
        focus: old.focus || "todo",
        muted: old.muted || [],
        hidden: old.hidden || [],
        shortcuts: old.shortcuts || [],
      };
      pins = [...entry.shortcuts];
    }
    function pickPost() {
      return `<div class="mwd-posts">${d.posts.map((x) => button("post", x.title, x.job, role === x.job ? "on" : "")).join("")}</div>`;
    }
    function pinList(labels) {
      return `<div class="mwd-pins" id="mwd-pins">${pins.map((id, i) => button("pin", i + 1 + "  " + labels[id] + "  ×", id, "slot")).join("") || note("当前沿用岗位默认顺序。")}</div>`;
    }
    function pinPanel(personal) {
      const labels = personal ? d.available : d.labels;
      const suggested = personal
        ? d.personal.hot
        : selectedPost().defaults.filter((k) => !entry.hidden.includes(k));
      return `<h4>首页常用功能</h4>${pinList(labels)}
        ${note("依次点选置顶，最多 8 项。再次点击移除，空位按岗位补齐。")}
        <div class="mwd-shelf" id="mwd-choices">${Object.entries(labels)
          .filter(([k]) => k !== "scan" && (personal || !entry.hidden.includes(k)))
          .map(([k, v]) => button("pin", v, k, pins.includes(k) ? "on" : ""))
          .join("")}</div>
        <div class="mwd-foot">${button("reset", "恢复默认", "", "text")}${note(
          (personal ? "当前实际显示" : "岗位默认") +
            " · " +
            suggested
              .map((k) => labels[k])
              .filter(Boolean)
              .join("、"),
        )}</div>`;
    }
    const channelList = (labels, muted, id = "channel") =>
      `<div class="mwd-grid">${Object.entries(labels)
        .map(([k, v]) => check(id, v, k, !muted.includes(k)))
        .join("")}</div>`;
    function settings() {
      if (tab === "shortcuts")
        return section(
          "我的常用功能",
          pinPanel(true) + saveControls("personal"),
          badge(d.personal.jobs.join(" · ")),
        );
      const post = selectedPost(),
        mode = tab === "roles";
      const body = mode
        ? `<div class="mwd-actions mwd-filters"><b>首页顺序</b>${select("focus", d.focus, entry.focus, "首页优先展示")}</div>${pinPanel(false)}
        <h4>岗位提醒</h4>${channelList(d.channels, entry.muted)}`
        : `${note(post.restricted ? "童健云管理员保留已授权的全部移动入口。" : "勾选表示允许在手机端使用，实际功能仍受本校菜单和单据权限限制。兼任岗位任一岗位关闭时，该功能在本食堂停用。")}
        <div class="mwd-grid">${Object.entries(d.labels)
          .filter(([k]) => k !== "regional")
          .map(([k, v]) => check("menu", v, k, !entry.hidden.includes(k), post.restricted))
          .join("")}</div>`;
      return `<div class="mwd-layout">${pickPost()}${section(
        post.title,
        note(post.duty || "选择岗位查看配置。") + body + (mode || !post.restricted ? saveControls("role") : ""),
        badge("仅当前食堂"),
      )}</div>`;
    }
    function messages() {
      const p = d.personal;
      const personal = section(
        "我的消息",
        note("按当前账号保存。关闭提醒后，业务待办仍然可查。") +
          channelList(p.channels, p.muted, "own") +
          (p.ding_available
            ? check("own-ding", "接收钉钉工作通知", "1", p.ding)
            : note("本账号暂不可用钉钉提醒。")) +
          saveControls("own", "保存个人设置"),
      );
      const history = section(
        "最近通知",
        table(
          ["发起时间", "渠道", "结果"],
          d.deliveries.map((x) => [e(x.time), e(x.channel), badge(x.state, x.state !== "已受理")]),
          "当前没有外部通知记录",
        ),
      );
      const cfg = d.policy || {},
        school = d.manager
          ? section(
              "食堂提醒策略",
              note("关闭的类型不会出现在当前食堂的消息列表。各岗位和个人可以进一步减少提醒。") +
                channelList(d.channels, cfg.muted || [], "school") +
                `<hr><h4>钉钉工作通知</h4>${check("ding", "允许个人订阅每日待办提示", "1", cfg.ding)}
        <div class="mwd-actions mwd-filters"><label>应用 AgentId <input type="text" data-control="agent" value="${e(cfg.agent_id)}" placeholder="本校应用 AgentId" maxlength="19"></label>
        ${select("hour", Object.fromEntries(Array.from({ length: 24 }, (_, i) => [i, i + " 时发送"])), String(cfg.hour ?? 8), "通知时间")}</div>
        ${note("按站点时间，每日最多一次。仅向已核实关联且主动订阅的人员发送登录提示，不附单据、姓名或照片。")}${saveControls("notify", "保存食堂策略")}`,
            )
          : "";
      return `<div class="mwd-columns"><div>${school || personal}</div><div>${school ? personal : ""}${history}</div></div>`;
    }
    function places() {
      const rows = Object.entries(d.policy.places || {});
      return section(
        "场所检查点",
        note("给每个场所设置一个名称，保存后打印标签。扫码定位后，由食安岗位填写当日管控记录。") +
          `<div data-location-list>${rows.map(([key, v]) => locationRow(key, v)).join("")}</div>${button("add-place", "＋ 添加检查点") + saveControls("places", "保存检查点")}`,
      );
    }
    function locationRow(k = "", v = "") {
      return `<div class="mwd-location" data-id="${e(k)}"><input placeholder="例如，切配间" maxlength="50" aria-label="检查点名称" value="${e(v)}">
        ${k ? button("label", "打印标签", "place") : ""}${button("remove-place", "移除", "", "text")}</div>`;
    }
    function devices() {
      if (d.school_only) return section("设备接入", empty("该学校尚未开设食堂，请先完成食堂设置。"));
      const screens = {
        devices: "智能设备",
        places: "场所码",
        ...(d.foods ? { food: "食材标签" } : {}),
        ...(d.admin ? { assist: "识别与语音" } : {}),
      };
      const bar = `<div class="mwd-actions mwd-filters">${Object.entries(screens)
        .map(([k, v]) => button("screen", v, k, k === deviceMode ? "on" : ""))
        .join("")}</div>`;
      if (!screens[deviceMode]) deviceMode = "devices";
      if (deviceMode === "assist")
        return (
          bar +
          section(
            "作业助手",
            note(
              "单据识别使用本站识别引擎。语音输入依赖浏览器服务，照片巡检使用已配置的巡检模型。仅在操作人主动确认后调用。",
            ) +
              check("speech", "允许语音输入", "1", d.policy.speech) +
              check("vision", "允许照片辅助巡查", "1", d.policy.vision) +
              saveControls("assistant"),
          )
        );
      if (deviceMode === "places") return bar + places();
      if (deviceMode === "food")
        return (
          bar +
          section(
            "打印食材标签",
            note("选择食材后可以预览并打印，扫码后仅显示当前食堂有权查看的库存。") +
              `<input type="search" data-control="term" placeholder="搜索食材或编码" aria-label="搜索食材"><div id="mwd-foods">${foods("")}</div>`,
          )
        );
      return (
        bar +
        section(
          "设备清单",
          d.can_register
            ? note("与智慧食堂驾驶舱共用设备登记。电子秤和留样柜可在此接入，其他监测设备在驾驶舱配置。") +
                table(
                  ["设备名称", "设备类型", "位置", "连接状态", "最近上报", "操作"],
                  d.devices.map((x, i) => [
                    `<b>${e(x.title)}</b><small>${e(x.id)}</small>`,
                    e(x.kind),
                    e(x.zone),
                    badge(x.state, ["离线", "未接入", "停用"].includes(x.state)),
                    e(x.at || "—"),
                    `<div class="mwd-actions">${d.device_kinds.includes(x.kind) ? button("device", "管理", i, "text") : ""}${x.enabled ? button("device-label", "打印标签", i, "text") : ""}</div>`,
                  ]),
                  "尚未登记设备。添加电子秤或留样柜后，可在手机端核对设备读数。",
                )
            : empty("当前账号没有此食堂的设备管理权限。"),
          d.can_register ? button("device", "＋ 接入设备", "", "primary") : "",
        )
      );
    }
    function foods(term) {
      const rows = Object.entries(d.foods).filter(([k, r]) =>
        (k + " " + r.name).toLowerCase().includes(term.trim().toLowerCase()),
      );
      return (
        note("匹配 " + rows.length + " 项" + (rows.length > 50 ? "，显示前 50 项，请缩小搜索范围" : "")) +
        table(
          ["食材", "编码", "库存单位", "操作"],
          rows
            .slice(0, 50)
            .map(([k, r]) => [e(r.name), e(k), e(r.unit), button("food-label", "打印标签", k, "text")]),
          "没有匹配的食材",
        )
      );
    }
    function modal(title, body, cls = "") {
      dialog?.close();
      const el = document.createElement("dialog");
      dialog = el;
      el.className = "mwd mwd-dialog " + cls;
      el.innerHTML =
        `<div class="mwd-title"><h3>${e(title)}</h3>${button("close", "关闭", "", "text")}</div>` + body;
      el.addEventListener(
        "close",
        () => {
          el.remove();
          if (dialog === el) dialog = null;
        },
        { once: true },
      );
      el.addEventListener("click", runClick);
      document.body.append(el);
      el.showModal();
      return el;
    }
    async function showLabel(label, key = "") {
      const token = generation;
      const result = await rpc("management.label", { company, canteen, kind: label, key });
      if (token !== generation) return;
      modal(
        "打印预览",
        `<div class="mwd-print">${qr(result.matrix)}<h4>${e(result.title)}</h4><span>${e(company)} · ${e(d.title)}</span>
          <small>${e(result.value)}</small></div>
          <div class="mwd-controls">${button("print", "打印", "", "primary")}</div>`,
        "mwd-label",
      );
    }
    function editDevice(id) {
      const row = d.devices?.[id] || {};
      modal(
        row.id ? "设备管理" : "接入设备",
        `<form class="mwd-form">
        <label>设备名称<input name="title" required maxlength="80" value="${e(row.title)}"></label>
        <label>设备类型<select name="kind" ${row.id ? "disabled" : ""}>${options(choices(d.device_kinds), row.kind)}</select></label>
        <label>所属区域<select name="zone">${options(choices(d.zones), row.zone)}</select></label>
        <label>离线判定时间（秒）<input name="ttl" type="number" min="30" max="86400" required value="${e(row.ttl || 300)}"></label>
        ${check("enabled", "启用设备", "1", row.enabled ?? true)}
        ${row.id ? check("rotate", "更换接入凭证，原凭证将失效", "1", false) : ""}
        <div class="mwd-controls">${button("save-device", row.id ? "保存设备" : "创建并显示凭证", id, "primary")}</div>
        </form>`,
      ).querySelector("form").onsubmit = (ev) => ev.preventDefault();
    }
    const post = (method, data) => rpc(method, { data: JSON.stringify({ ...context(), ...data }) }, "POST");
    async function storeDevice(id) {
      const original = d.devices[id],
        f = dialog.querySelector("form");
      if (!f.reportValidity()) return;
      const row = Object.fromEntries(new FormData(f));
      row.kind = original?.kind || row.kind;
      row.enabled = f.querySelector("[data-check=enabled]").checked;
      const rotate = !!f.querySelector("[data-check=rotate]")?.checked;
      if ((rotate || (!row.enabled && original?.enabled)) && !window.confirm("原设备接入会中断，确认继续？"))
        return;
      const out = await post("management.device", {
        key: original?.id || "",
        version: original?.version || "",
        rotate,
        row,
      });
      dialog?.close();
      await load();
      if (out.token)
        modal(
          "设备已登记",
          note("请将接入凭证交给本校授权设备管理员。关闭后无法再次查看。") +
            `<h4>设备编号</h4><code>${e(out.id)}</code><h4>接入凭证</h4><code>${e(out.token)}</code>`,
        );
      else status("设备已保存");
    }
    function draw() {
      const views = {
        "": overview,
        access: () => `<div class="mwd-columns">${accessCard()}${instructions()}</div>`,
        work,
        roles: settings,
        permissions: settings,
        shortcuts: settings,
        messages,
        operations,
        sync,
        devices,
      };
      root.innerHTML = toolbar() + `<div class="mwd-content">${views[tab]()}</div>`;
    }
    async function load() {
      const token = ++generation;
      dialog?.close();
      root.setAttribute("aria-busy", "true");
      try {
        const hints = frappe.route_options || {};
        frappe.route_options = null;
        const route = frappe.get_route()[1] || "";
        if (!Object.hasOwn(headings, route)) throw Error("未找到该菜单");
        if (!optionsData || hints.company) {
          const response = await rpc("api.options");
          if (token !== generation) return;
          optionsData = response;
          const schools = optionsData.schools;
          company = Object.hasOwn(schools, hints.company) ? hints.company : Object.keys(schools)[0];
          canteen = Object.hasOwn(schools[company], hints.canteen)
            ? hints.canteen
            : Object.keys(schools[company])[0];
          day = optionsData.today;
        }
        if (route !== tab) {
          if (route !== "work") {
            taskRef = "";
            preview = "";
          }
          tab = route;
          dirty = false;
        }
        page.set_title?.(tab ? headings[tab] : SHELL);
        const args = {
          company,
          canteen,
          page: tab,
          ...(tab === "operations" ? { day, period, offset, kind } : {}),
        };
        const response = await rpc("management.desk", args);
        if (token !== generation) return;
        if (response.account !== optionsData.user) {
          optionsData = null;
          throw Error("登录账号已变化，请刷新。");
        }
        d = response;
        dirty = false;
        if (["permissions", "roles"].includes(tab)) readPost();
        if (tab === "shortcuts") pins = [...d.personal.pins];
        draw();
      } catch (err) {
        if (token === generation)
          root.innerHTML = empty("没有载入此项工作，请核对权限或刷新重试。") + button("refresh", "重新加载");
      } finally {
        if (token === generation) root.removeAttribute("aria-busy");
      }
    }
    function pin(id) {
      const labels = tab === "shortcuts" ? d.available : d.labels;
      if (!id) pins = [];
      else if (pins.includes(id)) pins = pins.filter((k) => k !== id);
      else if (pins.length < 8) pins.push(id);
      else return status("最多置顶 8 项，请先移除一项。", "orange");
      dirty = true;
      q("#mwd-pins").outerHTML = pinList(labels);
      all("#mwd-choices button").forEach((x) => x.classList.toggle("on", pins.includes(x.dataset.key)));
    }
    async function save(area) {
      const cfg = { area, revision: d.version };
      if (area === "role") {
        if (tab === "roles") entry = { ...entry, focus: val("focus"), muted: off("channel"), shortcuts: pins };
        else {
          const hidden = off("menu");
          if (!window.confirm("保存后将调整本食堂该岗位的移动入口，已关闭的功能会从常用功能中移除。确认保存？"))
            return;
          entry = { ...entry, hidden, shortcuts: pins.filter((k) => !hidden.includes(k)) };
        }
        Object.assign(cfg, { entry, job: role });
      } else if (area === "notify") {
        if (
          current("ding") &&
          !d.policy.ding &&
          !window.confirm("确认允许本校已关联的人员自愿开通钉钉每日工作提醒？")
        )
          return;
        Object.assign(cfg, {
          muted: off("school"),
          agent_id: val("agent").trim(),
          hour: Number(val("hour")),
          ding: current("ding"),
        });
      } else if (area === "assistant")
        Object.assign(cfg, { vision: current("vision"), speech: current("speech") });
      else if (area === "places")
        cfg.places = all(".mwd-location").map((x) => ({
          id: x.dataset.id,
          title: x.querySelector("input").value.trim(),
        }));
      if (area === "personal" || area === "own") {
        const p = d.personal;
        await post("preferences.personalize", {
          revision: p.revision,
          desktop: p.desktop,
          ding: area === "own" ? current("own-ding") : p.ding,
          shortcuts: area === "personal" ? pins : p.pins,
          muted: area === "own" ? off("own") : p.muted,
        });
      } else await post("preferences.configure", cfg);
      status("已保存");
      dirty = false;
      await load();
    }
    function routeTo(value, task = "") {
      if (!leave()) return;
      taskRef = task;
      dirty = false;
      preview = value === "tasks" ? "tasks" : value === "reviews" && d.actions?.reviews ? "reviews" : "";
      if (["tasks", "reviews"].includes(value)) value = "work";
      if (tab === value) return load();
      return frappe.set_route(PAGE, value);
    }
    async function click(op, id, b) {
      switch (op) {
        case "refresh":
          if (leave()) return load();
          break;
        case "route":
          return routeTo(id);
        case "event":
          if (d.pending?.some((r) => r.event === id)) return routeTo("tasks", id);
          break;
        case "app":
          taskRef = "";
          preview = id;
          return frappe.set_route(PAGE, "work");
        case "copy":
          if (navigator.clipboard?.writeText) {
            await navigator.clipboard.writeText(d.launch);
            status("地址已复制");
          } else window.prompt("请复制本校手机访问地址", d.launch);
          break;
        case "offset":
          offset = Number(id);
          return load();
        case "post":
          if (id !== role && leave()) {
            role = id;
            readPost();
            dirty = false;
            draw();
          }
          break;
        case "pin":
          return pin(id);
        case "reset":
          return pin("");
        case "save":
          return save(id);
        case "screen":
          if (id !== deviceMode && leave()) {
            deviceMode = id;
            dirty = false;
            draw();
          }
          break;
        case "label":
          if (id === "place" && dirty) return status("请先保存检查点。", "orange");
          return showLabel(id, b.closest(".mwd-location")?.dataset.id);
        case "food-label":
          return showLabel("food", id);
        case "device-label":
          return showLabel("device", d.devices[id].id);
        case "device":
          return editDevice(id);
        case "save-device":
          return storeDevice(id);
        case "add-place":
          q("[data-location-list]").insertAdjacentHTML("beforeend", locationRow());
          q(".mwd-location:last-child input").focus();
          dirty = true;
          break;
        case "remove-place":
          if (!b.closest(".mwd-location").dataset.id || window.confirm("保存后此处原标签将失效，移除检查点？")) {
            b.closest(".mwd-location").remove();
            dirty = true;
          }
          break;
        case "close":
          return dialog?.close();
        case "print":
          return window.print();
      }
    }
    async function runClick(ev) {
      const b = ev.target.closest("[data-op]");
      if (!b || busy) return;
      busy = true;
      b.disabled = true;
      try {
        await click(b.dataset.op, b.dataset.key, b);
      } catch (err) {
        status("操作未完成，请核对提示或刷新后重试。", "orange");
      } finally {
        busy = false;
        b.disabled = false;
      }
    }
    root.addEventListener("click", runClick);
    root.addEventListener("input", ({ target: t }) => {
      if (t.dataset.control === "term") {
        q("#mwd-foods").innerHTML = foods(t.value);
        return;
      }
      if (t.dataset.check || ["agent", "hour", "focus"].includes(t.dataset.control) || t.closest(".mwd-location"))
        dirty = true;
    });
    root.addEventListener("change", ({ target: t }) => {
      const k = t.dataset.control;
      if (k === "company" || k === "canteen") {
        if (!leave() || busy) {
          t.value = k === "company" ? company : canteen;
          return;
        }
        if (k === "company") {
          company = t.value;
          canteen = Object.keys(optionsData.schools[company])[0];
        } else canteen = t.value;
        reset();
        load();
        return;
      }
      if (["date", "period", "kind"].includes(k)) {
        if (!val("date") || val("date") > optionsData.today) {
          t.value = day;
          return;
        }
        day = val("date");
        period = val("period");
        offset = 0;
        kind = val("kind");
        load();
      }
    });
    frappe.router.on("change", () => {
      if (frappe.get_route()[0] !== PAGE) {
        ++generation;
        dialog?.close();
        root.replaceChildren();
        optionsData = null;
        d = null;
        reset();
      }
    });
    wrapper.mwdShow = load;
  };
  frappe.pages[PAGE].on_page_show = (w) => w.mwdShow();
})();
