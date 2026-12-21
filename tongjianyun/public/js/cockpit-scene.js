// Original parametric kitchen. Units are metres in a 15 × 10 m reference floor plan.
window.TjyKitchen = async function (host, zones, points, model, inspect) {
  const T = window.Tjy3D,
    scene = new T.Scene(),
    camera = new T.OrthographicCamera(-10, 10, 8, -8, 0.1, 120);
  const render = new T.WebGLRenderer({ antialias: true, alpha: true });
  const floor = new T.Group(),
    labels = [],
    mats = new Map(),
    geos = new Map();
  scene.add(floor, new T.HemisphereLight(0xe7fbff, 0x4887bf, 2.0));
  const sun = new T.DirectionalLight(0xfff6de, 2.3);
  sun.position.set(4, 10, 5);
  scene.add(sun);
  const metal = 0x7494a4,
    porcelain = 0xe2fbff,
    steel = 0xc2dae4,
    ink = 0x203e56,
    cyan = 0x18c4d5,
    wood = 0xc79767;
  function shape(x, y, z, w, h, d, color, form = "box") {
    if (!geos.has(form))
      geos.set(
        form,
        form === "box"
          ? new T.BoxGeometry()
          : form === "round"
          ? new T.CylinderGeometry(0.5, 0.5, 1, 20)
          : new T.SphereGeometry(0.5, 14, 10)
      );
    if (!mats.has(color))
      mats.set(
        color,
        new T.MeshStandardMaterial({ color, roughness: 0.65, metalness: color === metal ? 0.28 : 0.05 })
      );
    const mesh = new T.Mesh(geos.get(form), mats.get(color));
    mesh.scale.set(w, h, d);
    mesh.position.set(x, y, z);
    floor.add(mesh);
    return mesh;
  }
  function bench(x, z, w = 2, d = 0.86, top = steel) {
    shape(x, 0.43, z, w, 0.8, d, metal);
    shape(x, 0.87, z, w + 0.06, 0.09, d + 0.08, top);
    for (let k = -1; k <= 1; k += 2) {
      shape(x + (k * w) / 4, 0.48, z + d / 2, w * 0.47, 0.64, 0.03, steel);
      shape(x + k * 0.12, 0.55, z + d / 2 + 0.04, 0.04, 0.22, 0.05, ink);
    }
  }
  function crate(x, z, y, col) {
    shape(x, y, z, 0.83, 0.3, 0.67, wood);
    for (let i = 0; i < 3; i++)
      for (let j = 0; j < 2; j++)
        shape(x + (i - 1) * 0.235, y + 0.18, z + (j - 0.5) * 0.26, 0.225, 0.24, 0.22, col, "ball");
  }
  function chair(x, z) {
    shape(x, 0.21, z, 0.09, 0.42, 0.09, metal);
    shape(x, 0.45, z, 0.49, 0.08, 0.49, cyan, "round");
  }
  function cabinet(x, z, h = 1.86) {
    shape(x, h / 2, z, 1.02, h, 0.95, metal);
    for (let i = 0; i < 2; i++) {
      shape(x, 0.5 * h, z + 0.48, 0.93, h - 0.1, 0.03, ink);
      shape(x, 0.29 * h + i * h * 0.45, z + 0.51, 0.86, 0.41 * h, 0.05, steel);
      shape(x - 0.32, 0.34 * h + i * h * 0.4, z + 0.55, 0.045, 0.28, 0.04, ink);
    }
    shape(x + 0.2, h - 0.28, z + 0.56, 0.26, 0.11, 0.02, 0x18dda1);
  }
  function label(title, x, y, z, point) {
    const b = document.createElement(point ? "button" : "span");
    b.textContent = title;
    b.className = "ck-label" + (point ? " ck-marker" : "");
    if (point) {
      b.style.setProperty("--pin", point.color);
      b.onclick = () => inspect(point);
    }
    host.appendChild(b);
    labels.push({ b, v: new T.Vector3(x, y, z) });
  }
  function build() {
    shape(0, -0.44, 0, 15.65, 0.32, 10.65, 0x103550);
    shape(0, -0.24, 0, 15.52, 0.08, 10.52, cyan);
    shape(0, -0.11, 0, 15.45, 0.18, 10.45, 0x568399);
    for (let i = 0; i < 3; i++)
      for (let j = 0; j < 3; j++) {
        const x = (i - 1) * 5,
          z = (j - 1) * 3.4;
        shape(
          x,
          -0.025,
          z,
          4.95,
          0.05,
          3.35,
          [0x6b9da9, 0x7eb3bb, 0x568b9c, 0x7baab3, 0x80a9ae, 0x6eacb0, 0x78aebb, 0x699fa5, 0x819f9c][j * 3 + i]
        );
        label(zones[j * 3 + i], x, 0.24, z + 1.16);
        if (i < 2) shape(x + 2.5, 0.49, z - 0.56, 0.115, 1, 2.27, porcelain);
        if (j < 2) shape(x - 0.55, 0.38, z + 1.7, 3.85, 0.79, 0.12, porcelain);
      }
    shape(0, 1, -5.14, 15.4, 2.02, 0.12, porcelain);
    shape(-7.6, 0.95, 0, 0.14, 1.94, 10.4, steel);
    for (let x = -6; x < 7; x += 3) {
      shape(x, 1.31, -5.06, 2.3, 1.12, 0.06, ink);
      for (let j = -1; j < 2; j++) shape(x + j * 0.74, 1.31, -5, 0.68, 1, 0.06, 0x48adcf);
    }
    bench(-5.3, -4, 2.95);
    crate(-6, -4, 1.07, 0x69bb3b);
    shape(-4.5, 1, -4, 0.8, 0.16, 0.67, ink);
    shape(-4.5, 1.15, -4, 0.86, 0.13, 0.72, porcelain);
    for (let i = 0; i < 3; i++) {
      const x = -1.45 + i * 1.42;
      for (let j = 0; j < 2; j++) shape(x + (j - 0.5) * 1.21, 0.91, -4, 0.065, 1.82, 0.89, ink);
      for (let h = 0.21; h < 1.7; h += 0.63) {
        shape(x, h, -4, 1.33, 0.065, 0.95, metal);
        crate(x, -4, h + 0.18, [0xf18a2d, 0x72ba36, 0xe9cd58][i]);
      }
    }
    bench(5, -4, 3.65);
    for (let x = 3.8; x < 7; x += 1.2) {
      shape(x, 0.94, -4, 0.89, 0.09, 0.61, ink);
      shape(x, 0.98, -4, 0.77, 0.07, 0.51, 0x508ba9);
      shape(x, 1.15, -4.39, 0.055, 0.48, 0.055, steel);
      shape(x, 1.4, -4.24, 0.055, 0.07, 0.34, steel);
    }
    bench(-5, -0.4, 3.4);
    crate(-6.12, -0.4, 1.07, 0xe55d31);
    shape(-5, 0.96, -0.4, 0.8, 0.07, 0.55, wood);
    shape(-4, 1, -0.4, 0.49, 0.25, 0.5, porcelain, "round");
    bench(0, -0.56, 3.7, 1.22, ink);
    for (let i = -1; i < 2; i++) {
      shape(i * 1.14, 0.95, -0.56, 0.98, 0.07, 0.98, 0xff9b34, "round");
      shape(i * 1.14, 1.14, -0.56, 0.88, 0.35, 0.88, metal, "round");
      shape(i * 1.14, 1.32, -0.56, 0.78, 0.04, 0.78, ink, "round");
      shape(i * 1.14, 1.35, -0.56, 0.58, 0.03, 0.58, 0xefab4d, "round");
    }
    shape(0, 2.16, -0.92, 3.96, 0.23, 0.95, steel);
    shape(0, 2.43, -0.92, 2.62, 0.36, 0.68, metal);
    bench(5, -0.38, 3.68, 1.1);
    for (let i = 0; i < 5; i++)
      for (let j = 0; j < 2; j++) {
        shape(3.62 + i * 0.69, 0.96, -0.63 + j * 0.5, 0.58, 0.08, 0.42, ink);
        shape(3.62 + i * 0.69, 1, -0.63 + j * 0.5, 0.48, 0.04, 0.35, [0x58b363, 0xe9873b, 0xefe6c5][(i + j) % 3]);
      }
    cabinet(-6.32, 2.65);
    cabinet(-5, 2.65);
    bench(-3.72, 2.65, 1.12);
    cabinet(-1.38, 2.68);
    bench(0.55, 2.65, 2.27);
    for (let i = 0; i < 4; i++) {
      shape(i * 0.5 - 0.25, 1.07, 2.65, 0.38, 0.32, 0.38, porcelain, "round");
      shape(i * 0.5 - 0.25, 1.25, 2.65, 0.4, 0.055, 0.4, cyan, "round");
    }
    for (let i = 0; i < 2; i++) {
      const x = 3.88 + i * 2.02;
      shape(x, 0.4, 3, 0.18, 0.8, 0.18, ink);
      shape(x, 0.83, 3, 1.22, 0.09, 1.77, wood);
      for (let s of [-1, 1])
        for (let j of [-1, 1]) {
          chair(x + s * 0.81, 3 + j * 0.45);
          shape(x + s * 0.35, 0.91, 3 + j * 0.45, 0.31, 0.04, 0.31, porcelain, "round");
        }
    }
  }
  if (model) {
    try {
      const buf = Uint8Array.from(atob(await model()), (c) => c.charCodeAt(0));
      const mesh = (await new T.GLTFLoader().parseAsync(buf.buffer, "")).scene;
      const bbox = new T.Box3().setFromObject(mesh),
        size = bbox.getSize(new T.Vector3());
      if (!size.x || !size.z) throw Error("empty");
      const k = Math.min(15 / size.x, 10 / size.z);
      mesh.scale.multiplyScalar(k);
      const center = bbox.getCenter(new T.Vector3());
      mesh.position.set(-center.x * k, -bbox.min.y * k, -center.z * k);
      floor.add(mesh);
    } catch {
      build();
      const b = document.createElement("small");
      b.textContent = "实景模型加载失败 · 示意布局";
      host.appendChild(b);
    }
  } else build();
  for (let p of points) {
    const x = (p.x - 50) * 0.15,
      z = (p.z - 50) * 0.1;
    shape(x, 1.18, z, 0.048, 2.36, 0.048, p.color, "round");
    shape(x, 2.39, z, 0.29, 0.29, 0.29, p.color, "ball");
    label(p.title, x, 2.43, z, p);
  }
  host.prepend(render.domElement);
  const controls = new T.OrbitControls(camera, render.domElement);
  controls.enablePan = false;
  controls.minZoom = 0.65;
  controls.maxZoom = 4;
  controls.maxPolarAngle = 1.48;
  const draw = () => {
    const w = host.clientWidth,
      h = host.clientHeight;
    if (!w || !h) return;
    const width = Math.max(18.4, (13.9 * w) / h);
    camera.left = -width / 2;
    camera.right = width / 2;
    camera.top = (width * h) / w / 2;
    camera.bottom = -camera.top;
    camera.updateProjectionMatrix();
    if (render.getPixelRatio() !== Math.min(window.devicePixelRatio, 2))
      render.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    if (
      render.domElement.clientWidth !== w ||
      render.domElement.clientHeight !== h ||
      render.domElement.width !== Math.floor(w * render.getPixelRatio())
    )
      render.setSize(w, h);
    render.render(scene, camera);
    for (const l of labels) {
      const p = l.v.clone().project(camera);
      l.b.style.left = (1 + p.x) * 50 + "%";
      l.b.style.top = (1 - p.y) * 50 + "%";
    }
  };
  function reset() {
    camera.position.set(7, 16, 22);
    camera.zoom = 1;
    controls.target.set(0, 0.65, 0);
    controls.update();
    draw();
  }
  reset();
  controls.addEventListener("change", draw);
  const resize = new ResizeObserver(draw);
  resize.observe(host);
  return {
    reset,
    dispose() {
      resize.disconnect();
      controls.dispose();
      scene.traverse((m) => {
        m.geometry?.dispose();
        for (const mat of [].concat(m.material || [])) {
          for (const v of Object.values(mat)) if (v?.isTexture) v.dispose();
          mat.dispose();
        }
      });
      render.dispose();
      render.forceContextLoss();
      host.replaceChildren();
    },
  };
};
