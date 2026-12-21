// Browser-local exercises. No Frappe, storage, business props or network transport.
(() => {
  "use strict";
  const layout = [
    ["紫外线消毒灯", "洗消间", 9, 78],
    ["高温消毒柜", "洗消间", 25, 89],
    ["食材库温湿度", "食材仓库", 51, 15],
    ["可燃气体", "热加工间", 55, 56],
    ["感烟火灾", "热加工间", 43, 43],
    ["挡鼠板", "粗加工间", 83, 17],
    ["智能电子秤", "验收入库", 14, 16],
    ["智能留样柜", "留样区", 50, 83],
    ["AI分析盒", "备餐间", 80, 51],
  ];
  function create() {
    const points = layout.map(([kind, zone, x, z], i) => ({
      id: "SIM-" + (i + 1),
      kind,
      title: kind,
      zone,
      x,
      z,
      online: true,
      state: "正常",
    }));
    const events = [];
    let ticks = 0,
      weights = 0,
      samples = 0,
      total = 0,
      alarmCount = 0,
      seq = 0;
    function log(i, detail, alarm = false, capture = false) {
      const p = points[i];
      events.unshift({
        id: ++seq,
        at: clock(),
        device: i,
        kind: p.kind,
        detail,
        stage: alarm ? "待处理" : "已记录",
        capture,
      });
      if (events.length > 200) events.pop();
    }
    const clock = () => new Date((ticks * 5 + 9 * 3600) * 1000).toISOString().slice(11, 19);
    function update() {
      const values = [
        36 + Math.floor(ticks / 12) + " min",
        93 + Math.floor(ticks / 12) + " min",
        (18 + Math.sin(ticks) * 1.7).toFixed(1) + " ℃ · " + (56 + (ticks % 8)) + "% RH",
        (points[3].state === "告警" ? "24" : "3") + " %LEL",
        alarmCount + " 次",
        248 + Math.floor(ticks / 12) + " min",
        total.toFixed(2) + " kg 累计",
        samples + " 份 · " + (4 + Math.cos(ticks) * 0.8).toFixed(1) + " ℃",
        points[8].state === "告警" ? "模拟抓拍" : "识别运行中",
      ];
      points.forEach((p, i) => {
        if (p.online) {
          p.value = values[i];
          p.at = clock();
        }
        p.color = p.online ? (p.state === "告警" ? "#ff7045" : "#31f4bd") : "#97a9be";
      });
    }
    function act(key, index = 0) {
      let i = Number(index);
      if (key === "tick") {
        ticks++;
        update();
        return;
      }
      if (key === "weigh") i = 6;
      if (key === "sample") i = 7;
      if (key === "capture") i = 8;
      if (key === "gas") i = 3;
      if (key === "smoke") i = 4;
      const p = points[i];
      if (key === "link") {
        p.online = !p.online;
        p.state = p.online ? "正常" : "离线";
        log(i, p.online ? "恢复连接" : "模拟断线", !p.online);
      } else if (!p.online) return false;
      else if (key === "weigh") {
        const kg = [3.6, 7.25, 4.25][weights % 3];
        total += kg;
        log(i, ["大米", "胡萝卜", "西红柿"][weights++ % 3] + " · 净重 " + kg + " kg");
      } else if (key === "sample") {
        samples++;
        log(i, "午餐 · " + (samples % 2 ? "番茄炒蛋" : "蒸南瓜") + " · 150 g · " + p.value.split(" · ")[1]);
      } else if (["capture", "gas", "smoke"].includes(key)) {
        if (key === "smoke") alarmCount++;
        p.state = "告警";
        log(
          i,
          key === "capture"
            ? "未戴工作帽 · 模拟置信度 96%"
            : key === "gas"
            ? "模拟燃气超限 · 24 %LEL"
            : "模拟烟感报警",
          true,
          key === "capture"
        );
      } else if (key === "clear") {
        p.state = "正常";
        log(i, "恢复正常 · 处置记录保留");
      } else return false;
      update();
      return i;
    }
    function handle(id) {
      const e = events.find((r) => r.id === Number(id));
      if (!e || e.stage === "已记录" || e.stage === "已办结") return;
      e.stage = e.stage === "待处理" ? "处理中" : "已办结";
      log(e.device, "事件 #" + e.id + " · " + e.stage);
    }
    update();
    return { points, events, clock, act, handle };
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { create };
    return;
  }

  const btn = (action, title, index = "", cls = "") =>
    `<button type="button" class="${cls}" data-sim="${action}" data-i="${index}">${title}</button>`;
  function capture(e) {
    return `<div class="sim-capture"><svg viewBox="0 0 220 110" aria-label="模拟抓拍示意图">
 <rect width="220" height="110" fill="#153853"/><path fill="#45647a" d="M0 74H220V110H0ZM12 22H80V58H12ZM143 22H206V58H143Z"/>
 <circle cx="110" cy="40" r="14" fill="#aec8db"/><path d="M80 91V78Q110 39 140 78V91Z" fill="#aec8db"/>
 <rect x="89" y="19" width="42" height="42" stroke="#ff8a58" stroke-width="2" fill="none"/>
 <text x="5" y="12" font-size="9" fill="white">SIM-9 · ${e.at}</text><text x="7" y="102" font-size="10" fill="white">模拟抓拍 · 未戴工作帽 · 96%</text></svg></div>`;
  }
  function mount(host, zones, exit) {
    let sim = create(),
      selected = 2,
      playing = true,
      scene,
      rev = 0,
      disposed = false;
    host.innerHTML = `<div class="ck-top"><div class="ck-brand">设备模拟实验室</div><strong>模拟环境 · 本地演练 · 不写入业务数据</strong>
 <div class="ck-control"><small class="sim-time"></small>${btn("play", "暂停")}${btn("reset", "重置演练")}${btn(
      "exit",
      "退出模拟",
      "",
      "primary"
    )}</div></div>
 <div class="ck-tools">${btn("weigh", "称重入库")}${btn("sample", "留样入柜")}${btn(
      "capture",
      "模拟 AI 抓拍"
    )}${btn("gas", "燃气告警")}${btn("smoke", "烟感告警")}<i></i><span class="sim-totals"></span></div>
 <main><div class="ck-grid sim-grid"><section class="ck-panel"><header><b>智能点位 · 9</b></header><div class="sim-list"></div></section>
 <div class="ck-center"><section class="ck-panel"><header><b>食堂三维示意 · 模拟点位</b>${btn(
   "center",
   "视角复位"
 )}</header><div class="ck-map"></div></section>
 <div class="ck-info sim-detail"></div></div>
 <section class="ck-panel"><header><b>模拟事件记录</b><span>最近 200 条</span></header><div class="sim-log ck-scroll"></div></section>
 </div></main>`;
    const $ = (s) => host.querySelector(s);
    function render() {
      $(".sim-time").textContent = "模拟时间 " + sim.clock();
      $(".sim-totals").textContent = `在线 ${sim.points.filter((p) => p.online).length} / 9　未办结 ${
        sim.events.filter((e) => ["待处理", "处理中"].includes(e.stage)).length
      } 项`;
      $(".sim-list").innerHTML = sim.points
        .map((p, i) =>
          btn(
            "point",
            `<span>${p.kind}<small>${p.online ? p.value : "最后读数 " + p.value}</small></span><b style="color:${
              p.color
            }">${p.state}</b>`,
            i,
            i === selected ? "on" : ""
          )
        )
        .join("");
      const p = sim.points[selected];
      $(".sim-detail").innerHTML = `<b>${p.kind}</b> ${p.zone} · ${p.id}　${p.at}　${p.value} ${btn(
        "link",
        p.online ? "模拟断线" : "恢复连接"
      )}${p.state === "告警" ? btn("clear", "恢复正常") : ""}<small class="sim-hint"></small>`;
    }
    function history() {
      $(".sim-log").innerHTML =
        sim.events
          .map(
            (e) =>
              `<article><small>#${e.id}　${e.at} · ${e.kind}</small><div>${e.detail}</div>${
                e.capture ? capture(e) : ""
              }${
                e.stage === "待处理"
                  ? btn("handle", "接单", e.id)
                  : e.stage === "处理中"
                  ? btn("handle", "确认办结", e.id)
                  : e.stage
              }</article>`
          )
          .join("") || '<div class="ck-empty">选择上方场景开始演练</div>';
    }
    async function draw() {
      const current = ++rev;
      scene?.dispose();
      scene = null;
      const old = $(".ck-map"),
        map = old.cloneNode(false);
      old.replaceWith(map);
      try {
        const view = await window.TjyKitchen(map, zones, sim.points, null, (p) => {
          if (disposed || current !== rev) return;
          selected = sim.points.findIndex((d) => d.id === p.id);
          if (selected < 0) selected = 0;
          render();
        });
        if (current !== rev || disposed) view.dispose();
        else scene = view;
      } catch {
        map.innerHTML = `<div class="ck-floor">${zones
          .map(
            (z) =>
              `<div>${z}${sim.points
                .map((p, i) => (p.zone === z ? btn("point", p.kind + " · " + p.state, i) : ""))
                .join("")}</div>`
          )
          .join("")}</div>`;
      }
    }
    host.onclick = (e) => {
      const b = e.target.closest("[data-sim]");
      if (!b) return;
      const { sim: key, i } = b.dataset;
      if (key === "exit") return exit();
      if (key === "center") return scene?.reset();
      if (key === "play") {
        playing = !playing;
        b.textContent = playing ? "暂停" : "继续";
        return;
      }
      if (key === "point") {
        selected = Number(i);
        render();
        return;
      }
      if (key === "reset") {
        sim = create();
        selected = 2;
        playing = true;
        $('[data-sim="play"]').textContent = "暂停";
      } else if (key === "handle") {
        sim.handle(i);
        history();
        render();
        return;
      } else {
        const index = sim.act(key, selected);
        if (index === false) {
          $(".sim-hint").textContent = "请先恢复对应设备的连接";
          return;
        }
        selected = index;
      }
      render();
      history();
      if (!["weigh", "sample"].includes(key)) draw();
    };
    render();
    history();
    draw();
    const timer = setInterval(() => {
      if (playing && !disposed) {
        sim.act("tick");
        render();
      }
    }, 2000);
    return () => {
      disposed = true;
      rev++;
      clearInterval(timer);
      scene?.dispose();
      host.onclick = null;
      host.remove();
    };
  }
  window.TjyCockpitSimulator = { mount };
})();
