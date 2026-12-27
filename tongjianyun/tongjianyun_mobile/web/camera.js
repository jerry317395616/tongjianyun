// In-memory frames only. No audio, persistent queue, camera credentials or third-party scripts.
(() => {
  "use strict";
  const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  function canvas(w, h) {
    const node = document.createElement("canvas");
    node.width = w;
    node.height = h;
    return node.getContext("2d", { willReadFrequently: true });
  }
  function frame(source, plan = {}, longEdge = 960) {
    const w = source.videoWidth || source.width,
      h = source.videoHeight || source.height;
    if (!w || !h) throw Error("未取得有效画面，请检查镜头。");
    const scale = Math.min(1, longEdge / Math.max(w, h));
    const g = canvas(Math.round(w * scale), Math.round(h * scale));
    const width = g.canvas.width,
      height = g.canvas.height;
    g.fillStyle = "black";
    g.fillRect(0, 0, width, height);
    const box = ([x, y, a, b]) => [
      (x * width) / 100,
      (y * height) / 100,
      (a * width) / 100,
      (b * height) / 100,
    ];
    const area = plan.area ||
      (plan.crop && [
        plan.crop[0],
        plan.crop[1],
        plan.crop[2] - plan.crop[0],
        plan.crop[3] - plan.crop[1],
      ]) || [0, 0, 100, 100];
    g.save();
    g.beginPath();
    g.rect(...box(area));
    g.clip();
    g.drawImage(source, 0, 0, width, height);
    g.restore();
    for (const [x, y, a, b] of plan.masks || []) {
      const rect = plan.crop ? [x, y, a - x, b - y] : [x, y, a, b];
      const [left, top, bw, bh] = box(rect);
      g.fillRect(Math.floor(left), Math.floor(top), Math.ceil(bw) + 2, Math.ceil(bh) + 2);
    }
    return g.canvas;
  }
  function jpeg(photo, quality = 0.8) {
    return photo.toDataURL("image/jpeg", quality).split(",")[1];
  }
  async function reference(file) {
    if (!file.type.startsWith("image/") || file.size > 12000000) throw Error("请使用 12 MB 以内的本人照片。");
    const url = URL.createObjectURL(file);
    try {
      const img = new Image();
      img.src = url;
      await img.decode();
      if (Math.min(img.width, img.height) < 48) throw Error("参考照分辨率不足。");
      const encoded = jpeg(frame(img, {}, 280), 0.78);
      if (encoded.length > 80000) throw Error("请换用较小的参考照。");
      return encoded;
    } finally {
      URL.revokeObjectURL(url);
    }
  }
  function gray(photo) {
    const g = canvas(128, 96);
    g.drawImage(photo, 0, 0, 128, 96);
    const pixels = g.getImageData(0, 0, 128, 96).data;
    const levels = new Uint8Array(128 * 96);
    for (let i = 0; i < levels.length; i++) {
      const j = i * 4;
      levels[i] = (pixels[j] + 2 * pixels[j + 1] + pixels[j + 2]) >> 2;
    }
    return levels;
  }
  function movement(old, now) {
    let changed = 0;
    for (let i = 0; i < old.length; i++) if (Math.abs(old[i] - now[i]) > 30) changed++;
    return changed / old.length;
  }
  function clarity(levels) {
    let sum = 0;
    for (let i = 128; i < levels.length; i++) sum += Math.abs(levels[i] - levels[i - 128]);
    return sum / levels.length;
  }
  function silhouette(empty, frames) {
    if (empty?.length !== 12288 || frames.length !== 3 || frames.some((f) => f.length !== empty.length))
      throw Error("请重新标定空场。");
    const bits = new Uint8Array(1536);
    for (let i = 0; i < empty.length; i++) {
      let votes = 0;
      for (const f of frames) if (Math.abs(empty[i] - f[i]) >= 30) votes++;
      if (votes >= 2) bits[i >> 3] |= 128 >> (i % 8);
    }
    return btoa(String.fromCharCode(...bits));
  }
  async function burst(video, plan, valid, empty) {
    const levels = [];
    let best,
      score = -1;
    for (let n = 0; n < 3; n++) {
      if (n) await pause(180);
      if (!valid()) throw Error("已暂停。");
      const photo = frame(video, plan, empty ? 256 : 960);
      const sample = gray(photo);
      if (empty) levels.push(sample);
      else if (clarity(sample) > score) {
        best = photo;
        score = clarity(sample);
      }
    }
    if (empty) return { bits: silhouette(empty, levels) };
    if (score < 1.6) throw Error("画面过暗或模糊，请改善光线并重新采集。");
    return { shot: jpeg(best) };
  }
  // A bounded silent sequence works in WebViews without canvas MediaRecorder support.
  async function clip(video, plan, valid) {
    const frames = [],
      start = performance.now();
    for (let i = 0; i < 24; i++) {
      if (i) await pause(Math.max(0, start + i * 125 - performance.now()));
      if (!valid() || video.readyState < 2 || performance.now() > start + 3500)
        throw Error("采集已中断，片段已丢弃。");
      const pic = frame(video, plan, 480);
      if (i % 6 === 0 && "FaceDetector" in window) {
        const faces = await new FaceDetector({ maxDetectedFaces: 2 }).detect(pic);
        if (faces.length !== 1) return null;
      }
      const encoded = jpeg(pic, 0.68);
      if (encoded.length > 72000) throw Error("画面过大，请简化背景或关闭视频留存。");
      frames.push(encoded);
    }
    return valid() ? frames : null;
  }
  async function open(video, facing, valid, ended) {
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia)
      throw Error("请用支持摄像头的 HTTPS 手机浏览器。");
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: facing }, width: { ideal: 1280 }, height: { ideal: 720 } },
      audio: false,
    });
    try {
      if (!valid()) throw Error("已暂停。");
      video.muted = true;
      video.playsInline = true;
      video.srcObject = stream;
      stream.getVideoTracks()[0].addEventListener("ended", ended, { once: true });
      await video.play();
      if (!valid()) throw Error("已暂停。");
    } catch (e) {
      stream.getTracks().forEach((t) => t.stop());
      throw e;
    }
  }
  function close(video) {
    video.srcObject?.getTracks().forEach((t) => t.stop());
    video.srcObject = null;
  }
  window.TjyPhoneCamera = {
    frame,
    gray,
    reference,
    burst,
    clip,
    open,
    close,
    movement,
    clarity,
    silhouette,
    pause,
  };
})();
