/* Mobile shell, inbox, local queue state and preferences. All actions use the active school session. */
window.tjyWorkspace = function (ui) {
  "use strict";
  const { get, e, icon, btn, card, hint, empty, opts, q, all, rpc, tell, fail, render, open, go, leave, changed } =
    ui;
  const special = {
    messages: "消息通知",
    settings: "首页与提醒",
    sync: "草稿与同步",
    log: "我的办理记录",
    access: "安装与使用",
  };
  const tabs = { home: "首页", tasks: "待办", scan: "扫一扫", apps: "应用", mine: "我的" };
  const palette = {
    sky: "classes request orders accept supply in history weekly staff",
    gold: "today_menu kitchen issue dispatch out loss fix alarms warnings",
    plum: "assistant progress funds office test exam training monthly regional",
  };
  let feed = null,
    feedScope = "",
    waiting = false,
    error = "",
    filter = "",
    taskFilter = "all",
    group = "",
    messageFilter = "unread",
    currentRows = [];
  let pins = [],
    install = null,
    ready = false,
    reports = new Map(),
    currentDevice = "";
  const seenPopups = new Set();
  const signature = (p) => JSON.stringify([p.company, p.canteen, p.day]);
  const total = (rows) => rows.reduce((sum, x) => sum + (Number(x.count) || 1), 0);
  const appNames = () => ({ ...get().desk.actions, ...get().desk.features });
  const style = (k) => Object.keys(palette).find((x) => palette[x].split(" ").includes(k)) || "leaf";
  const label = (i, t) =>
    `<span class="mw-symbol ${style(i)}">${icon(i)}</span><span${t.length >= 6 ? ' class="long-label"' : ""}>${e(t)}</span>`;
  function tiles(keys, custom = false) {
    const names = appNames();
    return `<div class="mw-grid">${keys
      .filter((k) => names[k])
      .map((k) =>
        btn(
          label(k, names[k]) + (custom ? `<b>${pins.includes(k) ? pins.indexOf(k) + 1 : "+"}</b>` : ""),
          custom ? "ws.pin" : "ws.open",
          "mw-tile " + (custom && pins.includes(k) ? "chosen" : ""),
          k,
        ),
      )
      .join("")}</div>`;
  }
  const section = (title, body, more = "", cls = "") =>
    `<section class="mw-block ${cls}"><div class="mw-cap"><h2>${e(title)}</h2>${more}</div>${body}</section>`;
  const more = (t, act, id = "") => btn(e(t) + icon("next"), "ws." + act, "link", id);
  const accessible = (k) => Object.hasOwn(special, k) || Object.hasOwn(appNames(), k);
  function menus() {
    const categories = [
      [
        "今日工作",
        [
          "reviews",
          "progress",
          "closure",
          "today_menu",
          "nutrition",
          "publication",
          "kitchen",
          "classes",
          "office",
          "staff",
          "regional",
          "assistant",
        ],
      ],
      ["采购与验收", ["request", "supply", "orders", "accept", "food", "forecast"]],
      [
        "库房作业",
        ["inventory", "issue", "dispatch", "count", "return", "in", "out", "loss", "history", "devices"],
      ],
      ["餐食与留样", ["sample", "visit", "mealphoto", "test"]],
      [
        "食安巡查",
        ["daily", "weekly", "monthly", "places", "alarms", "fix", "warnings", "credential", "checks", "training", "exam"],
      ],
      ["财务核对", ["funds"]],
    ];
    const defined = new Set(categories.flatMap(([, ks]) => ks));
    const rest = Object.keys(appNames()).filter((k) => !defined.has(k) && k !== "scan");
    categories.push(["卫生台账", rest]);
    return categories.map(([t, ks]) => [t, ks.filter((k) => appNames()[k])]).filter(([, ks]) => ks.length);
  }
  function intro() {
    const { desk, opt, place } = get(),
      p = desk.personal || {};
    const hour = Number(desk.now.slice(11, 13)),
      greeting = hour < 6 ? "夜深了" : hour < 12 ? "早上好" : hour < 18 ? "下午好" : "晚上好";
    const active = tasks().filter((x) => !x.waiting),
      reviews = active.filter((t) => t.kind === "reviews");
    const main = active.filter(
      (t) => t.kind !== "reviews" && !["warnings", "alarms", "forecast"].includes(t.kind),
    );
    const attention = active.filter((t) => ["warnings", "alarms", "forecast"].includes(t.kind));
    const day = new Date(place.day + "T12:00:00"),
      week = "日一二三四五六"[day.getDay()];
    const name = (opt.label || "").trim();
    const stats = [
      ["待办理", total(main), "todo"],
      ["待审批", reviews.length, "review"],
      ["需关注", total(attention), "alert"],
      ["当日已办", desk.done || 0, "log"],
    ];
    return `<div class="mw-today"><div class="mw-hello"><div><span>${e((p.jobs || opt.roles).join(" · "))}</span><strong>${greeting}${name ? "，" + e(name) : ""}</strong></div>
      <div class="mw-today-date">${day.getMonth() + 1} 月 ${day.getDate()} 日 · 周${week}</div></div><div class="mw-counts">${stats
        .map(([k, n, id]) =>
          btn(`<b>${waiting && !feed && id !== "log" ? "—" : n}</b><span>${k}</span>`, "ws.stat", "", id),
        )
        .join("")}</div></div>`;
  }
  function tasks() {
    const { desk } = get();
    return feed?.rows || desk.tasks || [];
  }
  function messages() {
    const p = get().desk.personal;
    if (!p) return [];
    return tasks()
      .filter((r) => r.event && p.channels[r.channel] && !p.muted.includes(r.channel))
      .map((r) => ({ ...r, seen: p.seen.includes(r.event) }));
  }
  const unread = () => messages().filter((r) => !r.seen).length;
  function status() {
    const { desk, place } = get();
    return (
      (desk.school_only ? hint("本校尚未配置食堂，当前可办理校务。") : "") +
      (desk.regional ? hint("监管视图 · 按授权查看所选学校的食堂数据。") : "") +
      (place.day !== get().opt.today
        ? `<div class="mw-note">业务日期 ${e(place.day)}，审批和效期提醒按当前状态显示。${btn("回到今天", "ws.today", "link")}</div>`
        : "") +
      (error ? `<div class="mw-note warning">${e(error)}${btn("重试", "ws.retry", "link")}</div>` : "") +
      (feed?.incomplete?.length ? hint(feed.incomplete.join("、") + " 暂未完整读取，请刷新后核对。") : "")
    );
  }
  function taskRow(row, i, mode = "task") {
    const { desk } = get();
    const state = row.state || "待处理";
    let info = row.duty
      ? [row.day, row.duty, row.off_service ? "园历未排餐，按值班安排核对" : ""].filter(Boolean).join(" · ")
      : [
          row.group,
          row.key || (!row.info && row.ref ? row.ref : ""),
          row.info || row.detail || "",
          row.day && !row.info?.includes(row.day) ? row.day : "",
        ]
          .filter(Boolean)
          .join(" · ");
    return btn(
      `<span class="mw-symbol ${style(row.kind)}">${icon(row.kind)}</span><span class="mw-row-text"><strong>${e(row.title)}${row.count > 1 ? `<b> ${row.count}</b>` : ""}
      ${mode === "message" && !row.seen ? '<i class="mw-unread"></i>' : ""}</strong><small>${e(info || desk.actions[row.kind] || desk.features?.[row.kind] || "")}</small></span>
      <span class="mw-pill ${row.alert || row.late ? "coral" : row.waiting || row.seen ? "ash" : row.kind === "reviews" ? "gold" : ""}">${e(row.late ? "已逾期" : state)}</span>${icon("next")}`,
      "ws.row",
      "mw-row",
      i,
    );
  }
  function rows(list, mode, blank) {
    currentRows = list;
    return (
      list.map((row, i) => taskRow(row, i, mode)).join("") ||
      (waiting && !feed ? empty("正在核对工作事项…") : empty(blank || "当前没有待办事项"))
    );
  }
  function quick() {
    const { desk } = get(),
      hot = desk.personal?.hot || Object.keys(desk.actions).slice(0, 8);
    return section(
      "常用功能",
      hot.length ? tiles(hot) : empty("当前岗位暂无可用功能"),
      more("全部应用", "tab", "apps"),
    );
  }
  function week() {
    const model = feed?.week;
    if (!model?.nodes?.length) return "";
    const target = model.nodes.find((x) => x.focus) || model.nodes[0];
    const done = model.nodes.filter((x) => x.state === "done").length;
    return section(
      "本周进度 · " + done + "/" + model.nodes.length + " 项完成",
      btn(
        `<div class="mw-track">${model.nodes.map((n, i) => `<span class="${n.state} ${n.focus ? "on" : ""}"><i>${n.state === "done" ? icon("tick") : i + 1}</i></span>`).join("")}</div>
      <span class="mw-focus"><b>${e(target.title)}</b>${e(target.label)}<small>${e(target.group)}</small></span>`,
        "ws.open",
        "mw-path",
        "progress",
      ),
      more("查看流程", "open", "progress"),
    );
  }
  function terminals(){
    const {desk,place}=get();
    if(!desk.terminal?.length) return "";
    const labels={code:"扫码考勤",fixed:"视频考勤",self:"我的签到码",meal:"启动人数核验",patrol:"启动巡检"};
    return section("手机采集",`<div class="mw-terminals">${desk.terminal.map(mode=>`<a href="/mobile_terminal?${e(new URLSearchParams({site:place.canteen,company:place.company,mode}).toString())}">${e(labels[mode])} ${icon("next")}</a>`).join("")}</div>`);
  }
  function home() {
    const { desk, items } = get();
    const list = tasks()
      .filter((r) => !r.waiting)
      .slice(0, 3);
    const todo = section("待我处理", rows(list, "task", "当前事项已处理完毕"), more("全部待办", "tab", "tasks"));
    const focus = desk.personal?.focus,
      blocks = { todo, quick: quick(), progress: week() };
    const order =
      focus === "progress"
        ? ["progress", "quick", "todo"]
        : focus === "quick"
          ? ["quick", "todo", "progress"]
          : ["todo", "quick", "progress"];
    return (
      intro() +
      status() +
      (items.some((x) => x.status !== "草稿")
        ? btn(icon("sync") + "存在待同步或需核对的本机记录" + icon("next"), "ws.open", "mw-note warning", "sync")
        : "") +
      order.map((k) => blocks[k]).join("") + terminals() +
      (desk.features?.assistant
        ? btn(
            icon("assistant") + "作业助手 · 单据识别与工作简报" + icon("next"),
            "ws.open",
            "mw-helper",
            "assistant",
          )
        : "")
    );
  }
  const search = (placeholder) =>
    `<label class="mw-search">${icon("search")}<input type="search" autocomplete="off" placeholder="${e(placeholder)}" aria-label="${e(placeholder)}" value="${e(filter)}" id="ws-search"></label>`;
  const match = (row) => !filter || JSON.stringify(row).toLowerCase().includes(filter.toLowerCase());
  const sub = (values, key, action) =>
    `<div class="mw-scroller">${Object.entries(values)
      .map(([id, t]) => btn(e(t), "ws." + action, id === key ? "on" : "", id))
      .join("")}</div>`;
  function taskList() {
    return rows(
      tasks().filter(
        (r) =>
          match(r) &&
          (taskFilter === "all" ||
            (taskFilter === "waiting"
              ? r.waiting
              : !r.waiting &&
                (taskFilter === "review"
                  ? r.kind === "reviews"
                  : taskFilter === "alert"
                    ? ["warnings", "alarms", "forecast"].includes(r.kind)
                    : !["reviews", "warnings", "alarms", "forecast"].includes(r.kind)))),
      ),
      "task",
      "当前筛选下没有事项",
    );
  }
  function applications() {
    const filtered = menus()
      .filter(([t]) => !group || t === group)
      .map(([t, ks]) => [t, ks.filter((k) => match([t, appNames()[k]]))])
      .filter(([, ks]) => ks.length);
    return filtered.map(([t, ks]) => section(t, tiles(ks))).join("") || empty("未找到匹配的功能");
  }
  function mine() {
    const { opt, desk, items } = get();
    const list = [
      ["log", "我的办理记录", ""],
      ["sync", "草稿与同步", items.length + " 条"],
      ["settings", "首页与提醒", ""],
      ["messages", "消息通知", unread() ? "未读 " + unread() : ""],
      ["access", "安装与使用", ""],
    ];
    return (
      `<section class="mw-id"><span>${e((opt.label || "我").slice(0, 1))}</span><div><h2>${e(opt.label)}</h2>${hint((desk.personal?.jobs || opt.roles).join(" · "))}</div></section>` +
      `<section class="mw-block">${list.map(([id, t, info]) => btn(icon(id) + `<span>${t}</span><small>${e(info)}</small>` + icon("next"), "ws.open", "mw-option", id)).join("")}</section>` +
      `<div class="mw-last">${btn("退出登录", "logout", "link")}</div>`
    );
  }
  function dashboard() {
    const { tab } = get();
    if (tab === "home") return home();
    if (tab === "tasks")
      return (
        status() +
        search("搜索待办、单号或岗位") +
        sub(
          { all: "全部", todo: "待办理", review: "待审批", alert: "需关注", waiting: "等待中" },
          taskFilter,
          "filter",
        ) +
        `<section class="mw-block" id="ws-list">${taskList()}</section>`
      );
    if (tab === "apps")
      return (
        search("搜索应用名称") +
        sub({ "": "全部", ...Object.fromEntries(menus().map(([t]) => [t, t])) }, group, "group") +
        `<div id="ws-list">${applications()}</div>`
      );
    if (tab === "scan") return ui.scan.view();
    return mine();
  }
  function settings() {
    const pref = get().desk.personal;
    const names = appNames();
    return (
      section(
        "首页常用功能",
        `<div id="mw-pins">${pins.map((k, i) => btn(i + 1 + " " + e(names[k]) + " ×", "ws.pin", "mw-tag", k)).join("") || hint("当前使用岗位默认顺序")}</div>` +
          hint("按点选顺序置顶，最多 8 项。空位由岗位常用功能补齐。") +
          menus()
            .map(([t, ks]) => `<details class="mw-fold"><summary>${t}</summary>${tiles(ks, true)}</details>`)
            .join(""),
      ) +
      section(
        "消息类型",
        Object.entries(pref.channels)
          .map(([k, v]) => toggle(v, "channel", !pref.muted.includes(k), k))
          .join("") + hint("关闭后仍可在待办中办理，已读状态仅限当前账号和食堂。"),
      ) +
      section(
        "接收方式",
        toggle("浏览器提醒", "desktop", pref.desktop) +
          hint("页面打开时提醒。设备需允许通知，锁屏上仅显示事项数量。") +
          (pref.ding_available
            ? toggle("钉钉工作通知", "ding", pref.ding) + hint("仅发送登录提示，每日最多一次。")
            : hint("本校暂未启用个人钉钉通知。")),
      ) +
      `<div class="mw-dock">${btn("恢复岗位常用", "ws.reset") + btn("保存设置", "ws.save", "primary")}</div>`
    );
  }
  function toggle(t, id, on, v = "1") {
    return `<label class="mw-switch"><span>${e(t)}</span><input type="checkbox" data-ws-setting="${id}" value="${e(v)}" ${on ? "checked" : ""}></label>`;
  }
  function specialView(k) {
    const { desk, panel, items, queue } = get();
    if (k === "settings") return settings();
    if (k === "messages")
      return (
        status() +
        sub({ unread: "未读 " + unread(), all: "全部提醒" }, messageFilter, "msgfilter") +
        section(
          "当前事项",
          rows(
            messages().filter((r) => messageFilter === "all" || !r.seen),
            "message",
            "没有新的提醒",
          ),
          unread() ? btn("全部已读", "ws.seen", "link") : "",
        )
      );
    if (k === "sync")
      return section(
        "本机暂存 · " + items.length,
        hint(
          queue
            ? "仅此设备和当前账号可读，暂存 72 小时。已确认待同步的作业联网后重试，草稿需手动提交。"
            : "当前浏览器仅支持在线办理。",
        ) + ui.queueRows(),
        btn("立即同步", "ws.sync", "link"),
      );
    if (k === "log")
      return (
        sub({ 1: "当天", 7: "近 7 日", 30: "近 30 日" }, String(panel.period || 7), "period") +
        section(
          "办理记录 · " + panel.total,
          panel.rows
            .map((r) =>
              btn(
                `${icon(r.kind)}<span class="mw-row-text"><strong>${e(r.title)}</strong>
          <small>${e(r.at + " · " + r.ref)}</small></span>${icon("next")}`,
                "ws.log",
                "mw-row",
                String(panel.rows.indexOf(r)),
              ),
            )
            .join("") || empty("所选时间暂无办理记录"),
        ) +
        `<div class="mw-page">${panel.offset ? btn("上一页", "ws.page", "", panel.offset - 30) : ""}${panel.total > panel.offset + 30 ? btn("下一页", "ws.page", "", panel.offset + 30) : ""}</div>`
      );
    if (k === "access")
      return (
        section(
          "添加到手机桌面",
          hint(
            "在手机浏览器打开当前页面，使用浏览器菜单中的「添加到主屏幕」或「安装应用」。iPhone 可从 Safari 分享菜单添加。",
          ) + (install ? btn("安装移动工作台", "ws.install", "primary") : ""),
        ) +
        section(
          "钉钉与微信",
          hint(
            "在钉钉工作台或微信小程序的网页入口中，使用现有童健云账号登录。切换学校后请核对顶部的食堂和业务日期。",
          ) + btn("复制访问地址", "ws.copy"),
        ) +
        section(
          "同步说明",
          hint("网络中断时，已打开的现场表单可保留草稿。审批、复核、日结与处置需在线办理。退出前请核对暂存内容。"),
        )
      );
    return "";
  }
  function reset() {
    filter = "";
    group = "";
    error = "";
    feed = null;
    waiting = false;
    taskFilter = "all";
    messageFilter = "unread";
    pins = [];
    currentRows = [];
    ui.scan.reset();
  }
  function changeTab(id) {
    if (!Object.hasOwn(tabs, id) || !leave()) return;
    ui.scan.reset();
    filter = "";
    group = "";
    if (id !== "tasks") taskFilter = "all";
    go(id);
  }
  function badge() {
    const n = unread();
    return icon("messages") + (n ? `<b>${n > 99 ? "99+" : n}</b>` : "");
  }
  function nav() {
    const { tab } = get();
    return `<nav aria-label="工作台导航">${Object.entries(tabs)
      .map(([id, title]) =>
        btn(
          id === "scan" ? `<i>${icon(id)}</i><span>${title}</span>` : icon(id) + `<span>${title}</span>`,
          "ws.tab",
          id + " " + (tab === id ? "active" : ""),
          id,
        ),
      )
      .join("")}</nav>`;
  }
  async function save(updates) {
    const { desk, place, opt } = get();
    const patch = {
      company: place.company,
      canteen: place.canteen,
      user: opt.user,
      revision: desk.personal.revision,
      ...updates,
    };
    const result = await rpc("preferences.personalize", { data: JSON.stringify(patch) }, true);
    desk.personal = result;
  }
  function settingsValues() {
    return {
      muted: all('[data-ws-setting="channel"]')
        .filter((x) => !x.checked)
        .map((x) => x.value),
      desktop: !!q('[data-ws-setting="desktop"]')?.checked,
      ding: !!q('[data-ws-setting="ding"]')?.checked,
    };
  }
  async function openEvent(event) {
    // Resolve a desk shortcut against a new, permission-checked inbox. Never accept a document ID from the URL.
    const before = get();
    await hydrate(true);
    const state = get();
    if (state.desk !== before.desk || state.tab !== "tasks" || state.kind || state.dirty) return;
    if (error) return tell(error);
    const item = feed?.rows?.find((x) => x.event === event);
    if (!item) return tell("事项已变化，请在最新待办中核对。");
    return rowClick(item, false);
  }
  async function rowClick(r, seen) {
    if (!r || !leave()) return;
    if (seen && r.event && !r.seen) await save({ seen: [r.event] });
    if (r.kind === "sync") return open("sync");
    if (r.kind === "reviews") return open("reviews", r.key, { category: r.category });
    if (r.kind === "alarms") return open("alarms", r.key);
    if (!accessible(r.kind)) return tell("当前岗位没有该业务的办理权限");
    if (r.open_key && ["supply", "funds"].includes(r.kind)) return open(r.kind, r.open_key);
    return open(r.kind, "", {
      rows: ["sample", "fix", "orders", "issue", "loss"].includes(r.kind),
      target: r.ref,
      code: r.code,
      stage: r.stage,
      day:
        ["publication", "closure", "today_menu"].includes(r.kind) && r.day
          ? r.day
          : ["orders", "kitchen"].includes(r.kind) && !r.waiting && r.day && r.day <= get().opt.today
            ? r.day
            : undefined,
    });
  }
  async function click(act, id) {
    const { desk, place, panel } = get();
    if (act === "tab") return changeTab(id);
    if (act === "today") return leave() && ui.today();
    if (act === "retry") return ui.reload();
    if (act === "open") return accessible(id) && leave() && open(id);
    if (act === "stat") {
      if (id === "log") return open(id);
      taskFilter = id;
      return changeTab("tasks");
    }
    if (act === "row") return rowClick(currentRows[+id], get().kind === "messages");
    if (act === "filter" || act === "group" || act === "msgfilter") {
      if (act === "filter") taskFilter = id;
      if (act === "group") group = id;
      if (act === "msgfilter") messageFilter = id;
      render();
      return;
    }
    if (act === "period" || act === "page")
      return open("log", "", { period: act === "period" ? +id : panel.period, offset: act === "page" ? +id : 0 });
    if (act === "log") {
      const r = panel.rows[+id];
      return open(r.kind, "", { rows: true, target: r.ref, day: r.day });
    }
    if (act === "seen") {
      await save({
        seen: messages()
          .filter((r) => !r.seen)
          .slice(0, 240)
          .map((x) => x.event),
      });
      render();
      return;
    }
    if (act === "pin" || act === "reset") {
      if (act === "reset") pins = [];
      else if (pins.includes(id)) pins = pins.filter((k) => k !== id);
      else if (pins.length < 8) pins.push(id);
      else fail("首页最多置顶 8 项，请先移除一项。");
      changed(true);
      const target = q("#mw-pins");
      target.innerHTML =
        pins.map((k, i) => btn(i + 1 + " " + e(appNames()[k]) + " ×", "ws.pin", "mw-tag", k)).join("") ||
        hint("当前使用岗位默认顺序");
      all(".mw-tile[data-do='ws.pin']").forEach((x) => {
        const i = pins.indexOf(x.dataset.id);
        x.classList.toggle("chosen", i !== -1);
        x.querySelector("b").textContent = i < 0 ? "+" : String(i + 1);
      });
      return;
    }
    if (act === "save") {
      const choices = settingsValues();
      if (choices.desktop && (!window.Notification || (await Notification.requestPermission()) !== "granted"))
        fail("浏览器未允许通知，请关闭浏览器提醒或调整授权后重试。");
      await save({ ...choices, shortcuts: pins });
      changed(false);
      tell("首页与提醒设置已保存");
      return open("");
    }
    if (act === "sync") {
      await ui.flush();
      await open("sync");
      tell("已核对本机暂存记录");
      return;
    }
    if (act === "install" && install) {
      await install.prompt();
      install = null;
      render();
      return;
    }
    if (act === "copy") {
      if (!navigator.clipboard?.writeText) fail("请通过浏览器菜单复制页面地址");
      await navigator.clipboard.writeText(
        location.origin +
          "/mobile_work?" +
          new URLSearchParams({ company: place.company, canteen: place.canteen }),
      );
      tell("访问地址已复制");
    }
  }
  function input(t) {
    if (t.id === "ws-search") {
      filter = t.value.trim();
      q("#ws-list").innerHTML = get().tab === "apps" ? applications() : taskList();
    }
    if (t.dataset.wsSetting) changed(true);
  }
  function notify() {
    const { desk, opt } = get(),
      p = desk.personal;
    const fresh = messages().filter((t) => !t.seen && !seenPopups.has(t.event));
    if (ready && fresh.length && p?.desktop && window.Notification?.permission === "granted") {
      const options = {
        body: "有 " + fresh.length + " 条新的工作事项，请登录查看。",
        tag: "tjy-" + opt.user.slice(0, 10),
      };
      try {
        new Notification("童健云 · 移动工作台", options);
      } catch {
        navigator.serviceWorker
          ?.getRegistration("/mobile_work")
          .then((sw) => sw?.showNotification("童健云 · 移动工作台", options))
          .catch(() => {});
      }
    }
    fresh.forEach((t) => seenPopups.add(t.event));
    ready = true;
  }
  async function hydrate(refresh = false) {
    const { desk, place } = get();
    if (!desk.features || !desk.personal) return;
    let scope = signature(place);
    if (scope !== feedScope) {
      feedScope = scope;
      reset();
      ready = false;
    }
    if (!refresh && feed) return;
    waiting = true;
    try {
      const value = await rpc("workbench.feed", place);
      if (get().desk !== desk) return;
      feed = value;
      error = "";
      notify();
    } catch (err) {
      if (get().desk !== desk) return;
      error = "部分事项暂未更新，请联网重试。";
    } finally {
      waiting = false;
      const state = get();
      if (
        desk === state.desk &&
        !state.dirty &&
        !q("#ws-search:focus") &&
        ((!state.kind && ["home", "tasks"].includes(state.tab)) || state.kind === "messages")
      )
        render();
    }
  }
  function initPage(k) {
    const { desk } = get();
    if (k === "settings" && desk.personal) {
      pins = [...desk.personal.pins];
    }
  }
  function report(uploaded = false) {
    const { place, items, queue, opt } = get();
    if (!place.company || !queue || !opt || !navigator.onLine) return;
    try {
      if (!currentDevice) {
        currentDevice = localStorage.getItem("tjy.mw.device") || crypto.randomUUID();
        localStorage.setItem("tjy.mw.device", currentDevice);
      }
    } catch {
      return;
    }
    const counts = { pending: 0, drafts: 0, uncertain: 0 };
    for (const row of items)
      if (row.data.company === place.company && row.data.canteen === place.canteen)
        counts[row.status === "草稿" ? "drafts" : row.status === "待同步" ? "pending" : "uncertain"]++;
    const k = JSON.stringify([opt.user, place.company, place.canteen]),
      prev = reports.get(k),
      now = Date.now(),
      value = JSON.stringify(counts);
    if (!uploaded && prev?.value === value && now - prev.at < 600000) return;
    reports.set(k, { value, at: now });
    rpc(
      "preferences.report_sync",
      {
        data: JSON.stringify({
          company: place.company,
          canteen: place.canteen,
          user: opt.user,
          device: currentDevice,
          ...counts,
          uploaded,
        }),
      },
      true,
    ).catch(() => reports.delete(k));
  }
  window.addEventListener("beforeinstallprompt", (ev) => {
    ev.preventDefault();
    install = ev;
  });
  return {
    tabs,
    nav,
    style,
    badge,
    dashboard,
    click,
    input,
    hydrate,
    special,
    specialView,
    initPage,
    report,
    section,
    rows,
    tiles,
    more,
    reset,
    openEvent,
    rowClick,
    sub,
    accessible,
  };
};
