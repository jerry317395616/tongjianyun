(() => {
  "use strict";
  const root = document.querySelector("#tjy-family");
  if (!root) return;
  const $ = (s) => root.querySelector(s);
  const esc = (t) =>
    String(t ?? "").replace(
      /[&<>"']/g,
      (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
    );
  const glyph = {
    home: "M3 11 12 3 21 11 M5 10v11h5v-7h4v7h5V10",
    menu: "M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
    inspect: "M12 2 3 6v6q1 7 9 10 8-3 9-10V6Z M8 11l3 3 5-5",
    visit: "M3 14h18M4 14a8 8 0 0 1 16 0 M12 6V3 M2 18h20",
    mine: "M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21a8 7 0 0 1 16 0",
    buy: "M2 4h3l3 12h10l3-9H6 M9 20h1m7 0h1",
    receipt: "M3 7l9-5 9 5v11l-9 4-9-4Z M3 7l9 5 9-5 M12 12v10 M8 5l9 5",
    guide: "M6 4h12q2 0 2 2v15H4V6q0-2 2-2z M8 9h8M8 13h8M8 17h4",
    samples: "M3 8h18M5 8v11h14V8M9 5V3h6v2M10 12h4",
    live: "M3 5h13v14H3zM16 10l6-4v12l-6-4",
    cost: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M8 8l4 4 4-4 M12 12v5 M9 14h6",
    food: "M3 6h5l2-3h4l2 3h5v14H3z M16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
    check: "M5 4h14v17H5z M9 3h6v3H9z M8 13l3 3 5-6",
    refresh: "M20 7v5h-5 M20 12a8 8 0 1 0-2 5",
    left: "M15 5l-7 7 7 7",
    right: "M9 5l7 7-7 7",
    close: "M6 6l12 12M18 6 6 18",
  };
  const icon = (k) =>
    `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${
      glyph[k] || glyph.inspect
    }"/></svg>`;
  const tabs = { home: "首页", menu: "食谱", inspect: "监督", visit: "陪餐", mine: "我的" };
  const kinds = {
    buy: "采购记录",
    receipt: "收货验收",
    food: "每日晒饭",
    check: "晨检记录",
    samples: "食品留样",
    live: "明厨亮灶",
    guide: "教育局指导价",
    cost: "就餐成本",
    market: "市场参考价",
    cert: "资质公示",
    visits: "陪餐记录",
    clean: "洗消记录",
    counts: "就餐人数",
    nutrition: "营养分析",
    env: "厨房环境",
    notice: "学校通知",
  };
  const empty = (t) => `<div class="fm-empty" role="status">${esc(t)}</div>`;
  const btn = (act, label, cls = "", val = "") =>
    `<button type="button" class="${cls}" data-fm="${act}" data-v="${esc(val)}">${label}</button>`;
  const link = (k, label) => btn("kind", label || kinds[k], "fm-link", k);
  const fields = (f) =>
    `<dl>${Object.entries(f)
      .map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v ?? "—")}</dd></div>`)
      .join("")}</dl>`;
  const dayPlus = (d, n) => {
    const t = new Date(d + "T12:00:00Z");
    t.setUTCDate(t.getUTCDate() + n);
    return t.toISOString().slice(0, 10);
  };
  const weekday = (d) => "周" + "日一二三四五六"[new Date(d + "T12:00:00Z").getUTCDay()];
  let site,
    day,
    settings,
    feed,
    mine,
    tab = "home",
    kind = "buy",
    version = 0,
    release = null,
    notice = "",
    query = "",
    limit = 16;
  async function call(method, args = {}) {
    const get = method === "options";
    const res = await fetch("/api/method/tongjianyun.tongjianyun_family.portal." + method, {
      method: get ? "GET" : "POST",
      headers: { "X-Frappe-CSRF-Token": window.frappe?.csrf_token || window.csrf_token || "" },
      credentials: "same-origin",
      cache: "no-store",
      body: get ? undefined : new URLSearchParams(args),
    });
    if (!res.ok) throw Error("failed");
    const data = await res.json();
    if (data.message == null || data.exc) throw Error("empty");
    return data.message;
  }
  const matches = (k) => feed.items.filter((d) => d.kind === k);
  const head = (t, extra = "") => `<div class="fm-line"><h2>${esc(t)}</h2>${extra}</div>`;
  function menu(week = false) {
    const m = feed.menu;
    const days = week && m ? Array.from({ length: 7 }, (_, i) => dayPlus(m.week, i)) : [day];
    return `<section class="fm-menu">${head(
      week ? "本周食谱" : (day === settings.today ? "今日" : weekday(day)) + "食谱",
      m ? `<a class="fm-link" href="${esc(m.link)}">食谱公示 ›</a>` : ""
    )}
 ${
   !m
     ? empty("学校暂未公示本周食谱")
     : days
         .map((d) => {
           const meals = m.meals.filter((t) => t.date === d);
           if (!meals.length && week) return "";
           return `${week ? `<h3>${weekday(d)} · ${d.slice(5)} ${d === settings.today ? "今天" : ""}</h3>` : ""}
 ${
   meals
     .map(
       (r) =>
         `<div class="fm-meal"><b>${esc(r.slot)}</b><span>${r.stopped ? "本餐停供" : esc(r.title)}</span></div>`
     )
     .join("") || empty("所选日期暂无公示餐次")
 }`;
         })
         .join("")
 }
 <div class="fm-actions">${link("food", "查看晒饭")}${link("nutrition")}${link("cost")}</div></section>`;
  }
  function home() {
    const stats = matches("counts")[0]?.rows[0]?.fields;
    const summaries = { check: "晨检", samples: "留样", clean: "洗消", visits: "陪餐" };
    const note = matches("notice")[0]?.rows[0];
    return `<header class="fm-hero"><div class="fm-line"><span>${
      day === settings.today ? "今日供餐" : weekday(day) + " · " + day.slice(5)
    }</span>${btn("kind", "供餐详情 ›", "", "counts")}</div>
 <div class="fm-stats">${["就餐人数", "陪餐人数"]
   .map((k) => `<div><small>${k}</small><strong>${esc(stats?.[k] || "暂未公示")}</strong></div>`)
   .join("")}</div></header>
 ${note ? btn("kind", `<b>学校通知</b><span>${esc(note.title)}</span> ›`, "fm-news", "notice") : ""}
 <div class="fm-duo"><div>${menu()}</div><div>
 <section>${head("家长常用", btn("tab", "全部服务 ›", "fm-link", "inspect"))}<div class="fm-grid">${[
      ...Object.keys(kinds).slice(0, 7),
      "visit",
    ]
      .map((k) =>
        btn(
          k === "visit" ? "tab" : "kind",
          `${icon(k)}<span>${k === "visit" ? "陪餐预约" : kinds[k]}</span>`,
          "",
          k
        )
      )
      .join("")}</div></section>
 <section>${head("食安公示")}<div class="fm-checks">${Object.entries(summaries)
      .map(([k, t]) => {
        const n = matches(k).reduce((s, r) => s + r.rows.length, 0);
        return btn(
          "kind",
          `<b>${t}</b><small class="${n ? "fm-green" : ""}">${n ? "已公示" : "暂无公示"} ›</small>`,
          "",
          k
        );
      })
      .join("")}</div></section></div></div>`;
  }
  function card(doc, r, i) {
    const media = doc.media.filter((m) => m.group === r.group && (m.group != null || !i));
    const track = ["关联采购日期", "下单时间", "预计送达", "到货时间", "验收时间", "入库时间"].filter(
      (key) => r.fields[key] != null
    );
    const timeline = track.length
      ? `<details class="fm-track"><summary>采购轨迹 · ${esc(r.fields["单据编号"])}</summary>${track
          .map((key) => `<div>${key}　${esc(r.fields[key])}</div>`)
          .join("")}</details>`
      : "";
    const values = Object.fromEntries(
      Object.entries(r.fields).filter(([key]) => !track.includes(key) && (!track.length || key !== "单据编号"))
    );
    return `<article><div class="fm-line"><h3>${esc(r.title)}</h3><small>${esc(
      r.meta
    )}</small></div>${timeline}${fields(values)}
 <div class="fm-actions">${media
   .map((m) => btn("media", icon(m.video ? "live" : "food") + esc(m.label), "", doc.key + "|" + m.index))
   .join("")}
 ${
   doc.kind === "live"
     ? doc.playable
       ? btn("live", "查看实时画面", "fm-primary", doc.key)
       : "<small>暂未开放或设备未接入</small>"
     : ""
 }</div></article>`;
  }
  function listing() {
    let n = 0;
    const content = matches(kind)
      .map((d) => {
        const filtered = d.rows.filter(
          (r) =>
            !query ||
            [r.title, r.meta, ...Object.values(r.fields)].join(" ").toLowerCase().includes(query.toLowerCase())
        );
        const chunk = filtered.slice(0, Math.max(0, limit - n));
        n += filtered.length;
        return chunk.length
          ? `<section>${head(d.label, `<small>${esc(d.updated)} 发布</small>`)}${chunk
              .map((r, i) => card(d, r, i))
              .join("")}</section>`
          : "";
      })
      .join("");
    $("#fm-results").innerHTML =
      content + (n > limit ? btn("more", `加载更多（共 ${n} 条）`, "fm-more") : "") ||
      empty(query ? "没有匹配的公示" : "当前日期暂无可查看的" + kinds[kind]);
  }
  function inspect() {
    return `<div class="fm-pills">${Object.entries(kinds)
      .map(([k, t]) => btn("kind", t, k === kind ? "fm-primary" : "", k))
      .join("")}</div>
 <input type="search" id="fm-search" placeholder="搜索名称、供应商或单据编号" aria-label="搜索当前栏目"><div id="fm-results"></div>`;
  }
  function personal() {
    return `<section>${head("我的孩子", feed.member ? "<small>家委会成员</small>" : "")}
 ${mine.children
   .map(
     (c) =>
       `<article><h3>${esc(c.name)} · ${esc(c.batch)}</h3>${
         c.meals
           .map((r) => `<b>${esc(r.title)}</b> <small>${esc(r.start)} 至 ${esc(r.end)}</small>${fields(r.fields)}`)
           .join("") || empty("暂无有效营养餐安排")
       }</article>`
   )
   .join("")}
 </section><section>${head("反馈与投诉")}<form id="fm-case"><select aria-label="类别" name="category">${[
      "菜品与营养",
      "食品安全",
      "供餐服务",
      "收费与结算",
      "其他",
    ]
      .map((t) => `<option>${t}</option>`)
      .join("")}</select>
 <textarea name="content" rows="4" required maxlength="1500" placeholder="请说明发生日期、餐次和问题。请勿填写其他孩子的个人信息。"></textarea>
 <button type="submit" class="fm-primary">提交给学校</button><p role="status">${esc(notice)}</p></form></section>
 <section>${head("我的办理进度")}${
      mine.cases
        .map(
          (c) => `<article>${esc(c.day)} · ${esc(c.category)} · ${esc(c.status)}<p>${esc(c.reply)}</p></article>`
        )
        .join("") || empty("暂无反馈")
    }</section><a href="/logout">退出登录</a>`;
  }

  function stop() {
    release?.();
    release = null;
  }
  async function showMedia(id, live) {
    stop();
    const [key, index] = id.split("|"),
      dlg = $("#fm-player");
    dlg.innerHTML = btn("close", "关闭", "fm-link") + `<div class="fm-view">${empty("正在核验授权…")}</div>`;
    const box = dlg.querySelector(".fm-view"),
      controller = new AbortController();
    let peer, url, timeout, check, resource;
    release = () => {
      clearTimeout(timeout);
      clearInterval(check);
      controller.abort();
      peer?.close();
      if (resource)
        fetch(resource, {
          method: "DELETE",
          credentials: "omit",
          redirect: "error",
          referrerPolicy: "no-referrer",
        }).catch(() => {});
      if (url) URL.revokeObjectURL(url);
      const v = box.querySelector("video");
      if (v) {
        v.pause();
        v.srcObject = null;
        v.removeAttribute("src");
        v.load();
      }
      dlg.close();
      dlg.replaceChildren();
    };
    dlg.oncancel = (e) => {
      e.preventDefault();
      stop();
    };
    dlg.showModal();
    const fail = () => {
      if (controller.signal.aborted) return;
      stop();
      notice = "暂时无法查看。请确认内容仍在开放时间内，或刷新页面后重试。";
      $("#fm-status").textContent = notice;
      $("#fm-status").scrollIntoView({ block: "center" });
    };
    try {
      const start = Date.now();
      const data = await call(live ? "watch" : "media", live ? { site, key } : { site, day, key, index });
      if (controller.signal.aborted) return;
      box.replaceChildren();
      if (!live) {
        url = URL.createObjectURL(
          new Blob([Uint8Array.from(atob(data.body), (c) => c.charCodeAt(0))], { type: data.mime })
        );
        if (data.mime.startsWith("image/")) {
          const img = new Image();
          img.src = url;
          img.alt = "校方公示照片";
          box.append(img);
          return;
        }
      }
      const v = document.createElement("video");
      v.muted = true;
      v.autoplay = true;
      v.playsInline = true;
      v.controls = !live;
      v.disablePictureInPicture = true;
      v.onerror = fail;
      box.append(v);
      if (!live) {
        v.src = url;
        return;
      }
      const mark = document.createElement("span");
      mark.textContent = data.watermark;
      box.append(mark);
      timeout = setTimeout(fail, Math.max(0, Number(data.ttl) * 1000 - (Date.now() - start)));
      check = setInterval(
        () =>
          call("still_open", { site, key })
            .then((ok) => {
              if (!ok) fail();
            })
            .catch(fail),
        15000
      );
      if (data.mode !== "whep") {
        v.src = data.url;
        await v.play();
        return;
      }
      peer = new RTCPeerConnection();
      peer.addTransceiver("video", { direction: "recvonly" });
      peer.ontrack = (e) => {
        if (!controller.signal.aborted) {
          v.srcObject = new MediaStream([e.track]);
          v.play().catch(fail);
        }
      };
      peer.onconnectionstatechange = () => {
        if (peer.connectionState === "failed") fail();
      };
      await peer.setLocalDescription(await peer.createOffer());
      if (peer.iceGatheringState !== "complete")
        await new Promise((resolve) => {
          const timer = setTimeout(resolve, 3500);
          peer.onicegatheringstatechange = () => {
            if (peer.iceGatheringState === "complete") {
              clearTimeout(timer);
              resolve();
            }
          };
        });
      if (controller.signal.aborted) return;
      const reply = await fetch(data.url, {
        method: "POST",
        credentials: "omit",
        referrerPolicy: "no-referrer",
        redirect: "error",
        headers: { "Content-Type": "application/sdp" },
        body: peer.localDescription.sdp,
        signal: controller.signal,
      });
      if (!reply.ok) return fail();
      const loc = reply.headers.get("Location");
      if (loc) {
        const dest = new URL(loc, data.url);
        if (dest.origin === new URL(data.url).origin && dest.pathname.startsWith("/live/")) resource = dest.href;
      }
      await peer.setRemoteDescription({ type: "answer", sdp: await reply.text() });
    } catch {
      fail();
    }
  }
  function draw() {
    root.innerHTML = `<div class="fm-line fm-brand"><h1>${icon("inspect")}家长监督中心</h1>
      <button type="button" class="tjy-flow-open" data-tjy-flow="${esc(site)}" data-day="${esc(day)}">智能解读</button>${btn(
      "reload",
      icon("refresh") + "刷新",
      "fm-link"
    )}</div>
 <div class="fm-top"><select id="fm-site" aria-label="学校与食堂">${settings.sites
   .map(
     (s) =>
       `<option value="${esc(s.site)}" ${s.site === site ? "selected" : ""}>${esc(
         s.school + " · " + s.label
       )}</option>`
   )
   .join("")}</select>
 ${
   tab === "mine"
     ? ""
     : `<div class="fm-date">${btn(
         "prev",
         icon("left") + '<span class="fm-sr">前一天</span>'
       )}<input type="date" id="fm-day" aria-label="查看日期" value="${esc(day)}">${btn(
         "next",
         icon("right") + '<span class="fm-sr">后一天</span>'
       )}${btn("today", "今天", "fm-link")}</div>`
 }</div>
 <div id="fm-status" role="status"></div>
 ${
   tab === "home"
     ? home()
     : tab === "menu"
     ? menu(true)
     : tab === "mine"
     ? personal()
     : tab === "visit"
     ? '<div id="fm-book"></div>'
     : inspect()
 }
 <p class="fm-asof">校内授权查看 · 更新于 ${esc(
   feed.updated
 )}<br>仅列出可查看的公示，空白不代表未开展或检查合格。</p>
 <nav class="fm-nav" aria-label="家长服务">${Object.entries(tabs)
   .map(([k, t]) => btn("tab", icon(k) + t, tab === k ? "fm-now" : "", k))
   .join("")}</nav><dialog id="fm-player"></dialog>`;
    if (tab === "visit") {
      const el = $("#fm-book");
      el.dataset.familySite = site;
      el.dataset.familyDay = day;
      window.frappe.tjyCompanions.mount(el, "meal_parent").show();
    }
    if (tab === "inspect") {
      listing();
      $(".fm-pills .fm-primary").scrollIntoView({ inline: "center", block: "nearest" });
    }
  }
  async function load() {
    const rev = ++version;
    stop();
    feed = mine = null;
    query = "";
    limit = 16;
    root.innerHTML = empty("正在读取学校公示…");
    try {
      if (!settings) {
        const opts = await call("options");
        if (rev !== version) return;
        settings = opts;
        site = opts.sites[0]?.site;
        day = opts.today;
      }
      if (!site) {
        root.innerHTML =
          empty("暂无关联食堂，请联系学校核对家长账号、监护关系和在读班级。") +
          btn("retry", "重新核对") +
          " · <a href='/logout'>退出登录</a>";
        return;
      }
      const [data, personal] = await Promise.all([
        call("feed", { site, day }),
        tab === "mine" ? call("mine", { site }) : null,
      ]);
      if (rev !== version) return;
      feed = data;
      mine = personal;
      draw();
      notice = "";
    } catch {
      if (rev === version)
        root.innerHTML =
          empty("暂时无法读取，请检查网络和账号绑定。") +
          btn("retry", "重新加载") +
          ' · <a href="/login?redirect-to=%2Ffamily_center">重新登录</a>';
    }
  }
  root.addEventListener("click", (e) => {
    const b = e.target.closest("[data-fm]");
    if (!b) return;
    const { fm: act, v } = b.dataset;
    if (act === "close") return stop();
    if (act === "live" || act === "media") return showMedia(v, act === "live");
    if (act === "more") {
      limit += 24;
      listing();
      return;
    }
    if (act === "retry") settings = null;
    if (act === "tab") tab = v;
    if (act === "kind") {
      kind = v;
      if (tab === "inspect") {
        query = "";
        limit = 16;
        $("#fm-search").value = "";
        $(".fm-pills .fm-primary").classList.remove("fm-primary");
        b.classList.add("fm-primary");
        listing();
        return;
      }
      tab = "inspect";
    }
    if (act === "prev" || act === "next") day = dayPlus(day, act === "next" ? 1 : -1);
    if (act === "today") day = settings.today;
    window.scrollTo(0, 0);
    load();
  });
  root.addEventListener("change", (e) => {
    if (e.target.id === "fm-day" && e.target.value) {
      day = e.target.value;
      load();
    }
    if (e.target.id === "fm-site") {
      site = e.target.value;
      load();
    }
  });
  root.addEventListener("input", (e) => {
    if (e.target.id === "fm-search") {
      query = e.target.value.trim();
      limit = 16;
      listing();
    }
  });
  root.addEventListener("submit", async (e) => {
    if (e.target.id !== "fm-case") return;
    e.preventDefault();
    const form = e.target,
      rev = version;
    const args = Object.fromEntries(new FormData(form));
    if (!args.content.trim()) return;
    const b = form.querySelector("button");
    if (b.disabled) return;
    b.disabled = true;
    try {
      const msg = await call("complain", { site, ...args });
      if (rev !== version) return;
      notice = msg;
      load();
    } catch {
      b.disabled = false;
      form.querySelector("p").textContent = "提交失败，请核对内容和提交频率后重试。";
    }
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
  });
  window.addEventListener("pagehide", () => {
    version++;
    stop();
    root.replaceChildren();
  });
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) load();
  });
  load();
})();
