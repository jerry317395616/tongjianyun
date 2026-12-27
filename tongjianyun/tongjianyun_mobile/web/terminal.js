(() => {
  "use strict";
  const $ = (id) => document.getElementById(id),
    media = window.TjyPhoneCamera;
  const params = new URLSearchParams(location.search),
    site = params.get("site") || "",
    company = params.get("company") || "";
  const modes = {
    code: "扫码考勤",
    fixed: "视频考勤",
    meal: "人数核验",
    patrol: "现场巡检",
    self: "我的签到码",
  };
  const tips = {
    code: "教职工打开移动工作台中的「我的签到码」。可连续扫码，或手动输入动态码。全程不上传画面。",
    fixed:
      "仅限已授权的教职工专用区域。逐人确认后采集一张清晰关键帧与授权参考照，交由 DeepSeek 分析。请勿拍到幼儿。",
    meal: "固定机位，先在无人时标定。仅提交 128 × 96 黑白轮廓，不上传原图。机位变化请重新标定。",
    patrol:
      "按智能巡检中心的规则定时采集并响应复拍。遮挡后的图片会上传、留存并交由模型分析。请避开私人区域。",
  };
  let mode = Object.hasOwn(modes, params.get("mode")) ? params.get("mode") : "code",
    direction = "入岗";
  let sourceTime = null,
    baseTick = 0;
  function calibrate(clock, initial = false) {
    if (!clock) return;
    sourceTime = clock;
    baseTick = performance.now();
    if (initial) direction = clock.hour < 12 ? "入岗" : "离岗";
    tick();
  }
  function siteMillis() {
    if (!sourceTime) throw Error("尚未校准站点时间，请重新进入。");
    return sourceTime.epoch + performance.now() - baseTick;
  }
  let active = null,
    running = false,
    expiry = 0,
    version = 0;
  const video = $("preview");
  function show(key, on) {
    $(key).hidden = !on;
  }
  function note(text, warn = false, speak = false) {
    show("status", Boolean(text));
    $("status").textContent = text;
    $("status").classList.toggle("warn", warn);
    if (speak && $("voice").checked && "speechSynthesis" in window) {
      const prompt = new SpeechSynthesisUtterance(text);
      prompt.lang = "zh-CN";
      speechSynthesis.cancel();
      speechSynthesis.speak(prompt);
    }
  }
  async function api(action, data = {}, keepalive = false, module = "terminal") {
    let r, body;
    try {
      r = await fetch("/api/method/tongjianyun.tongjianyun_visual." + module + "." + action, {
        method: "POST",
        cache: "no-store",
        credentials: "same-origin",
        keepalive,
        headers: {
          "X-Frappe-CSRF-Token": window.frappe?.csrf_token || window.csrf_token || "",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ site, ...data }),
        signal: !keepalive && window.AbortSignal?.timeout ? AbortSignal.timeout(55000) : undefined,
      });
      body = await r.json();
    } catch {
      throw Error("网络中断或响应超时，请先核对采集记录，再重新启动。");
    }
    if (!r.ok || body.exc || body.exc_type) {
      let message;
      try {
        message = JSON.parse(JSON.parse(body._server_messages).at(-1)).message;
      } catch {}
      throw Error(
        message ||
          (r.status === 429 ? "操作过快，请稍后重试。" : "操作未完成，请核对登录状态、授权和终端设置。"),
      );
    }
    return body.message;
  }
  function clearBadge() {
    expiry = 0;
    version++;
    show("badge", false);
    $("digits").textContent = "";
    $("qr").width = 0;
  }
  function tick() {
    $("clock").textContent = sourceTime
      ? new Date(siteMillis()).toLocaleString("zh-CN", { hour12: false, timeZone: sourceTime.zone })
      : "正在校时";
    if (expiry) {
      const seconds = Math.ceil((expiry - Date.now()) / 1000);
      if (seconds <= 0) {
        clearBadge();
        note("动态码已过期，请重新出示。", true);
      } else $("expiry").textContent = direction + " · " + seconds + " 秒后失效 · 仅用一次";
    }
  }
  const icons = {
    code: "M3 8V3h5M16 3h5v5M21 16v5h-5M8 21H3v-5M3 12h18M8 7v2M12 7v2M16 7v2M8 15v2M12 15v2M16 15v2",
    fixed: "M4 6h11v12H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2ZM15 10l7-4v12l-7-4",
    meal: "M14 8a4 4 0 1 1-8 0a4 4 0 1 1 8 0ZM2 21v-2a5 5 0 0 1 5-5h5a5 5 0 0 1 5 5v2M17 4a4 4 0 0 1 0 8M19 15q3 1 3 6",
    patrol: "M12 2l9 4v6q-1 7-9 10Q4 19 3 12V6ZM8 12l3 3 5-6",
  };
  const fixes = {
    rules: "登记授权",
    privacy: "授权设置",
    cameras: "设置点位",
    usage: "服务状态",
    devices: "管理终端",
    schedule: "核验时段",
    patrol: "巡检策略",
  };
  let checkId = 0,
    ready = false,
    fixedDirection = "",
    closing = false;
  const selectedDirection = () => (mode === "fixed" ? fixedDirection : direction);
  function updateStart() {
    $("start").disabled =
      closing || !ready || !$("device").value || (mode !== "code" && !$("consent").checked);
  }
  let settings = null;
  const members = () => settings.people.filter((p) => p.valid);
  function settingsNote(text, error = false) {
    $("settingsNote").textContent = text;
    $("settingsNote").classList.toggle("warn", error);
    show("settingsNote", !!text);
    $("settingsTitle").scrollIntoView({ block: "start" });
  }
  function settingsPage(grant, text = "") {
    show("grantForm", grant);
    show("policyForm", !grant);
    $("grantTab").setAttribute("aria-pressed", grant);
    $("policyTab").setAttribute("aria-pressed", !grant);
    settingsNote(text);
  }
  function updateGrantButton() {
    const member = settings?.people.find((p) => p.id === $("staffMember").value);
    show("withdraw", !!member?.until);
    $("grantSave").textContent = member?.until ? "更新授权并继续" : "登记授权并继续";
    $("grantSave").disabled = !member || (!member.valid && members().length >= settings.limit);
  }
  function clearGrant() {
    $("grantProof").value = $("grantDate").value = "";
    $("grantConfirm").checked = false;
    updateGrantButton();
  }
  function timeHint() {
    const start = $("staffFrom").value,
      end = $("staffTo").value;
    const clock = new Date(siteMillis()).toLocaleTimeString("en-GB", {
      timeZone: sourceTime.zone,
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    });
    const inside = start < end ? start <= clock && clock < end : clock >= start || clock < end;
    $("timeHint").textContent =
      !start || !end
        ? "请填写采集时段。"
        : start === end
          ? "开始和结束时间不可相同。"
          : "每天 " +
            start +
            " 至" +
            (start > end ? "次日 " : " ") +
            end +
            " · 当前 " +
            clock +
            (inside ? " 在时段内" : " 不在时段内，保存后仍需等待");
  }
  function clearSettings() {
    settings = null;
    $("staffMember").replaceChildren();
    $("staffSummary").textContent = "";
    $("policyConfirm").checked = $("channelConfirm").checked = false;
    $("policyProof").value = $("policyDate").value = "";
    clearGrant();
    show("videoSettings", false);
  }
  async function readSettings(device, page, text) {
    const info = await api("staff_setup", { device });
    if (active || mode !== "fixed" || device !== $("device").value) return;
    ++checkId;
    ready = false;
    $("consent").checked = false;
    note("");
    clearSettings();
    settings = { ...info, id: device };
    show("setup", false);
    show("config", false);
    show("videoSettings", true);
    const valid = members(),
      count = valid.length;
    $("settingsInfo").textContent =
      "终端 " + info.device + " · 有效授权 " + count + " 人 · 比对" + (info.enabled ? "已开启" : "未开启");
    for (const key of ["grantDate", "policyDate"]) {
      $(key).min = info.today;
      $(key).max = info.latest;
    }
    $("staffMember").replaceChildren(
      new Option(info.people.length ? "请选择教职工" : "暂无在职教职工", ""),
      ...info.people.map(
        (p) =>
          new Option(
            p.label + " · " + p.id + (p.valid ? " · 至 " + p.until : p.until ? " · 已过期" : " · 未授权"),
            p.id,
          ),
      ),
    );
    clearGrant();
    show("grantEntry", !!info.people.length);
    show("toPolicy", count > 0);
    $("staffDir").value = info.direction;
    $("staffFrom").value = info.start;
    $("staffTo").value = info.end;
    timeHint();
    $("areaDetails").open = false;
    $("staffArea").textContent =
      "左、上、宽、高（%） · 检测区 " +
      info.area.join(" / ") +
      " · 遮挡区 " +
      (info.masks.map((m) => m.join(" / ")).join("，") || "无") +
      "。调整范围请在视觉核验中心操作。";
    $("staffScope").textContent =
      "费用按实际调用计，现有预算 " +
      info.daily +
      " 元/日、" +
      info.monthly +
      " 元/月。此备案适用于本食堂" +
      (info.shared.length ? "，同时涉及 " + info.shared.join("、") : "当前点位") +
      "。";
    $("staffSummary").textContent = !count
      ? "请先到第 1 步登记人员授权。"
      : count > info.limit
        ? "有效授权超过 " + info.limit + " 人，请先核对名单。"
        : "已授权 " + count + " 人 · " + valid.map((p) => p.label).join("、");
    if (!info.service) $("staffSummary").textContent += " · 请检查 Flow 中的 DeepSeek 服务。";
    $("policySave").disabled = !count || count > info.limit || !info.service;
    settingsPage(page === "rules" || (!count && page === "auto"), text);
  }
  function openSettings(page = "auto") {
    if (active || mode !== "fixed" || !$("device").value || closing || settings) return;
    return lock(() => readSettings($("device").value, page, ""));
  }
  async function leaveSettings(message = "") {
    clearSettings();
    await config();
    if (message) note(message);
  }
  function saveSettings(action, data) {
    if (!settings || document.hidden) return;
    return lock(async () => {
      const { id: device, revision } = settings;
      let saved = false;
      for (const id of ["grantSave", "withdraw", "policySave", "quitSettings"]) $(id).disabled = true;
      try {
        await api("configure_staff", { device, revision, action, data });
        saved = true;
        if (action === "enable") {
          await leaveSettings("视频比对已启用。请按页面检查结果，在允许时段核对名单后开镜。");
        } else {
          const granted = action === "grant";
          await readSettings(
            device,
            granted ? "privacy" : "rules",
            granted
              ? "授权已登记。可返回第 1 步继续添加，或核对时段和园方备案后启用。"
              : "授权已撤回，请清除该人员的参考照。",
          );
        }
      } catch (err) {
        if (saved) return leaveSettings("设置已保存，请重新检查。");
        settingsNote(err.message, true);
      } finally {
        $("quitSettings").disabled = $("withdraw").disabled = false;
        if (!saved) {
          updateGrantButton();
          $("policySave").disabled =
            !members().length || members().length > settings.limit || !settings.service;
        }
      }
    });
  }
  $("editVideo").onclick = () => openSettings();
  $("quitSettings").onclick = () => lock(() => leaveSettings());
  $("staffMember").onchange = clearGrant;
  $("grantTab").onclick = () => settingsPage(true);
  $("policyTab").onclick = $("toPolicy").onclick = () => settingsPage(false);
  $("staffFrom").onchange = $("staffTo").onchange = timeHint;
  $("grantForm").onsubmit = (event) => {
    event.preventDefault();
    return saveSettings("grant", {
      employee: $("staffMember").value,
      proof: $("grantProof").value.trim(),
      until: $("grantDate").value,
      confirm: $("grantConfirm").checked,
    });
  };
  $("withdraw").onclick = () => {
    const person = settings.people.find((p) => p.id === $("staffMember").value);
    if (
      person?.until &&
      window.confirm("确认撤回 " + person.label + " 的视频比对授权？将使当前比对会话失效。")
    )
      return saveSettings("withdraw", { employee: person.id, withdraw: true });
  };
  $("policyForm").onsubmit = (event) => {
    event.preventDefault();
    return saveSettings("enable", {
      direction: $("staffDir").value,
      start: $("staffFrom").value,
      end: $("staffTo").value,
      proof: $("policyProof").value.trim(),
      until: $("policyDate").value,
      approved: $("policyConfirm").checked,
      staff: $("channelConfirm").checked,
    });
  };
  function listIssues(items) {
    $("issues").replaceChildren();
    show("checks", items.length > 0);
    if (!items.length) return;
    $("checkTitle").textContent = modes[mode] + "暂不可用";
    for (const issue of items) {
      const li = document.createElement("li"),
        description = document.createElement("span");
      description.textContent = issue.message;
      li.append(description);
      if (mode === "fixed" && ["rules", "privacy", "cameras"].includes(issue.page)) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = fixes[issue.page] + " ›";
        button.onclick = () => openSettings(issue.page);
        li.append(button);
      } else if (Object.hasOwn(fixes, issue.page)) {
        const link = document.createElement("a");
        const route = issue.page === "patrol" ? "ai-patrol/policy" : "ai-visual/" + issue.page;
        link.href = "/desk/" + route + "?terminal_site=" + encodeURIComponent(site);
        link.textContent = fixes[issue.page];
        link.target = "_blank";
        link.rel = "noopener";
        li.append(link);
      }
      $("issues").append(li);
    }
  }
  async function preflight() {
    const seq = ++checkId,
      device = $("device").value;
    ready = false;
    fixedDirection = "";
    $("consent").checked = false;
    for (const k of ["checks", "fallback", "start", "planLine", "approval"]) show(k, false);
    show("videoActions", mode === "fixed");
    $("editVideo").disabled = !device || closing;
    show("tryLens", mode === "fixed");
    show("directions", mode === "code" || mode === "self");
    updateStart();
    if (mode === "self") return;
    if (closing) {
      $("tip").textContent = "正在关闭原会话…";
      return;
    }
    if (!device) {
      $("tip").textContent = "登记终端后可以使用扫码考勤。视频功能需要单独配置。";
      return;
    }
    $("tip").textContent = "正在检查终端…";
    let result;
    try {
      result = await api("preflight", { device, mode });
    } catch (err) {
      result = { issues: [{ message: err.message }] };
    }
    if (seq !== checkId || active || device !== $("device").value) return;
    if (!Array.isArray(result?.issues)) result = { issues: [{ message: "未能确认点位状态，请重新检查。" }] };
    calibrate(result.clock);
    if (mode === "fixed" && !result.direction && !result.issues.length)
      result.issues.push({ message: "请先指定入岗或离岗方向", page: "cameras" });
    if (mode === "fixed" && result.direction) {
      fixedDirection = result.direction;
      $("boundDir").textContent = "仅" + fixedDirection;
      $("period").textContent = result.window;
      show("planLine", true);
    }
    $("editVideo").disabled = result.issues.some((v) => v.page === "devices");
    listIssues(result.issues);
    ready = !result.issues.length;
    show("approval", ready && mode !== "code");
    show("start", ready);
    show("fallback", !ready && mode === "fixed" && !result.issues.some((v) => v.page === "devices"));
    $("tip").textContent = ready
      ? tips[mode]
      : mode === "fixed" && !$("fallback").hidden
        ? "今天可先扫码考勤，无需人脸授权。"
        : "修改设置后请重新检查。";
    updateStart();
  }
  function config() {
    clearBadge();
    show("config", true);
    show("self", mode === "self");
    show("storeLink", mode === "fixed");
    $("storeLink").href = "/desk/ai-visual/storage?terminal_site=" + encodeURIComponent(site);
    show("setup", mode !== "self");
    for (const el of document.querySelectorAll("[data-dir]"))
      el.setAttribute("aria-pressed", el.dataset.dir === direction);
    for (const el of document.querySelectorAll("[data-mode]"))
      el.setAttribute("aria-pressed", el.dataset.mode === mode);
    $("start").textContent = mode === "fixed" ? "核对授权名单" : "启动" + modes[mode];
    $("tip").textContent = "请核对学校、食堂和签到方向。";
    $("foot").textContent = mode === "self" ? "由其他负责人核实后生效。" : "仅前台运行 · 不录音 · 断网不补传";
    note(mode === "self" ? "动态码与当前学校、食堂和方向绑定。" : "");
    return preflight();
  }
  $("consent").onchange = updateStart;
  $("device").onchange = () => {
    if (!active) config();
  };
  $("recheck").onclick = () => {
    if (!active && !running) config();
  };
  $("fallback").onclick = () => {
    if (!active && !running) {
      if (fixedDirection) direction = fixedDirection;
      mode = "code";
      config();
    }
  };
  async function load(selected) {
    if (!site || (!company && mode === "self")) throw Error("请从移动工作台选择学校和食堂后进入。");
    $("back").href = "/mobile_work?" + new URLSearchParams({ company, canteen: site });
    if (mode === "self") {
      const own = await api("personal_context", { company });
      calibrate(own.clock, true);
      $("place").textContent = company + " · " + own.title;
      document.querySelector("#tp h1").textContent = modes.self;
      config();
      return;
    }
    const data = await api("options");
    calibrate(data.clock, !selected);
    if (company && company !== data.company) throw Error("学校不匹配，请从移动工作台重新进入。");
    $("place").textContent = data.company + " · " + data.title;
    $("back").href = "/mobile_work?" + new URLSearchParams({ company: data.company, canteen: site });
    if (mode === "patrol" && !data.patrol) mode = "code";
    $("modes").replaceChildren();
    for (const [key, title] of Object.entries(modes)) {
      if (key === "self" || (key === "patrol" && !data.patrol)) continue;
      const b = document.createElement("button");
      b.innerHTML =
        '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="' +
        icons[key] +
        '"/></svg><span>' +
        title +
        "</span>";
      b.dataset.mode = key;
      b.onclick = () => {
        if (!running && !active) {
          mode = key;
          config();
        }
      };
      $("modes").append(b);
    }
    $("device").replaceChildren(
      ...data.devices.map((d) => new Option(d.label + (d.online ? " · 使用中" : ""), d.id)),
    );
    if (selected) $("device").value = selected;
    else if (data.devices.some((d) => !d.online)) $("device").value = data.devices.find((d) => !d.online).id;
    $("register").open = !data.devices.length;
    await config();
  }
  async function lock(fn) {
    if (running) return;
    running = true;
    try {
      await fn();
    } catch (e) {
      note(e.message, true);
    } finally {
      running = false;
    }
  }
  for (const el of document.querySelectorAll("[data-dir]"))
    el.onclick = () => {
      if (!running && !active) {
        direction = el.dataset.dir;
        config();
      }
    };
  $("add").onclick = () =>
    lock(async () => {
      const id = await api("manage", {
        action: "register",
        label: $("label").value.trim(),
        zone: $("zone").value.trim(),
      });
      $("label").value = $("zone").value = "";
      await load(id);
      if (mode === "code") note("已登记，可以启动扫码考勤。");
    });
  $("newcode").onclick = () =>
    lock(async () => {
      clearBadge();
      const v = version;
      const result = await api("personal", { action: "code", company, direction });
      if (v !== version || document.hidden) return;
      const qr = $("qr"),
        matrix = result.matrix;
      qr.width = qr.height = (matrix.length + 8) * 8;
      const g = qr.getContext("2d");
      g.fillStyle = "white";
      g.fillRect(0, 0, qr.width, qr.height);
      g.fillStyle = "black";
      matrix.forEach((line, y) =>
        line.forEach((val, x) => {
          if (val === 1) g.fillRect((x + 4) * 8, (y + 4) * 8, 8, 8);
        }),
      );
      $("digits").textContent = result.code;
      expiry = Date.now() + result.ttl * 1000;
      show("badge", true);
      tick();
      note("请向本校终端出示动态码。请勿转发。");
    });
  $("sign").onclick = () =>
    lock(async () => {
      if (!window.confirm("确认提交本人" + direction + "申请？需由其他负责人核实。")) return;
      clearBadge();
      const result = await api("personal", { action: "sign", company, direction });
      note(result.status);
    });
  let ownUrl,
    ownTimer,
    ownSeq = 0;
  function clearMine() {
    ownSeq++;
    clearTimeout(ownTimer);
    if (ownUrl) URL.revokeObjectURL(ownUrl);
    ownUrl = null;
    $("myPlayer").replaceChildren();
    show("myPlayer", false);
  }
  async function readOwn(source, kind) {
    clearMine();
    const seq = ownSeq;
    const result = await api("read", { source, company, kind, purpose: "mine" }, false, "media");
    if (document.hidden || seq !== ownSeq) return;
    const clip = kind === "video";
    const player = document.createElement(clip ? "video" : "img");
    if (clip) {
      player.muted = true;
      player.controls = player.playsInline = true;
      player.setAttribute("controlslist", "nodownload");
      player.disablePictureInPicture = true;
    } else player.alt = "本人考勤抓拍";
    ownUrl = URL.createObjectURL(
      new Blob([Uint8Array.from(atob(result.data), (x) => x.charCodeAt(0))], {
        type: clip ? "video/mp4" : "image/jpeg",
      }),
    );
    player.src = ownUrl;
    const hide = document.createElement("button");
    hide.textContent = "关闭预览";
    hide.onclick = clearMine;
    $("myPlayer").replaceChildren(player, hide);
    show("myPlayer", true);
    $("myPlayer").scrollIntoView({ block: "nearest" });
    ownTimer = setTimeout(clearMine, result.ttl * 1000);
  }
  $("mine").onclick = () =>
    lock(async () => {
      if (mode !== "self") return;
      clearMine();
      const seq = ownSeq;
      const rows = await api("mine", { company }, false, "media");
      if (document.hidden || seq !== ownSeq) return;
      $("mineList").replaceChildren();
      show("mineList", true);
      if (!rows.length) $("mineList").textContent = "暂无经其他负责人确认通行且仍在留存期内的影像。";
      for (const row of rows) {
        const group = document.createElement("div");
        group.textContent = row.captured + " · " + row.direction;
        for (const kind of Object.keys(row.media)) {
          const b = document.createElement("button");
          b.textContent = kind === "video" ? "回放" : "照片";
          b.onclick = () => lock(() => readOwn(row.source, kind));
          group.append(b);
        }
        $("mineList").append(group);
      }
    });
  const valid = (s) => s === active && !document.hidden && navigator.onLine;
  const session = (s) => ({ device: s.device, token: s.token });
  function discardFrame(s, resume = true) {
    clearTimeout(s.frameTimer);
    clearInterval(s.previewTimer);
    clearInterval(s.countdown);
    if (s.auto && s.pending) s.awaitEmpty = true;
    s.pending = null;
    $("still").removeAttribute("src");
    show("reviewFrame", false);
    show("preview", true);
    if (resume && active === s && video.srcObject && video.paused)
      video.play().catch(() => {
        if (active === s && video.paused) stop("相机已暂停，请重新开启。", true);
      });
    show("lensRow", true);
    show("capture", !s.localOnly && mode === "fixed");
  }
  function reviewFrame(s, payload, at) {
    s.pending = { ...payload, at };
    $("still").src = "data:image/jpeg;base64," + payload.shot;
    show("preview", false);
    show("lensRow", false);
    show("capture", false);
    show("reviewFrame", true);
    $("sendHint").textContent =
      (payload.clip
        ? "匹配后保存 3 秒无声视频和照片。"
        : s.retain === "photo"
          ? "匹配后保存照片。"
          : "仅保存结果。") + "请确认只有一名已授权教职工。仅关键帧及参考照发送给 DeepSeek。";
    if (payload.clip) {
      let n = 0;
      s.previewTimer = setInterval(() => {
        if (s.pending) $("still").src = "data:image/jpeg;base64," + payload.clip[n++ % payload.clip.length];
      }, 125);
    }
    if (s.auto) {
      let left = 3;
      const hint = () => note("请检查画面，" + left + " 秒后自动提交。误拍请点放弃。", true);
      hint();
      s.countdown = setInterval(() => {
        if (--left > 0) hint();
      }, 1000);
      const pending = s.pending;
      s.frameTimer = setTimeout(() => {
        if (valid(s) && s.pending === pending) $("sendFrame").onclick();
      }, 3000);
      return;
    }
    note("画面尚未发送，请在 30 秒内确认。");
    s.frameTimer = setTimeout(() => {
      if (active !== s || !s.pending) return;
      discardFrame(s);
      note("确认超时，画面已丢弃，请重新采集。");
    }, 30000);
  }
  $("discard").onclick = () => {
    if (!active?.pending) return;
    discardFrame(active);
    note("已放弃，未上传画面。请保持空场后重新采集。");
  };
  $("sendFrame").onclick = () =>
    lock(async () => {
      const s = active;
      if (!s || s.localOnly || !s.pending || !valid(s) || mode !== "fixed") return;
      const payload = s.pending;
      discardFrame(s);
      if (siteMillis() / 1000 - payload.at > 31) return note("画面已过期，请重新采集。", true);
      try {
        $("capture").disabled = true;
        await submit(s, {
          ...payload,
          id: id(),
          request: s.plan.request || "",
          scene: s.plan.scene,
          gallery: s.gallery,
          retain: s.retain || "off",
          automatic: !!s.auto,
        });
      } catch (err) {
        if (active === s) stop(err.message, true);
      } finally {
        $("capture").disabled = false;
      }
    });
  function closeLens(s) {
    discardFrame(s, false);
    s.lens++;
    media.close(video);
    s.empty = null;
    s.baseline = null;
    s.armed = false;
    s.awaitEmpty = false;
    s.autoRunning = false;
    s.clearFrames = 0;
    show("sessionInfo", false);
    s.detector = null;
    show("scene", false);
  }
  function stop(reason = "终端已暂停，镜头已关闭。", warn = false) {
    clearBadge();
    const s = active;
    if (!s) return;
    active = null;
    closeLens(s);
    clearInterval(s.timer);
    clearInterval(s.beat);
    s.wake?.release().catch(() => {});
    window.speechSynthesis?.cancel();
    $("photos").value = "";
    $("people").replaceChildren();
    $("code").value = "";
    s.gallery = {};
    $("photos").onchange = null;
    s.plan = null;
    if (s.token) {
      closing = true;
      api("heartbeat", { ...session(s), stop: 1 }, true)
        .catch(() => {})
        .finally(() => {
          closing = false;
          if (!active) preflight();
        });
    }
    $("lastReceipt").textContent = "";
    show("lastReceipt", false);
    $("retain").checked = $("automatic").checked = false;
    show("live", false);
    config();
    note(reason, warn);
  }
  for (const event of ["pagehide", "offline"])
    window.addEventListener(event, () =>
      stop(event === "offline" ? "已断网，已关闭镜头。请人工登记。" : "已离开页面，请重新启动。", true),
    );
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      clearMine();
      $("mineList").replaceChildren();
      show("mineList", false);
    }
    // Some phones hide the page while the system file picker is open.
    // During reference selection the camera has not been requested yet.
    if (active && !$("reference").hidden && !video.srcObject && mode === "fixed") {
      if (!document.hidden) heartbeat(active);
      return;
    }
    if (document.hidden) stop("页面已切到后台，采集已暂停。");
    else if (!active && !running && mode !== "self" && !$("setup").hidden) config();
  });
  $("pause").onclick = () => stop(active?.localOnly ? "试镜已结束，镜头已关闭。" : undefined);
  async function heartbeat(s) {
    if (!valid(s) || s.pinging) return;
    s.pinging = true;
    try {
      const next = await api("heartbeat", session(s));
      if (!valid(s)) return;
      if (
        (mode === "fixed" &&
          (next.retention?.mode !== s.plan.retention?.mode ||
            next.retention?.automatic !== s.plan.retention?.automatic)) ||
        next.revision !== s.plan.revision ||
        JSON.stringify(next.refs) !== JSON.stringify(s.plan.refs)
      )
        return stop("授权、策略或名单有变化，请重新核对。", true);
      calibrate(next.clock);
      s.plan = next;
      if (next.wait != null) s.next = Date.now() + next.wait * 1000;
      if (next.motion_wait != null) s.afterMotion = Date.now() + next.motion_wait * 1000;
    } catch (e) {
      if (s === active) stop(e.message, true);
    } finally {
      s.pinging = false;
    }
  }
  function refreshCounts(s) {
    $("counts").textContent = "本次已收 " + s.count + " · 需核对 " + s.issues;
  }
  function receipt(s, result) {
    if (!valid(s)) return;
    if (!result.repeat) s.count++;
    if (result.issue) s.issues++;
    refreshCounts(s);
    note(result.status, !!result.issue, true);
    if (mode === "fixed") {
      clearTimeout(s.hideResult);
      show("lastReceipt", true);
      $("lastReceipt").textContent = result.label
        ? "候选 " +
          result.label +
          " · " +
          result.score +
          " 分 · " +
          result.captured.slice(11) +
          " · 今日已识别 " +
          result.total +
          " 人"
        : result.status;
      s.hideResult = setTimeout(() => {
        if (active === s) {
          $("lastReceipt").textContent = "";
          show("lastReceipt", false);
        }
      }, 8000);
    }
  }
  function refs(s) {
    show("reference", true);
    $("ready").disabled = true;
    const pref = s.plan.retention || { mode: "off" };
    $("retain").checked = $("automatic").checked = false;
    show("autoChoice", !!pref.automatic);
    show("saveChoice", pref.mode !== "off");
    $("retention").textContent = pref.missing
      ? "还有 " + pref.missing + " 人缺少新增授权。本次仅逐次确认、保留结果。"
      : pref.supported === false
        ? "视频编码不可用，本次仅保留结果。"
        : "未勾选时逐次确认，仅保留结果。";
    $("retainText").textContent =
      "本次保存照片 " +
      pref.photo +
      " 天" +
      (pref.mode === "video" ? "，另存 3 秒无声视频 " + pref.video + " 天" : "") +
      "。仅限授权单人入镜。";
    const people = s.plan.people;
    function update() {
      const count = Object.keys(s.gallery).length;
      $("ready").disabled = count !== people.length;
      note("已核对参考照 " + count + " / " + people.length + "，请逐人核实。");
    }
    async function assign(person, file) {
      delete s.gallery[person.ref];
      update();
      const item = $("ref-" + person.ref);
      item.textContent = person.label + " · " + person.id;
      if (!file) return;
      const encoded = await media.reference(file);
      if (!valid(s)) return;
      if (Object.values(s.gallery).includes(encoded)) throw Error("参考照片重复，请核实。");
      s.gallery[person.ref] = encoded;
      item.textContent += " · 已选";
      update();
    }
    for (const person of people) {
      const label = document.createElement("label"),
        span = document.createElement("span"),
        input = document.createElement("input");
      span.id = "ref-" + person.ref;
      span.textContent = person.label + " · " + person.id;
      input.type = "file";
      input.accept = "image/*";
      input.onchange = () => lock(() => assign(person, input.files[0]));
      label.append(span, input);
      $("people").append(label);
    }
    $("photos").onchange = () =>
      lock(async () => {
        for (const file of $("photos").files) {
          if (!valid(s)) return;
          const id = file.name.replace(/\.[^.]+$/, ""),
            p = people.find((k) => k.id === id || k.ref === id);
          if (p) await assign(p, file);
        }
        update();
      });
    update();
  }

  async function camera(s) {
    closeLens(s);
    const turn = s.lens,
      ok = () => valid(s) && turn === s.lens;
    show("manual", mode === "code");
    if (mode === "code" && !s.localOnly) {
      try {
        if (!(await BarcodeDetector.getSupportedFormats()).includes("qr_code")) throw Error();
        s.detector = new BarcodeDetector({ formats: ["qr_code"] });
      } catch {
        note("当前浏览器不支持扫码，请输入动态码。");
        return;
      }
    }
    try {
      show("scene", true);
      show("capture", false);
      $("lens").textContent = "正在打开摄像头…";
      await media.open(video, s.facing, ok, () => {
        if (ok()) stop("镜头连接已中断，采集已暂停。", true);
      });
      if (!ok()) return;
      $("lens").textContent = "镜头开启 · 无录音" + (s.wake ? " · 常亮" : "");
      show("capture", !s.localOnly && mode !== "code" && mode !== "patrol");
      if (s.localOnly) {
        note("仅在本机预览。不会拍照、上传或登记考勤。");
        return;
      }
      if (mode === "fixed") {
        show("sessionInfo", true);
        $("sessionInfo").textContent =
          (s.auto ? "值守连续 · " : "逐次确认 · ") +
          (s.retain === "video" ? "照片及3秒无声视频" : s.retain === "photo" ? "保存照片" : "仅保存结果");
      }
      $("capture").textContent =
        mode === "meal"
          ? "无人入镜，标定空场"
          : s.auto
            ? "确认空场，启动连续采集"
            : "已核实单人授权，等候入镜";
      note(
        {
          code: "请出示签到码，或手动输入。",
          fixed: "请先保持空场，每次由值守人员确认后再请一人入镜。",
          meal: "请确认画面内无人，保持手机固定。",
          patrol: "已开启巡检，按授权策略采集。",
        }[mode],
      );
      $("pause").scrollIntoView({ block: "start" });
    } catch (e) {
      if (!ok()) return;
      closeLens(s);
      const msg =
        e.name === "NotAllowedError"
          ? "未获得相机权限，请允许当前应用和网站使用相机。iPhone 可改用 Safari 打开本页。"
          : "无法开启相机，请关闭其他相机应用。若在微信内，请点右上角菜单，在 Safari 中打开本页。";
      if (mode === "code") note(msg + "可输入动态码。", true);
      else stop(msg, true);
    }
  }
  $("tryLens").onclick = () =>
    lock(async () => {
      if (active || document.hidden || mode !== "fixed") return;
      if (!navigator.onLine) throw Error("当前网络不可用，请恢复连接后试镜。");
      ++checkId;
      const s = (active = { localOnly: true, facing: "user", lens: 0 });
      show("setup", false);
      show("config", false);
      show("live", true);
      show("liveInfo", false);
      show("reference", false);
      $("caption").textContent = "本机试镜 · 不上传";
      $("pause").textContent = "结束试镜";
      note("请将镜头对准空场，检查画面范围。");
      await camera(s);
    });
  $("start").onclick = () =>
    lock(async () => {
      if (active || document.hidden || !ready || closing) return;
      if (!navigator.onLine) throw Error("网络不可用，请改用人工登记。");
      if (mode !== "code" && !$("consent").checked) throw Error("请先核对告知、授权和采集范围。");
      const s = (active = {
        device: $("device").value,
        facing: mode === "fixed" ? "user" : "environment",
        gallery: {},
        count: 0,
        issues: 0,
        lens: 0,
      });
      try {
        const result = await api("start", {
          device: s.device,
          mode,
          direction: selectedDirection(),
          consent: +$("consent").checked,
        });
        s.token = result.token;
        if (!valid(s)) {
          api("heartbeat", { ...session(s), stop: 1 }).catch(() => {});
          return;
        }
        calibrate(result.clock);
        s.plan = result.plan;
        s.afterMotion = Date.now() + (s.plan.motion_wait || 0) * 1000;
        s.next = Date.now() + (s.plan.wait || 0) * 1000;
        show("setup", false);
        show("config", false);
        show("live", true);
        show("manual", false);
        show("reference", false);
        show("liveInfo", true);
        $("pause").textContent = "暂停并退出";
        $("caption").textContent =
          modes[mode] + (["fixed", "code"].includes(mode) ? " · " + selectedDirection() : "");
        refreshCounts(s);
        s.beat = setInterval(() => heartbeat(s), 20000);
        s.timer = setInterval(() => work(s), 420);
        navigator.wakeLock
          ?.request("screen")
          .then((w) => {
            if (valid(s)) s.wake = w;
            else w.release();
          })
          .catch(() => {});
        if (mode === "fixed") refs(s);
        else await camera(s);
      } catch (e) {
        if (s === active) stop(e.message, true);
      }
    });
  $("ready").onclick = () =>
    lock(async () => {
      const s = active;
      if (!s || !valid(s) || Object.keys(s.gallery).length !== s.plan.refs.length) return;
      if (s.pinging) {
        note("正在复核授权，请稍后再开启。");
        return;
      }
      await heartbeat(s);
      if (!valid(s)) return;
      s.auto = !!(s.plan.retention?.automatic && $("automatic").checked);
      s.retain = $("retain").checked ? s.plan.retention?.mode || "off" : "off";
      show("reference", false);
      $("photos").value = "";
      $("people").replaceChildren();
      await camera(s);
    });
  $("flip").onclick = () =>
    lock(async () => {
      const s = active;
      if (!s || s.busy || s.pending) return;
      s.facing = s.facing === "environment" ? "user" : "environment";
      await camera(s);
    });
  async function scan(s, code) {
    if (!valid(s) || s.busy) return;
    s.busy = true;
    s.recent = code;
    try {
      receipt(s, await api("scan", { ...session(s), code }));
    } catch (e) {
      if (valid(s)) note(e.message, true);
    } finally {
      s.busy = false;
    }
  }
  $("scan").onsubmit = (e) => {
    e.preventDefault();
    const code = $("code").value.trim().toUpperCase();
    if (active && !active.busy) {
      $("code").value = "";
      scan(active, code);
    }
  };
  const id = () =>
    Array.from(crypto.getRandomValues(new Uint8Array(16)), (x) => x.toString(16).padStart(2, "0")).join("");
  const sample = (s) => media.gray(media.frame(video, s.plan.plan || s.plan, 256));
  $("capture").onclick = () => {
    const s = active;
    if (!s || s.localOnly || !valid(s) || s.busy || s.pending || running) return;
    try {
      if (mode === "meal") {
        s.empty = sample(s);
        $("capture").textContent = "重新标定空场";
        note("已标定。有人就餐后将按策略采集轮廓。");
        return;
      }
      if (s.auto) {
        s.autoRunning = !s.autoRunning;
        s.awaitEmpty = false;
        s.armed = s.autoRunning;
        s.baseline = s.autoRunning ? sample(s) : null;
        $("capture").textContent = s.autoRunning ? "暂停连续采集" : "确认空场，启动连续采集";
        note(
          s.autoRunning ? "连续采集中，请已授权人员逐人入镜，待提示后离开。" : "已暂停连续采集，镜头仍开启。",
        );
        return;
      }
      if (Date.now() < s.next) {
        note("请稍候 " + Math.ceil((s.next - Date.now()) / 1000) + " 秒再采集。");
        return;
      }
      s.armed = !s.armed;
      s.baseline = s.armed ? sample(s) : null;
      s.armUntil = Date.now() + 30000;
      $("capture").textContent = s.armed ? "取消本次等候" : "已核实单人授权，等候入镜";
      note(
        s.armed ? "请一人入镜，停留一秒。30 秒无变化将自动取消。" : "已取消，请保持空场。",
        false,
        s.armed,
      );
    } catch (e) {
      note(e.message, true);
    }
  };
  async function submit(s, data) {
    if (s.localOnly || !valid(s)) return;
    note("正在处理，请稍候…");
    const result = await api("submit", { ...session(s), packet: { revision: s.plan.revision, ...data } });
    if (!valid(s)) return;
    receipt(s, result);
    if (mode === "patrol") {
      if (data.kind === "定时") s.next = Date.now() + s.plan.plan.interval * 1000;
    } else {
      s.next = Date.now() + 6000;
      await heartbeat(s);
    }
  }
  async function patrol(s) {
    const plan = s.plan.plan,
      job = s.plan.jobs?.find((x) => !s.sent?.has(x.id + x.review));
    const now = Date.now();
    let kind = job ? (job.review ? "复拍" : "手动") : "定时";
    if (!job && now < s.next) {
      if (!plan.motion || now < s.afterMotion) return;
      const frame = sample(s),
        changed = s.baseline && media.movement(s.baseline, frame) > 0.08;
      s.baseline = frame;
      if (!changed) return;
      kind = "变化";
      s.afterMotion = now + plan.motion_gap * 1000;
    }
    const frames = [],
      at = [];
    for (let i = 0; i < (job?.review ? 2 : 1); i++) {
      if (i) await media.pause(1250);
      if (!valid(s)) return;
      at.push(new Date(siteMillis()).toISOString());
      frames.push((await media.burst(video, plan, () => valid(s))).shot);
    }
    await submit(s, { kind, frames, at, id: job?.id || id() });
    if (job) {
      s.sent ??= new Set();
      s.sent.add(job.id + job.review);
    }
  }
  async function work(s) {
    if (
      s.localOnly ||
      !valid(s) ||
      s.busy ||
      s.pending ||
      running ||
      !video.srcObject ||
      video.readyState < 2
    )
      return;
    s.busy = true;
    try {
      if (mode === "code") {
        let codes;
        try {
          codes = await s.detector.detect(video);
        } catch {
          closeLens(s);
          note("扫码不可用，请手动输入动态码。", true);
          return;
        }
        if (!valid(s)) return;
        if (!codes.length) s.recent = null;
        const code = codes.length === 1 && /^TJY-([A-F0-9]{10})$/.exec(codes[0].rawValue)?.[1];
        if (code && code !== s.recent) {
          s.busy = false;
          await scan(s, code);
        }
        return;
      }
      if (mode === "patrol") {
        await patrol(s);
        return;
      }
      if (Date.now() < s.next) return;
      if (mode === "fixed") {
        if (s.auto && s.autoRunning && s.awaitEmpty) {
          s.clearFrames = media.movement(s.baseline, sample(s)) < 0.035 ? s.clearFrames + 1 : 0;
          if (s.clearFrames >= 3) {
            s.armed = true;
            s.clearFrames = 0;
            s.awaitEmpty = false;
            note("已恢复空场，请下一位已授权教职工入镜。", false, true);
          }
          return;
        }
        if (!s.armed) return;
        const elapsed = !s.auto && Date.now() > s.armUntil;
        if (!elapsed && media.movement(s.baseline, sample(s)) < 0.055) return;
        s.armed = false;
        if (s.auto) s.awaitEmpty = true;
        else $("capture").textContent = "已核实单人授权，等候入镜";
        if (elapsed) {
          note("未检测到入镜，请重新确认。");
          return;
        }
        await media.pause(450);
        if (!valid(s)) return;
        if (media.movement(s.baseline, sample(s)) < 0.055) {
          note("未停留，请重新确认。");
          return;
        }
        if ("FaceDetector" in window) {
          const faces = await new FaceDetector({ maxDetectedFaces: 3 }).detect(media.frame(video, s.plan));
          if (faces.length !== 1) {
            note("请单人入镜，未上传画面。", true);
            return;
          }
        }
      } else if (!s.empty || media.movement(s.empty, sample(s)) < 0.025) return;
      const at = Math.floor(siteMillis() / 1000);
      const payload = await media.burst(video, s.plan, () => valid(s), s.empty);
      if (!valid(s)) return;
      if (mode === "fixed") {
        if (s.retain === "video") {
          note("正在录制 3 秒无声片段，请单人保持在画面内。");
          payload.clip = await media.clip(video, s.plan, () => valid(s));
          if (!valid(s)) return;
          if (!payload.clip) return note("请单人入镜，片段已放弃。", true);
        }
        return reviewFrame(s, payload, at);
      }
      await submit(s, { id: id(), at, request: s.plan.request || "", scene: s.plan.scene, ...payload });
    } catch (e) {
      if (s === active) stop(e.message, true);
    } finally {
      s.busy = false;
    }
  }
  tick();
  setInterval(tick, 1000);
  lock(() => load());
})();
