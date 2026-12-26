/* The scanner resolves a label first. It never follows links or posts source documents. */
window.tjyMobileScanner = function (ui) {
  "use strict";
  const { get, btn, card, icon, e, hint, empty, q, rpc, open, fail, problem, render, tell, locked } = ui;
  let stream = null,
    timer = null,
    stamp = 0,
    result = null,
    typed = "";
  function stop() {
    stamp += 1;
    clearTimeout(timer);
    if (stream) stream.getTracks().forEach((t) => t.stop());
    stream = null;
  }
  function reset() {
    stop();
    result = null;
    typed = "";
  }
  function view() {
    const { desk } = get();
    if (!desk.features?.scan)
      return card(
        "扫一扫",
        empty("当前岗位暂无扫码作业权限。") + btn("查看可用应用", "ws.tab", "primary", "apps"),
      );
    const types = [
      ["accept", "配送批次"],
      ["inventory", "食材条码"],
      ["sample", "食品留样"],
      ["devices", "智能设备"],
      ["places", "场所检查"],
    ].filter(([k]) => desk.actions[k] || desk.features[k]);
    if (result) {
      return `<section class="mw-block"><div class="mw-scan-ok">${icon("tick")}已识别 · ${e(result.state)}</div><h2>${e(result.title)}</h2>
        <div class="mw-kv">${Object.entries(result.fields || {})
          .map(([k, v]) => `<span>${e(k)}</span><b>${e(v ?? "—")}</b>`)
          .join("")}</div>
        ${(result.rows || []).map((r) => `<article><h3>${e(r.title)}</h3>${hint(r.detail)}${hint(r.info)}</article>`).join("")}</section>
        <div class="mw-dock">${btn("继续扫码", "sc.reset") + btn(e(result.button), "sc.next", "primary")}</div>`;
    }
    return `<div class="mw-camera"><video muted playsinline autoplay id="mw-video" hidden></video>
      <div class="mw-lens"><span></span><i></i><b></b><u></u>${icon("scan")}</div>
      <div id="mw-instruction">对准二维码或食材条形码</div></div>
      <section class="mw-block mw-scan-controls"><div class="mw-duo">${btn(icon("photo") + "开启相机", "sc.start", "primary")}
      <label class="mw-file">${icon("photo")}拍照或选图<input data-extra="scanfile" type="file" accept="image/*"></label></div>
      <div class="mw-flex"><input id="mw-code" autocomplete="off" maxlength="600" placeholder="输入标签码、条码或留样单号" aria-label="标签编号" value="${e(typed)}">
      ${btn("识别", "sc.read")}</div>${hint("仅在当前食堂查找。无法使用相机时，可拍照上传或用扫码枪输入。")}</section>
      ${card("支持识别", `<div class="mw-grid">${types.map(([id, t]) => btn(`<span class="mw-symbol ${ui.ws.style(id)}">${icon(id)}</span>${t}`, "ws.open", "mw-tile", id)).join("")}</div>`)}`;
  }
  async function read(code = "", photo = "") {
    stop();
    if (!code && !photo) fail("请先扫描标签或填写编号");
    const { place } = get();
    const res = await rpc(
      "scanning.resolve",
      { company: place.company, canteen: place.canteen, code: code.trim(), photo },
      true,
    );
    if (get().place !== place) return;
    result = res;
    typed = "";
    render();
    window.scrollTo(0, 0);
  }
  async function start() {
    stop();
    const id = stamp;
    if (!navigator.mediaDevices?.getUserMedia || !window.BarcodeDetector) {
      q("[data-extra=scanfile]").click();
      return;
    }
    const video = q("#mw-video");
    let detector;
    try {
      detector = new window.BarcodeDetector();
      const media = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 } },
        audio: false,
      });
      if (!video.isConnected || id !== stamp) {
        media.getTracks().forEach((t) => t.stop());
        return;
      }
      stream = media;
      video.srcObject = media;
      video.hidden = false;
      await video.play();
      q(".mw-camera").classList.add("active");
      q("#mw-instruction").textContent = "正在识别，请将一个条码对准取景框";
      q('[data-do="sc.start"]').textContent = "关闭相机";
    } catch {
      stop();
      render();
      fail("无法开启相机，请确认权限或选择拍照识别。");
    }
    async function poll() {
      if (!stream || id !== stamp || !video.isConnected) return;
      try {
        const items = await detector.detect(video);
        if (id !== stamp) return;
        if (items.length > 1) q("#mw-instruction").textContent = "请只对准一个条码";
        else if (items[0]?.rawValue) {
          const code = items[0].rawValue;
          stop();
          render();
          await locked(() => read(code));
          return;
        }
      } catch {
        if (id !== stamp) return;
        stop();
        render();
        tell("当前设备不支持实时扫码，请改用拍照识别。");
        return;
      }
      timer = setTimeout(poll, 240);
    }
    timer = setTimeout(poll, 250);
  }
  async function click(act) {
    if (act === "reset") {
      reset();
      render();
      return;
    }
    if (act === "start") {
      if (stream) {
        stop();
        render();
        return;
      }
      return start();
    }
    if (act === "read") {
      typed = q("#mw-code").value.trim();
      return read(typed);
    }
    if (act === "next" && result) {
      const item = result;
      reset();
      return open(item.kind, item.key || "", {
        code: item.code,
        day: item.day,
        token: item.token,
        target: item.target,
        rows: !!item.target,
        place: item.place,
        placeTitle: item.title,
      });
    }
  }
  async function file(t) {
    if (!t.files[0]) return;
    stop();
    const image = await ui.compress(t.files[0]);
    t.value = "";
    await read("", image);
  }
  window.addEventListener("pagehide", stop);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && stream) {
      stop();
      render();
    }
  });
  ui.root.addEventListener("keydown", (ev) => {
    if (ev.target.id === "mw-code" && ev.key === "Enter") {
      ev.preventDefault();
      locked(() => click("read"));
    }
  });
  return { view, read, reset, stop, click, file };
};
