// Dedicated display page. No media or device tokens in browser storage.
(() => {
  "use strict";
  async function connect(slot, stream) {
    const { video, control } = slot;
    if (stream.mode !== "whep") {
      if (stream.mode === "hls" && !video.canPlayType("application/vnd.apple.mpegurl")) throw Error("hls");
      video.src = stream.url;
      return video.play();
    }
    const pc = (slot.peer = new RTCPeerConnection());
    pc.addTransceiver("video", { direction: "recvonly" });
    pc.ontrack = (e) => {
      if (!control.signal.aborted) {
        video.srcObject = new MediaStream([e.track]);
        video.play().catch(slot.fail);
      }
    };
    pc.onconnectionstatechange = () => {
      if (pc.connectionState === "failed") slot.fail();
    };
    await pc.setLocalDescription(await pc.createOffer());
    if (pc.iceGatheringState !== "complete")
      await new Promise((resolve) => {
        const timer = setTimeout(resolve, 3500);
        pc.onicegatheringstatechange = () => {
          if (pc.iceGatheringState === "complete") {
            clearTimeout(timer);
            resolve();
          }
        };
      });
    if (control.signal.aborted) return;
    const response = await fetch(stream.url, {
      method: "POST",
      credentials: "omit",
      referrerPolicy: "no-referrer",
      redirect: "error",
      headers: { "Content-Type": "application/sdp" },
      body: pc.localDescription.sdp,
      signal: control.signal,
    });
    if (!response.ok) throw Error("whep");
    const location = response.headers.get("Location");
    if (location) {
      const resource = new URL(location, stream.url);
      if (resource.origin === new URL(stream.url).origin && resource.pathname.startsWith("/live/"))
        slot.resource = resource.href;
    }
    await pc.setRemoteDescription({ type: "answer", sdp: await response.text() });
  }

  const route = "canteen-cockpit",
    base = "tongjianyun.tongjianyun_cockpit.";
  const tabs = {
    home: "驾驶舱总览",
    teams: "组织机构",
    notices: "食安公示",
    records: "智慧台账",
    trace: "食材溯源",
    meals: "带量营养",
    alerts: "AI 抓拍",
    environment: "厨房环境",
    devices: "设备点位",
  };
  const esc = (v) =>
    String(v ?? "").replace(
      /[&<>"']/g,
      (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
    );
  const num = (v, n = 2) =>
    v == null || v === "" ? "—" : Number(v).toLocaleString("zh-CN", { maximumFractionDigits: n });
  const option = (k, v = k, chosen = false) =>
    `<option value="${esc(k)}" ${chosen ? "selected" : ""}>${esc(v)}</option>`;
  const opts = (rows, v) => rows.map((x) => option(x, x, x === v)).join("");
  const button = (a, t, k = "", cls = "") =>
    `<button type="button" class="${cls}" data-act="${a}" data-k="${esc(k)}">${esc(t)}</button>`;
  const empty = (t) => `<div class="ck-empty">${esc(t || "所选范围暂无记录")}</div>`;
  const tone = (s) =>
    /报警|告警|异常|退回|离线/.test(s)
      ? "red"
      : /待|逾期/.test(s)
      ? "gold"
      : /未|停用|撤下/.test(s)
      ? "muted"
      : "";
  const badge = (s) => `<span class="ck-badge ${tone(s)}">${esc(s)}</span>`;
  const nutrients = {
    energy: "能量 kcal",
    protein: "蛋白质 g",
    fat: "脂肪 g",
    carbohydrate: "碳水 g",
    calcium: "钙 mg",
    iron: "铁 mg",
    vitamin_c: "维 C mg",
  };
  const display = {
    title: "名称",
    kind: "类别",
    day: "日期",
    time: "时间",
    person: "人员",
    slot: "餐次",
    state: "状态",
    note: "详情",
    unit: "单位 / 位置",
    job: "职务",
    mode: "管理模式",
    level: "包保等级",
    phone: "电话",
    amount: "金额",
    waste: "剩余 kg",
    end: "截止日期",
    destroyer: "销毁人",
    destroyed: "销毁时间",
    weight: "留样量 g",
    id: "来源编号",
    people: "计划人数",
    method: "烹饪方式",
    basis: "计价依据",
    ingredients: "原料生重 / 份",
    price: "每份成本",
    supplier: "供应商",
    qty: "数量",
    expected: "需求日",
    reference: "关联单据",
    group: "分类",
    device: "设备编号",
    zone: "功能区",
    at: "采集时间",
    value: "最近读数",
    max: "上限",
    min: "下限",
    wet: "湿度上限",
    threshold: "告警阈值",
    confidence: "置信度",
    camera: "摄像头编号",
    grams: "柜内留样 g",
    temperature: "温度 ℃",
    kg: "称重 kg",
    event: "设备事件",
    source: "关联来源",
    ratio: "剩余率 %",
    supplied: "供餐 kg",
    actual: "确认人次",
  };
  const addDay = (d, i) => new Date(Date.parse(d + "T00:00:00Z") + i * 86400000).toISOString().slice(0, 10);
  const api = async (name, args = {}) =>
    (await frappe.call({ method: base + name, args, type: "POST", freeze: false })).message;
  const dataURL = (file) =>
    new Promise((resolve, reject) => {
      if (file.size > 8388608) return reject(Error("附件请控制在 8 MB 内"));
      const r = new FileReader();
      r.onload = () => resolve(r.result.split(",")[1]);
      r.onerror = reject;
      r.readAsDataURL(file);
    });
  function nutrientTotals(rows) {
    return Object.fromEntries(
      Object.keys(nutrients).map((k) => [
        k,
        rows.length && rows.every((r) => r.metrics[k]?.value != null)
          ? rows.reduce((s, r) => s + Number(r.metrics[k].value), 0)
          : null,
      ])
    );
  }
  function metric(row, k) {
    const v = row.metrics?.[k];
    return num(v?.value) + (v?.estimated ? " 估" : "");
  }
  function table(rows, columns, action = "detail") {
    if (!rows?.length) return empty();
    return `<div class="ck-scroll"><table><thead><tr>${columns
      .map((k) => `<th>${display[k] || nutrients[k] || esc(k)}</th>`)
      .join("")}${action ? "<th>操作</th>" : ""}</tr></thead><tbody>${rows
      .map(
        (r, i) =>
          `<tr>${columns
            .map((k) => {
              const v =
                k in nutrients
                  ? metric(r, k)
                  : ["qty", "amount", "price"].includes(k)
                  ? num(r[k], 4)
                  : r[k] ?? "—";
              return `<td title="${esc(v)}">${k === "state" ? badge(v) : esc(v)}</td>`;
            })
            .join("")}${action ? `<td>${button(action, "查看 ›", i, "link")}</td>` : ""}</tr>`
      )
      .join("")}</tbody></table></div>`;
  }
  function stats(items) {
    return `<section class="ck-stats">${items
      .map(
        ([label, value, unit, link, sub]) =>
          `<button type="button" ${link ? `data-act="tab" data-k="${link}"` : "disabled"}><span>${esc(
            label
          )}</span><strong>${esc(value)} <small>${esc(unit)}</small></strong>${
            sub ? `<small title="${esc(sub)}">${esc(sub)}</small>` : ""
          }</button>`
      )
      .join("")}</section>`;
  }
  const panel = (title, content, tab = "", extra = "") =>
    `<section class="ck-panel"><header><b>${esc(title)}</b>${extra}${
      tab ? button("tab", "更多 ›", tab, "link") : ""
    }</header>${content}</section>`;
  frappe.pages[route].on_page_load = (wrapper) => {
    const page = frappe.ui.make_app_page({ parent: wrapper, title: "智慧食堂驾驶舱", single_column: true });
    const root = document.createElement("div");
    root.className = "tjy-ck";
    page.main.empty().append(root);
    const $ = (sel) => root.querySelector(sel),
      all = (sel) => [...root.querySelectorAll(sel)];
    let config,
      site,
      tab = "home",
      data,
      rows = [],
      ticket = 0,
      visible = false,
      timer,
      debounce,
      scene,
      player = [],
      filters = {},
      standard = "",
      vendor = "",
      serial = 0,
      revision = "",
      startDay,
      simulation;
    const rights = (k) => site?.rights.includes(k);
    const allowed = (k) =>
      ({
        records: rights("ledgers"),
        trace: rights("vendors") || rights("orders") || rights("receipts"),
        meals: rights("meal_cost"),
        alerts: rights("video") || rights("alarms"),
      }[k] ?? true);
    function stop() {
      player.forEach((s) => {
        clearTimeout(s.timer);
        s.control.abort();
        s.peer?.close();
        s.video.pause();
        s.video.removeAttribute("src");
        s.video.srcObject = null;
        if (s.resource)
          fetch(s.resource, { method: "DELETE", credentials: "omit", redirect: "error" }).catch(() => {});
      });
      player = [];
    }
    function clear() {
      snapshots.disconnect();
      stop();
      scene?.dispose();
      scene = null;
      serial++;
      revision = "";
    }
    function notify(msg) {
      const el = $(".ck-msg");
      if (el) {
        el.hidden = false;
        el.textContent = msg;
        setTimeout(() => {
          if (el.textContent === msg) el.hidden = true;
        }, 4800);
      }
    }
    function close() {
      $(".ck-layer")?.remove();
    }
    function drawer(title, content, wide = false) {
      close();
      root.insertAdjacentHTML(
        "beforeend",
        `<div class="ck-layer"><aside role="dialog" aria-label="${esc(title)}" class="${
          wide ? "wide" : ""
        }"><header><b>${esc(title)}</b>${button(
          "close",
          "×"
        )}</header><div class="ck-detail">${content}</div></aside></div>`
      );
    }
    const details = (r) =>
      `<dl>${Object.entries({ ...display, ...nutrients })
        .filter(([k]) => (r[k] != null && r[k] !== "") || r.metrics?.[k])
        .map(
          ([k, label]) =>
            `<dt>${k === "amount" && r.kind === "反食品浪费登记" ? "实际供餐 kg" : label}</dt><dd>${esc(
              k in nutrients ? metric(r, k) : r[k]
            )}</dd>`
        )
        .join("")}${Object.entries(r.attributes || {})
        .map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`)
        .join("")}</dl>`;
    function toolbar() {
      const period = ["records", "trace", "environment", "alerts", "notices", "devices"].includes(tab);
      const date = tab !== "teams";
      const add = rights("register") && ["teams", "notices", "records"].includes(tab);
      return `<div class="ck-tools"><select name="site" aria-label="学校与食堂">${config.sites
        .map((s) => option(s.id, s.company + " · " + s.title, s.id === site.id))
        .join("")}</select>
            ${period ? `<input name="start" type="date" aria-label="开始日期" value="${filters.start}"> 至` : ""}
            ${date ? `<input name="end" type="date" aria-label="统计日期" value="${filters.end}">` : ""}
            ${period ? button("today", "今天") + button("three", "近三天") : ""}
            ${
              ["home", "meals", "records", "notices", "environment", "devices"].includes(tab)
                ? `<select name="slot" aria-label="餐次">${
                    option("", "全部餐次") + opts(["早餐", "早点", "午餐", "午点", "晚餐", "晚点"], filters.slot)
                  }</select>`
                : ""
            }
            ${
              ["records", "environment"].includes(tab)
                ? `<select name="kind" aria-label="分类">${
                    option("", "全部类别") + opts(tab === "records" ? config.ledgers : config.env, filters.kind)
                  }</select>`
                : ""
            }
            ${
              ["records", "trace", "teams", "notices", "environment", "devices"].includes(tab)
                ? `<input name="person" placeholder="人员" value="${esc(filters.person)}">`
                : ""
            }
            ${
              ["records", "trace", "meals", "environment", "alerts", "teams", "notices", "devices"].includes(tab)
                ? `<input name="search" placeholder="名称或关键词" value="${esc(filters.search)}">${button(
                    "refresh",
                    "查询"
                  )}`
                : ""
            }
            ${
              tab === "meals"
                ? `<select name="standard">${
                    option("", "自动匹配分龄参考") +
                    option("none", "仅计算营养成分", standard === "none") +
                    opts(Object.keys(config.standards), standard)
                  }</select>`
                : ""
            }
            <i></i>${rights("manage") && ["home", "devices"].includes(tab) ? button("simulate", "设备模拟") : ""}${
        add ? button("new", tab === "notices" ? "＋ 上传公示" : "＋ 新增登记", "", "primary") : ""
      }
            ${rights("ledger_export") ? button("export", tab === "records" ? "导出台账" : "导出") : ""}
            ${
              tab === "devices" && rights("manage")
                ? button("model", "上传 GLB") +
                  button("camera", "添加摄像头") +
                  button("device", "＋ 添加设备", "", "primary")
                : ""
            }
            ${
              tab === "notices"
                ? (rights("register") ? button("suggestions", "从业务记录带入") : "") +
                  button("public", "家长公示页")
                : ""
            }
            ${
              tab === "alerts" && rights("video_live")
                ? button("play", "多路调阅") + button("stop", "停止播放")
                : ""
            }
            </div>`;
    }
    function frame() {
      clear();
      root.innerHTML = `<div class="ck-top"><div class="ck-brand"><svg viewBox="0 0 36 36" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 2 32 10v16L18 34 4 26V10Z M4 10l14 8 14-8M18 18v16M10 22V14M25 22V14"/></svg>智慧食堂驾驶舱</div>
            <nav>${Object.keys(tabs)
              .filter(allowed)
              .map((k) => button("tab", tabs[k], k, k === tab ? "on" : ""))
              .join("")}</nav>
            <div class="ck-control"><small class="ck-stamp"></small>${button("refresh", "刷新")}${button(
        "full",
        "全屏"
      )}</div></div>
            ${toolbar()}<main>${empty("正在同步…")}</main><div class="ck-msg" role="status" hidden></div>`;
    }
    function formValues() {
      for (const el of all(".ck-tools [name]"))
        if (!["site", "standard"].includes(el.name)) filters[el.name] = el.value;
      if (!$(".ck-tools [name=start]")) filters.start = filters.end;
    }
    function go(k) {
      if (allowed(k)) frappe.set_route(route, ...(k === "home" ? [] : [k]));
    }
    function init() {
      if (!visible || !site) return;
      tab = frappe.get_route()[1] || "home";
      if (!tabs[tab] || !allowed(tab)) tab = "home";
      vendor = "";
      standard = "";
      filters = { start: filters.end || config.today, end: filters.end || config.today };
      frame();
      load();
    }
    async function simulate() {
      if (!rights("manage") || simulation) return;
      const request = ++ticket;
      clearTimeout(timer);
      clearTimeout(debounce);
      debounce = null;
      clear();
      simulation = () => {};
      root.innerHTML = empty("正在加载本地模拟环境…");
      try {
        if (!window.TjyCockpitSimulator)
          await frappe.require("/assets/tongjianyun/js/cockpit-simulator.js?v=20261221.js");
        if (!window.Tjy3D) await frappe.require("/assets/tongjianyun/js/cockpit-three.min.js");
        if (!window.TjyKitchen) await frappe.require("/assets/tongjianyun/js/cockpit-scene.js?v=20261221.js");
        if (request !== ticket || !visible) return;
        const host = document.createElement("div");
        host.className = "ck-simulator";
        root.replaceChildren(host);
        simulation = window.TjyCockpitSimulator.mount(host, config.zones, open);
      } catch {
        if (request === ticket) {
          await open();
          notify("模拟资源未加载，请刷新后重试");
        }
      }
    }
    async function open() {
      simulation?.();
      simulation = null;
      visible = true;
      const id = ++ticket;
      clearTimeout(timer);
      clear();
      root.innerHTML = empty("正在核对食堂权限…");
      try {
        const next = await api("api.options");
        if (id !== ticket || !visible) return;
        config = next;
        startDay = config.today;
        site = config.sites.find((s) => s.id === site?.id) || config.sites[0];
        if (!site) {
          root.innerHTML = empty("暂无授权食堂，请核对学校及驾驶舱授权。");
          return;
        }
        init();
      } catch {
        if (id === ticket) root.innerHTML = empty("无法读取授权，请刷新后重试。");
      }
    }
    async function load(quiet = false) {
      if (!visible || !site || simulation) return;
      clearTimeout(timer);
      if (quiet && ($(".ck-layer") || root.querySelector(".ck-tools :focus"))) {
        timer = setTimeout(() => load(true), 10000);
        return;
      }
      if (!quiet) formValues();
      const id = ++ticket;
      try {
        const next = await api("api.dashboard", {
          site: site.id,
          view: tab,
          filters: JSON.stringify({ ...filters, supplier: vendor }),
        });
        if (!visible || id !== ticket) return;
        if (next.rights.join() != site.rights.join()) {
          await open();
          return;
        }
        data = next;
        $(".ck-stamp").textContent = "同步 " + data.checked;
        if (startDay !== data.checked.slice(0, 10) && filters.end === startDay) {
          filters = {};
          return open();
        }
        const main = $("main");
        const old = all(".ck-scroll").map((x) => [x.scrollLeft, x.scrollTop]);
        const oldMedia = $(".ck-media"),
          oldMap = $(".ck-map");
        const sig = JSON.stringify([
          data.model,
          data.devices?.map((d) => [d.id, d.version, d.state]),
          data.cameras,
        ]);
        const reuse = quiet && sig === revision;
        if (!reuse) {
          clear();
          revision = sig;
        }
        if (tab === "meals") {
          const picker = $("[name=standard]");
          if (data.reference?.preschool && standard !== "none") standard = "";
          for (const opt of picker.options)
            opt.disabled = !!(opt.value && opt.value !== "none" && data.reference?.preschool);
          picker.value = standard;
        }
        rows = data.rows || [];
        main.innerHTML = tab === "home" ? home() : secondary();
        if (quiet)
          all(".ck-scroll").forEach((x, i) => {
            if (old[i]) x.scrollTo(...old[i]);
          });
        if (reuse && oldMedia && $(".ck-media")) $(".ck-media").replaceWith(oldMedia);
        if (reuse && oldMap && $(".ck-map")) $(".ck-map").replaceWith(oldMap);
        else if ($(".ck-map")) drawMap();
        if (tab === "records")
          $("[name=kind]").innerHTML = option("", "全部类别") + opts(data.kinds, filters.kind);
        if (!reuse && tab === "home" && data.configured && data.cameras.length && rights("video_live")) play();
        pictures();
      } catch (e) {
        if (id === ticket) {
          clear();
          close();
          $("main").innerHTML = empty("本次同步未完成，请核对权限、日期或连接后刷新。");
          console.error(e);
        }
      } finally {
        if (visible && id === ticket) timer = setTimeout(() => load(true), tab === "home" ? 30000 : 60000);
      }
    }

    const rowsFor = (r, cols) => table(r, cols, null);
    function media() {
      if (!rights("video")) return empty("需开通视频目录权限");
      return `<div class="ck-media">${
        data.cameras.length
          ? data.cameras
              .slice(0, tab === "home" ? 4 : 16)
              .map(
                (p) =>
                  `<div data-id="${esc(p.id)}"><video muted autoplay playsinline controls></video><span>${esc(
                    p.label
                  )}</span><small>${
                    !data.configured ? "网关未接入" : p.state === "offline" ? "离线" : "等待调阅"
                  }</small></div>`
              )
              .join("")
          : empty("未接入摄像头")
      }</div>`;
    }
    async function play() {
      stop();
      const nodes = all(".ck-media [data-id]");
      if (!nodes.length || !data.configured) return notify("请先配置视频网关和摄像头");
      const selected = data.cameras.slice(0, nodes.length).map(({ id, version }) => ({ id, version }));
      const current = player;
      const start = Date.now();
      const list = await api("devices.stream", { site: site.id, items: JSON.stringify(selected) }).catch(() => []);
      if (current !== player) return;
      nodes.forEach((node) => {
        const video = node.querySelector("video"),
          tip = node.querySelector("small");
        const stream = list.find((x) => x.id === node.dataset.id);
        if (!stream?.url) {
          tip.textContent = "未取得视频";
          return;
        }
        const slot = { video, control: new AbortController() };
        current.push(slot);
        function halt(caption) {
          clearTimeout(slot.timer);
          slot.control.abort();
          slot.peer?.close();
          video.removeAttribute("src");
          video.srcObject = null;
          tip.hidden = false;
          tip.textContent = caption;
        }
        slot.fail = () => halt("播放失败 · 检查通道或格式");
        const ttl = stream.ttl * 1000 - (Date.now() - start);
        if (ttl <= 0) {
          halt("已到期 · 点击调阅");
          return;
        }
        slot.timer = setTimeout(() => {
          halt("已到期 · 点击调阅");
          if (tab === "home" && current === player && visible && !document.hidden) play();
        }, ttl);
        video.onerror = slot.fail;
        video.onplaying = () => {
          tip.hidden = true;
        };
        connect(slot, stream).catch(slot.fail);
      });
    }
    const snapshots = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        const img = entry.target;
        if (!entry.isIntersecting || !img.isConnected) continue;
        snapshots.unobserve(img);
        const key = img.dataset.alarm;
        api("devices.snapshot", { site: site.id, key })
          .then((src) => {
            if (img.isConnected) img.src = "data:image/jpeg;base64," + src;
          })
          .catch(() => {
            img.alt = "抓拍不可用";
          });
      }
    });
    function pictures() {
      snapshots.disconnect();
      for (const img of all("img[data-alarm]:not([src])")) snapshots.observe(img);
    }
    function alertCards() {
      const list = data.alarms.filter(
        (a) => !filters.search || [a.title, a.unit, a.id].join(" ").includes(filters.search)
      );
      return `<div class="ck-alerts">${
        list.length
          ? list
              .slice(0, tab === "home" ? 3 : list.length)
              .map(
                (r) =>
                  `<button data-act="alarm" data-k="${esc(r.id)}">${
                    r.image ? `<img alt="抓拍" data-alarm="${esc(r.id)}">` : ""
                  }<span>${esc(r.title)}<small>${esc(r.time + " · " + r.unit)}</small></span>${badge(
                    r.state
                  )}</button>`
              )
              .join("")
          : empty(rights("alarms") ? "暂无告警记录" : "需开通告警查看权限")
      }</div>`;
    }
    function env() {
      return `<section class="ck-env">${config.env
        .map((k, i) => {
          const p = data.devices
            .filter((p) => p.kind === k && p.enabled)
            .sort(
              (a, b) =>
                Number(b.state === "告警") - Number(a.state === "告警") || Number(b.online) - Number(a.online)
            );
          const d = p[0];
          return `<button data-act="env" data-k="${esc(k)}"><span>${k} ${
            p.length > 1 ? "× " + p.length : ""
          }${badge(d?.state || "未接入")}</span><strong>${esc(d?.online ? d.value : "—")}</strong><small>${esc(
            d ? (i === 3 ? "阈值 " + d.max + " %LEL · " : "") + d.title + " " + (d.at || "") : "等待设备绑定"
          )}</small></button>`;
        })
        .join("")}</section>`;
    }
    function nutritionCard(list) {
      const totals = nutrientTotals(list),
        keys = Object.keys(nutrients).slice(0, 5);
      return `<div class="ck-pyramid">${keys
        .map(
          (k, i) =>
            `<div><i style="width:${18 + i * 20}%;background:${
              ["#ffb966", "#f3df78", "#16d6c1", "#29affd", "#416beb"][i]
            }"></i><span>${nutrients[k]}</span><b>${num(totals[k], 1)}</b></div>`
        )
        .join("")}</div>`;
    }
    function mapPanel() {
      return panel(
        "食堂三维全景",
        `<div class="ck-map"></div><div class="ck-legend">● 在线　<span>● 告警</span>　<em>● 离线 / 未接入</em>　拖动旋转 · 滚轮缩放</div>`,
        "devices",
        `<small>${data.model ? "现场模型" : "示意布局"}</small>${button("reset", "复位", "", "link")}`
      );
    }
    function pins() {
      const unbound = data.cameras.filter((p) => !data.devices.some((d) => d.camera === p.id));
      return data.devices
        .filter((p) => p.enabled)
        .concat(
          unbound.map((p, i) => {
            const index = config.zones.indexOf(p.zone),
              j = index < 0 ? i % 9 : index;
            return {
              ...p,
              title: p.label,
              kind: "摄像头",
              x: 16 + (j % 3) * 33,
              z: 15 + Math.floor(j / 3) * 33,
              online: p.state === "online",
              state: { online: "在线", offline: "离线", unbound: "未接入" }[p.state] || "未知",
            };
          })
        )
        .map((p) => ({ ...p, color: p.state === "告警" ? "#ff7045" : p.online ? "#31f4bd" : "#97a9be" }));
    }
    async function drawMap() {
      const host = $(".ck-map"),
        id = ++serial,
        points = pins();
      try {
        if (!window.Tjy3D) await frappe.require("/assets/tongjianyun/js/cockpit-three.min.js");
        if (!window.TjyKitchen) await frappe.require("/assets/tongjianyun/js/cockpit-scene.js?v=20261221.js");
        if (!host.isConnected || id !== serial) return;
        const modelKey = data.model,
          school = site.id;
        const rendered = await window.TjyKitchen(
          host,
          config.zones,
          points,
          modelKey ? () => api("registry.attachment", { site: school, key: modelKey }) : null,
          inspectPoint
        );
        if (id !== serial) rendered.dispose();
        else scene = rendered;
      } catch {
        host.innerHTML = `<div class="ck-floor">${config.zones
          .map(
            (z) =>
              `<div>${esc(z)}${points
                .filter((p) => p.zone === z)
                .map((p) => button("point", p.title, p.id))
                .join("")}</div>`
          )
          .join("")}</div><small>当前浏览器无法显示 WebGL，已切换平面图</small>`;
      }
    }
    function inspectPoint(p) {
      p = pins().find((d) => d.id === p?.id);
      if (p)
        drawer(
          p.title,
          details(p) +
            button(
              "tab",
              p.camera || p.kind === "摄像头" ? "查看视频" : "查看监测",
              p.camera || p.kind === "摄像头"
                ? "alerts"
                : p.kind === "智能电子秤"
                ? "trace"
                : p.kind === "智能留样柜"
                ? "records"
                : "environment"
            )
        );
    }
    function home() {
      const m = data.menus,
        t = data.trace,
        enabled = data.devices.filter((p) => p.enabled),
        n = enabled.filter((p) => p.online).length + data.cameras.filter((c) => c.state === "online").length;
      const cards = stats([
        [
          m?.served != null ? "园外供餐" : "实际就餐",
          num(m?.served ?? m?.actual),
          m?.served != null ? "份" : filters.slot ? "人" : "人次",
          allowed("meals") ? "meals" : null,
          m?.issues?.length
            ? "部分食谱待核对"
            : m?.confirmed?.some((r) => r.state === "逐餐确认")
            ? "含逐餐确认 · 待日结"
            : m?.served != null
            ? "已接收并供餐"
            : m?.actual != null
            ? "已确认日结"
            : "待确认餐次",
        ],
        [
          "膳食收入",
          num(data.income),
          data.currency,
          null,
          rights("funds") ? data.incomeNote || "全校 · 已入账" : "无查看权限",
        ],
        [
          "膳食支出",
          num(data.expense),
          data.currency,
          null,
          rights("expenses") ? data.expenseNote || "全校 · 已入账" : "无查看权限",
        ],
        ["供应品类", num(t.categories), "类", allowed("trace") ? "trace" : null, "按采购物料组"],
        ["在线设备", n, "/ " + (enabled.length + data.cameras.length), "devices", "含视频通道"],
        [
          "AI 抓拍",
          rights("alarms") ? data.alarms.length : "—",
          "次",
          allowed("alerts") ? "alerts" : null,
          "按抓拍时间",
        ],
      ]);
      const checks = `<div class="ck-rings">${
        data.checks
          .map(
            (x) =>
              `<div><i style="--pct:${x.rate || 0}%"><span>${x.rate == null ? "—" : x.rate + "%"}</span></i>${
                x.kind
              }<small>${x.done} / ${x.due} 期</small></div>`
          )
          .join("") || empty("需开通台账权限")
      }</div>`;
      return (
        cards +
        `<div class="ck-grid">
                <div class="ck-stack">${panel(
                  "食材采购溯源",
                  rowsFor(t.rows, ["title", "qty", "unit", "time"]),
                  "trace"
                )}
                ${panel(
                  "带量营养 · 每人",
                  m ? nutritionCard(m.rows) : empty("需开通食谱权限"),
                  "meals",
                  m?.issues?.length
                    ? "<small>数据待核对</small>"
                    : m?.rows.some((r) => Object.values(r.metrics).some((n) => n.estimated))
                    ? "<small>含估算</small>"
                    : ""
                )}
                ${panel("智能留样", rowsFor(data.samples, ["title", "slot", "note", "time"]), "records")}</div>
                <div class="ck-center">${mapPanel()}</div>
                <div class="ck-stack right">${panel(
                  "明厨亮灶",
                  media(),
                  "alerts",
                  rights("video_live") ? button("play", "调阅", "", "link") : ""
                )}
                ${panel("AI 抓拍告警", alertCards(), "alerts")}
                ${panel("本月管控进度", checks, "records")}</div>
            </div>` +
        env()
      );
    }
    function secondary() {
      const d = data;
      if (tab === "teams") {
        const n = (fn) => new Set(rows.filter(fn).map((r) => r.person + "|" + r.phone)).size;
        return (
          stats([
            ["已组建机构", new Set(rows.map((r) => r.kind)).size, "/ 5"],
            ["校园管理人员", n((r) => config.jobs.slice(0, 7).includes(r.job)), "人"],
            ["家长代表", n((r) => r.job === "家长代表"), "人"],
            ["学生代表", n((r) => r.job === "学生代表"), "人"],
          ]) +
          `<section class="ck-teams">${config.groups
            .map((k) =>
              panel(
                k,
                `<div class="ck-list">${
                  rows
                    .filter((r) => r.kind === k)
                    .map((r) => button("detail", r.person + " · " + r.job + "　" + r.mode, rows.indexOf(r)))
                    .join("") || empty("暂无成员")
                }</div>`,
                "",
                rights("register") ? button("new", "添加", k, "link") : ""
              )
            )
            .join("")}</section>`
        );
      }
      if (tab === "notices") {
        return (
          stats([
            ["已公示", rows.filter((r) => !r.state || r.state === "已公示").length, "项"],
            ["待审核", rows.filter((r) => r.state === "待审核").length, "项"],
            ["期间陪餐", rights("companion") ? d.companions.length : "—", "次"],
            ["食物剩余", num(d.waste), "kg"],
            ["浪费率", num(d.ratio), "%"],
          ]) +
          `<div class="ck-info">供餐 ${num(d.supplied, 3)} kg　称重待核对 ${d.pending || 0} 批　${button(
            "waste",
            "查看统计依据"
          )}　<small>已登记餐次优先使用人工记录，未配对称重不计入比例</small></div><div class="ck-two">${panel(
            "公示资料",
            table(rows, ["kind", "title", "day", "state"])
          )}${panel("陪餐记录", rowsFor(d.companions, ["time", "slot", "person", "title"]))}</div>`
        );
      }
      if (tab === "records") {
        return (
          stats([
            ["台账类型", d.kinds.length, "类"],
            ["近五天", d.counts[0], "条"],
            ["近三天", d.counts[1], "条"],
            ["统计日", d.counts[2], "条"],
            ["筛选结果", rows.length, "条"],
          ]) +
          panel(
            "智慧管理台账",
            table(rows, ["day", "kind", "title", "slot", "person", "unit", "note", "state"]),
            "",
            `<small>${esc(d.notes.join(" · "))}</small>`
          )
        );
      }
      if (tab === "trace") {
        const current = d.vendors.find((v) => v.id === vendor);
        return (
          stats([
            ["截止日采购金额", num(d.daily), d.currency],
            ["查询期累计采购", num(d.total), d.currency],
            ["供应品类", num(d.categories), "类"],
            ["称重记录", d.weights.length, "条"],
          ]) +
          `<div class="ck-trace">${panel(
            "供应商档案",
            `<div class="ck-list">${button("supplier", "全部供应商", "", !vendor ? "on" : "")}${d.vendors
              .map((v) => button("supplier", v.title, v.id, v.id === vendor ? "on" : ""))
              .join("")}</div>`
          )}<div class="ck-maincol">${
            current
              ? `<div class="ck-info"><b>${esc(current.title)}</b> ${badge(
                  current.stage || "未登记合作协议"
                )}　法人 ${esc(current.legal || "—")}　联系 ${esc(current.contact)} ${esc(
                  current.phone
                )}　合同 ${esc(current.contract || "—")}　${esc(current.start)} 至 ${esc(
                  current.end
                )}<div>${current.documents
                  .map((a, i) => button("cert", a.title + " · " + (a.end || "查看"), i))
                  .join("")}${
                  rights("manage") && rights("vendor_cert")
                    ? button("vendorDoc", "＋ 车辆、送货人健康证或合同")
                    : ""
                }</div></div>`
              : ""
          }
                ${panel(
                  "采购与入库明细",
                  table(rows, ["time", "kind", "supplier", "title", "qty", "unit", "amount", "person"]),
                  "",
                  button("weights", "电子秤称重", "", "link")
                )}</div></div>`
        );
      }

      if (tab === "meals") {
        const day = rows.filter((r) => r.day === filters.end),
          sums = nutrientTotals(day);
        const auto = d.reference,
          ref = standard ? config.standards[standard] : auto?.values?.energy ? auto.values : null,
          preschool = !standard && auto?.label.startsWith("托幼"),
          cohort =
            auto && !standard
              ? `<div class="ck-info">${esc(auto.label)} · 全校在册扣除有效整日请假 ${auto.excluded} 人，参考 ${
                  auto.total
                } 人　${Object.entries(auto.groups)
                  .map(([k, n]) => esc(k) + " " + n + "人")
                  .join("　")} ${auto.missing ? " · " + auto.missing + " 人年龄、性别或适用范围待核对" : ""}${
                  !auto.total ? " · 暂无有效名册" : ""
                }</div>`
              : "",
          cost = day.length && day.every((r) => r.amount != null) ? day.reduce((s, r) => s + r.amount, 0) : null;
        const ratio = (key) =>
          sums.energy && sums[key] != null ? (100 * sums[key] * (key === "fat" ? 9 : 4)) / sums.energy : null;
        const reference = ref
          ? `<div class="ck-info"><b>${
              standard ? "WS/T 554—2017 · 手动参考 " + esc(standard) : "当日分龄加权参考"
            }</b>　　${Object.keys(nutrients)
              .map((k) => {
                if (preschool && !ref[k]) return "";
                const value = ref[k] ? sums[k] : ratio(k);
                const target = ref[k] ? num(ref[k]) : k === "fat" ? "20–30% 供能" : "50–65% 供能";
                const pct = ref[k] && value != null ? "（" + num((value * 100) / ref[k], 1) + "%）" : "";
                return `<span>${nutrients[k].split(" ")[0]} ${num(value, 1)}${
                  !ref[k] ? "%" : ""
                } / ${target}${pct}</span>`;
              })
              .join("　")} <small>当前筛选仅展示供给量与参考量的比例，不作达标判定。</small></div>`
          : "";
        return (
          stats([
            ["本周餐次", d.meals, "餐"],
            ["菜品种类", d.dishes, "种"],
            ["营养指标", d.nutrients, "项"],
            ["所选日成本", num(cost), d.currency],
            ["所选日人均能量", num(sums.energy, 1), "kcal"],
          ]) +
          cohort +
          reference +
          `<div class="ck-info">${button("counts", "逐餐就餐明细")}　${
            (d.confirmed || [])
              .filter((r) => r.day === filters.end)
              .map((r) => esc(r.slot) + " " + num(r.people) + " · " + esc(r.state))
              .join("　") || "所选日暂无已确认餐次"
          }</div>` +
          panel(
            "本周带量食谱 · 每份营养值",
            table(rows, [
              "day",
              "slot",
              "kind",
              "title",
              "method",
              "people",
              "price",
              "amount",
              ...Object.keys(nutrients),
              "ingredients",
            ]),
            "",
            `<small>${
              d.issues.length ? "有 " + d.issues.length + " 份食谱资料待核对 · " : ""
            }估 为相近食材估算　— 为缺少数据</small>`
          )
        );
      }
      if (tab === "alerts") {
        const boxes = d.devices.filter((p) => p.kind === "AI分析盒");
        return `<div class="ck-info">识别盒　${
          boxes.map((b) => esc(b.title) + " " + badge(b.state) + " " + esc(b.value)).join("　") || "未接入"
        }　${d.alarms.length} 次抓拍</div><div class="ck-two">${panel("厨房监控 · 最多 16 路", media())}${panel(
          "抓拍回溯",
          alertCards()
        )}</div>`;
      }
      if (tab === "environment")
        return env() + panel("环境采集记录", table(rows, ["time", "unit", "kind", "note", "threshold", "state"]));
      rows = d.devices;
      return `<div class="ck-info">${button("events", "运行与异常记录")}　期间待处理 ${
        (d.events || []).filter((r) => ["待处理", "处理中"].includes(r.state)).length
      } 项　<small>恢复在线后仍需核实并办结异常</small></div><div class="ck-two">${mapPanel()}${panel(
        "智能设备",
        table(rows, ["title", "kind", "zone", "state", "at", "value"]),
        "",
        d.model && rights("manage") ? button("unmodel", "恢复示意图", "", "link") : ""
      )}</div>`;
    }
    function edit(kind = "", r = {}) {
      const isDevice = kind === "设备",
        cam = kind === "摄像头",
        group = tab === "teams",
        notice = tab === "notices",
        record = tab === "records",
        model = kind === "场景模型",
        extra = kind === "供应商补充资料";
      const choices = isDevice
        ? config.devices
        : group
        ? config.groups
        : notice
        ? config.notices
        : record
        ? config.ledgers
        : [kind];
      const field = (key, label, type = "text", value = r[key] ?? "", required = false) =>
        `<label>${label}${required ? " *" : ""}<input type="${type}" ${
          required ? "required" : ""
        } name="${key}" value="${esc(value)}" ${type === "number" ? 'step="any"' : ""}></label>`;
      const select = (key, label, values, v = r[key]) =>
        `<label>${label}<select name="${key}">${opts(values, v)}</select></label>`;
      const form = `<form class="ck-form" data-mode="${isDevice ? "device" : cam ? "camera" : "register"}">
                ${select("kind", "分类", choices, r.kind || kind)}
                ${
                  group
                    ? field("person", "姓名", "text", r.person, true)
                    : field(
                        "title",
                        model ? "模型名称" : isDevice || cam ? "设备名称" : extra ? "档案名称" : "标题 / 食品名称",
                        "text",
                        model ? "食堂实景" : r.title,
                        true
                      )
                }
                ${
                  isDevice || cam
                    ? select("zone", "功能区", config.zones)
                    : field("day", "日期", "date", r.day || config.today, true)
                }
                ${cam ? field("channel", "网关通道编号", "text", "", true) : ""}
                ${
                  isDevice
                    ? `<div class="pair">${
                        field("x", "横向位置 0–100", "number", r.x ?? 50, true) +
                        field("z", "纵向位置 0–100", "number", r.z ?? 50, true)
                      }</div>
                ${field("ttl", "离线判定（秒）", "number", r.ttl || 300, true)}<div class="pair">${
                        field("min", "读数下限", "number") + field("max", "读数上限 / 气体 %LEL", "number")
                      }</div>
                <div data-when="食材库温湿度">${field("wet", "湿度上限 %", "number")}</div>
                <label data-when="AI分析盒">绑定摄像头<select name="camera">${data.cameras
                  .map((p) => option(p.id, p.label, p.id === r.camera))
                  .join("")}</select></label>
                <label>设备状态<select name="enabled">${
                  option(1, "启用", !!r.enabled) + option(0, "停用", r.enabled === 0)
                }</select></label>${
                        r.id ? '<label><input type="checkbox" name="rotate"> 重置密钥并使旧密钥失效</label>' : ""
                      }`
                    : ""
                }
                ${
                  group
                    ? select("job", "职务", config.jobs) +
                      select("mode", "管理模式", config.modes) +
                      field("phone", "联系电话") +
                      field("level", "包保等级")
                    : ""
                }
                ${
                  record
                    ? field("person", "检查人员 / 留样人", "text", r.person, true) +
                      field("slot", "餐次") +
                      field("unit", "检查单位 / 留样时间") +
                      `<div data-when="食品留样">${
                        field("weight", "留样重量 g", "number") +
                        field("destroyed", "销毁时间", "datetime-local") +
                        field("destroyer", "销毁人")
                      }</div><div data-when="反食品浪费登记">${
                        field("amount", "实际供餐重量 kg", "number") + field("waste", "剩余重量 kg", "number")
                      }</div>`
                    : ""
                }
                ${extra ? field("end", "有效期至", "date") : ""}
                ${record || extra ? '<section class="ck-specific"></section>' : ""}
                ${
                  r.source
                    ? `<p class="ck-info">已关联 ${esc(r.source)} · 请复核公示文字，原始凭证不会自动公开</p>`
                    : ""
                }
                ${
                  isDevice || cam || model
                    ? ""
                    : `<label>${
                        notice ? "公示正文 / 等级与评定机关 / 举报电话" : "情况说明"
                      }<textarea name="note" rows="4" maxlength="2000">${esc(r.note)}</textarea></label>`
                }
                ${
                  record || notice || model || extra
                    ? `<label>${
                        model ? "自包含 GLB 2.0 模型" : "图片 / 扫描件（每张 4 MB 内）"
                      }<input name="file" type="file" accept="${model ? ".glb" : "image/jpeg,image/png"}" ${
                        notice && !r.id ? "multiple" : ""
                      } ${model ? "required" : ""}></label>`
                    : ""
                }
                ${
                  notice
                    ? '<label><input type="checkbox" name="cleared" required> 已去除敏感个人信息，可提交公开审核</label>'
                    : ""
                }
                <button type="submit" class="primary">${notice ? "提交审核" : "保存"}</button></form>`;
      drawer(r.id ? "编辑记录" : kind || "新增登记", form);
      const f = $(".ck-form");
      const kindInput = f.elements.kind;
      if (r.id || r.source) for (const op of kindInput.options) op.disabled = op.value !== r.kind;
      const special = $(".ck-specific");
      f.onchange = (ev) => {
        if (ev && ev.target !== kindInput) return;
        all("[data-when]").forEach((el) => {
          el.hidden = el.dataset.when !== kindInput.value;
          for (const input of el.querySelectorAll("input,select")) input.disabled = el.hidden;
        });
        if (special)
          special.innerHTML = (config.schemas?.[kindInput.value] || [])
            .map(({ label, type, required }, i) => {
              const name = "business_" + i,
                v = r.attributes?.[label] || "";
              const t = ["time", "text", "date"].includes(type) ? type : "number";
              return type.includes("/")
                ? `<label>${esc(label)}${required ? " *" : ""}<select name="${name}" ${
                    required ? "required" : ""
                  }>${option("", "请选择") + opts(type.split("/"), v)}</select></label>`
                : field(name, esc(label), t, v, required);
            })
            .join("");
      };
      f.onchange();
      if (r.source) {
        f.elements.day.readOnly = true;
        f.elements.file.multiple = false;
      }
      f.onsubmit = async (e) => {
        e.preventDefault();
        const btn = f.querySelector("[type=submit]");
        btn.disabled = true;
        const fields = Object.fromEntries(new FormData(f)),
          files = f.elements.file?.files;
        delete fields.file;
        if (group) fields.title = fields.person;
        if (notice) {
          fields.cleared = 1;
          if (r.source) Object.assign(fields, { source: r.source, stamp: r.stamp, slot: r.slot });
        }
        if (special) {
          fields.attributes = {};
          for (const [i, s] of (config.schemas?.[fields.kind] || []).entries()) {
            const key = "business_" + i;
            if (fields[key]) fields.attributes[s.label] = fields[key];
            delete fields[key];
          }
        }
        if (extra) fields.vendor = vendor;
        const args = { site: site.id, key: r.id || "", version: r.version || "", data: JSON.stringify(fields) };
        try {
          let device;
          if (isDevice) device = await api("devices.configure", { ...args, rotate: fields.rotate ? 1 : 0 });
          else if (cam)
            await api("devices.camera", {
              site: site.id,
              label: fields.title,
              zone: fields.zone,
              channel: fields.channel,
            });
          else {
            if (files?.length > 20) throw Error("每次最多选择 20 张扫描图");
            const ready = [];
            for (const f of files || []) ready.push(await dataURL(f));
            if (ready.length > 1) {
              for (let i = 0; i < ready.length; i++) {
                await api("registry.save", {
                  ...args,
                  data: JSON.stringify({ ...fields, title: fields.title + " " + (i + 1) }),
                  image: ready[i],
                });
                btn.textContent = "已登记 " + (i + 1) + " / " + ready.length;
              }
            } else await api("registry.save", { ...args, image: ready[0] || "" });
          }
          close();
          await load();
          if (device?.token)
            drawer(
              "设备密钥 · 仅显示一次",
              `<p>请交给网关管理员并妥善保管</p><code>${esc(device.id)}</code><pre>${esc(device.token)}</pre>`
            );
          else notify("已保存");
        } catch (err) {
          btn.disabled = false;
          notify(err.message || "未保存，请核对信息");
        }
      };
    }
    async function show(r) {
      const isEntry = !!r.history,
        isDevice = r.kind && config.devices.includes(r.kind) && r.version && !isEntry;
      const canReview = tab === "notices" && rights("review") && r.state === "待审核";
      const canEdit =
        (isEntry || (r.kind === "供应商补充资料" && rights("manage"))) &&
        rights("register") &&
        !["已公示", "已停用"].includes(r.state);
      const photo = r.image ? '<div class="ck-proof">正在读取附件…</div>' : "";
      drawer(
        r.title || r.kind,
        details(r) +
          photo +
          (r.history
            ? `<h4>操作追溯</h4>${r.history
                .map((a) => `<p>${esc(a.at + " · " + a.by + " · " + a.action)}</p>`)
                .join("")}`
            : "") +
          `<div class="ck-ops">
                ${canEdit || (isDevice && rights("manage")) ? button("edit", "编辑", r.id) : ""}
                ${canEdit && tab !== "notices" ? button("state", "停用", "停用") : ""}
                ${
                  canReview
                    ? button("state", "退回", "退回") + button("state", "审核并公示", "公示", "primary")
                    : ""
                }
                ${r.state === "已公示" && rights("register") ? button("state", "撤下公示", "撤下") : ""}
            </div>`
      );
      const el = $(".ck-proof");
      if (el) {
        const p = r.cert
          ? await api("business.certificate", { site: site.id, key: r.id })
          : { mime: "image/jpeg", content: await api("registry.attachment", { site: site.id, key: r.id }) };
        const media = document.createElement(p.mime === "application/pdf" ? "iframe" : "img");
        media.src = "data:" + p.mime + ";base64," + p.content;
        el.replaceChildren(media);
      }
      for (const b of all(".ck-ops button"))
        b.onclick = async (ev) => {
          ev.stopPropagation();
          if (b.dataset.act === "edit") return edit(isDevice ? "设备" : r.kind, r);
          if (!confirm("确认" + b.textContent + "？")) return;
          await api("registry.save", {
            site: site.id,
            key: r.id,
            version: r.version,
            data: JSON.stringify({ kind: r.kind }),
            action: b.dataset.k,
          });
          close();
          load();
        };
    }
    root.onclick = async (ev) => {
      const b = ev.target.closest("[data-act]");
      if (ev.target.matches(".ck-layer")) close();
      if (!b) return;
      const { act, k } = b.dataset;
      try {
        switch (act) {
          case "simulate":
            return simulate();
          case "close":
            return close();
          case "tab":
            return allowed(k) ? go(k) : notify("当前岗位未开通此功能");
          case "full":
            return document.fullscreenElement ? document.exitFullscreen() : root.requestFullscreen();
          case "refresh":
            return load();
          case "reset":
            return scene?.reset();
          case "today":
          case "three":
            filters.start = act === "three" ? addDay(config.today, -2) : config.today;
            filters.end = config.today;
            frame();
            return load();
          case "new":
            return edit(k);
          case "model":
            return edit("场景模型");
          case "unmodel":
            if (confirm("停用当前食堂模型？")) {
              await api("devices.disable_models", { site: site.id, key: data.model });
              load();
            }
            return;
          case "device":
            return edit("设备");
          case "camera":
            return edit("摄像头");
          case "point":
            return inspectPoint(pins().find((p) => p.id === k));
          case "detail":
            return await show(rows[k]);
          case "play":
            return play();
          case "stop":
            stop();
            return all(".ck-media small").forEach((el) => {
              el.hidden = false;
              el.textContent = "已停止";
            });
          case "alarm": {
            const a = data.alarms.find((a) => a.id === k);
            drawer(
              a.title,
              details(a) +
                `<p>${a.uploaded ? "抓拍已上传" : "待上传"}</p>` +
                (a.image ? `<img data-alarm="${esc(k)}">` : "")
            );
            return pictures();
          }
          case "env":
            if (tab !== "environment") {
              go("environment");
              return;
            }
            $("[name=kind]").value = k;
            return load();
          case "counts":
            return drawer(
              "本周就餐依据",
              rowsFor(
                (data.confirmed || []).map((r) => ({ ...r, actual: r.people })),
                ["day", "slot", "actual", "state", "time", "id"]
              ),
              true
            );
          case "suggestions":
            return drawer(
              "从业务记录带入 · 仅生成待审内容",
              table(data.suggestions, ["day", "kind", "title", "note", "source"], "prefill"),
              true
            );
          case "prefill":
            return edit(data.suggestions[k].kind, data.suggestions[k]);
          case "waste":
            return drawer(
              "餐余称重与登记 · 千克",
              rowsFor(
                (data.weighings || []).map((r) => ({ ...r, supplied: r.amount })),
                ["day", "slot", "id", "supplied", "waste", "ratio", "state", "person"]
              ),
              true
            );
          case "events":
            return drawer(
              "设备运行与异常处理",
              table(data.events, ["time", "title", "event", "note", "state", "person"], "incident"),
              true
            );
          case "incident": {
            const r = data.events[k],
              action = { 待处理: "接单", 处理中: "办结" }[r.state];
            drawer(
              "运行记录",
              details(r) +
                r.actions
                  .map((a) => `<p>${esc(a.at)} · ${esc(a.by)} · ${esc(a.action)}</p><p>${esc(a.note)}</p>`)
                  .join("") +
                (rights("register") && action
                  ? `<form class="ck-form"><label>处理说明<textarea required name="note" maxlength="500"></textarea></label><button type="submit" class="primary">${action}</button></form>`
                  : "")
            );
            const form = $(".ck-form");
            if (form)
              form.onsubmit = async (e) => {
                e.preventDefault();
                const btn = form.querySelector("button");
                btn.disabled = true;
                try {
                  await api("incidents.handle", {
                    site: site.id,
                    key: r.id,
                    version: r.version,
                    action,
                    note: form.elements.note.value,
                  });
                  close();
                  await load();
                  notify("已" + action);
                } catch {
                  btn.disabled = false;
                  notify("未能保存，请核对权限、说明或记录版本");
                }
              };
            return;
          }
          case "weights":
            return drawer(
              "电子秤入库称重",
              rowsFor(data.weights, ["time", "title", "kg", "reference", "person"]),
              true
            );
          case "supplier":
            vendor = k;
            return load();
          case "cert":
            return await show(data.vendors.find((v) => v.id === vendor).documents[k]);
          case "vendorDoc":
            return edit("供应商补充资料");
          case "public":
            return window.open("/canteen_display?site=" + encodeURIComponent(site.id), "_blank", "noopener");
          case "export": {
            formValues();
            const csv = await api("api.export", {
              site: site.id,
              view: tab,
              filters: JSON.stringify({ ...filters, supplier: vendor }),
            });
            const link = document.createElement("a");
            link.href = URL.createObjectURL(new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }));
            link.download = tabs[tab] + "-" + filters.end + ".csv";
            link.click();
            setTimeout(() => URL.revokeObjectURL(link.href), 2000);
          }
        }
      } catch (e) {
        notify(e.message || "操作未完成");
      }
    };
    root.onchange = (e) => {
      const el = e.target;
      if (!el.closest(".ck-tools")) return;
      if (el.name === "site") {
        site = config.sites.find((s) => s.id === el.value);
        init();
        return;
      }
      if (el.name === "standard") {
        standard = el.value;
        $("main").innerHTML = secondary();
        return;
      }
      if (el.name === "end" && $("[name=start]") && $("[name=start]").value > el.value)
        $("[name=start]").value = el.value;
      load();
    };
    root.onkeydown = (e) => {
      if (e.key === "Escape") close();
      if (e.key === "Enter" && e.target.closest(".ck-tools")) load();
    };
    function signal() {
      if (!visible || debounce || simulation) return;
      debounce = setTimeout(() => {
        debounce = null;
        load(true);
      }, 1500);
    }
    const hide = () => {
      visible = false;
      simulation?.();
      simulation = null;
      ticket++;
      clearTimeout(timer);
      clearTimeout(debounce);
      debounce = null;
      clear();
      root.replaceChildren();
      frappe.realtime.off("tjy_cockpit_refresh", signal);
    };
    wrapper.ckShow = () => {
      if (!visible) frappe.realtime.on("tjy_cockpit_refresh", signal);
      open();
    };
    window.jQuery(wrapper).on("hide", hide);
    frappe.router.on("change", () => {
      if (frappe.get_route()[0] !== route && visible) hide();
    });
    setInterval(() => {
      if (!visible || tab !== "home" || $(".ck-layer")) return;
      const sc = $(".ck-stack .ck-scroll");
      if (sc && !sc.matches(":hover") && sc.scrollHeight > sc.clientHeight)
        sc.scrollTo({
          top: sc.scrollTop + sc.clientHeight >= sc.scrollHeight - 1 ? 0 : sc.scrollTop + 34,
          behavior: "smooth",
        });
    }, 3200);
  };
  frappe.pages[route].on_page_show = (wrapper) => wrapper.ckShow();
})();
