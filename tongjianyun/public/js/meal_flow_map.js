/* Shared, self-hosted rendering of the meal service business map. */
(() => {
    const asset = "/assets/tongjianyun/images/weekly_meal_service_flow.svg";
    let template;
    function loadDiagram() {
        if (!template) {
            template = fetch(asset, {credentials: "same-origin"}).then(async response => {
                if (!response.ok) throw new Error("流程图加载失败");
                const svg = new DOMParser().parseFromString(await response.text(), "image/svg+xml").documentElement;
                if (svg.localName !== "svg" || !svg.querySelector("[data-node]")) throw new Error("流程图文件无效");
                return svg;
            }).catch(error => { template = null; throw error; });
        }
        return template;
    }

    const css = `
        :host {display:block; min-width:0; font:inherit; color:var(--text-color,#22382c);}
        .map {background:white; border:1px solid var(--border-color,#dce6df); border-radius:10px; overflow:hidden;}
        .tools {display:flex; align-items:center; flex-wrap:wrap; gap:6px; padding:8px 12px;
            border-bottom:1px solid #e0e8e3; background:#f6f9f7;color:#243b2e;}
        .tools strong {margin-right:auto;font-size:15px;}
        .tools button {background:#fff;color:#244332;border:1px solid #cbd9cf;border-radius:6px;
            font:inherit; font-size:13px; padding:3px 9px; cursor:pointer;}
        .tools button:disabled {opacity:.45;cursor:default;}
        .tools output {font-size:12px;min-width:4ch;text-align:center;}
        .view {overflow:auto; height:var(--tjy-map-height,clamp(300px,61vh,760px)); max-width:100%;background:white; overscroll-behavior:contain; }
        svg {display:block;margin:0 auto;max-width:none;color-scheme:light;}
        svg [data-node][role=button]{cursor:pointer;}
        svg [data-node][role=button]:is(:hover,:focus-visible) > :is(rect,polygon,path) {stroke:#075c3c !important;stroke-width:3px !important;}
        svg [data-node][role=button]:focus-visible {outline:2px solid #1c6748;outline-offset:4px;}
        button:focus-visible,.view:focus-visible{outline:2px solid #1c6748;outline-offset:-2px;}
        .fallback {padding:12px;}
    `;
    async function mount(host, selectNode) {
        const root = host.shadowRoot || host.attachShadow({mode:"open"});
        root.innerHTML = `<style>${css}</style><section class="map" aria-label="膳食与食堂业务流程图">
            <div class="tools"><strong>业务流程图</strong>
            <button type="button" data-zoom="out" aria-label="缩小">−</button><output aria-label="缩放比例"></output>
            <button type="button" data-zoom="in" aria-label="放大">＋</button>
            <button type="button" data-zoom="width">适应宽度</button><button type="button" data-zoom="all">查看全图</button></div>
            <div class="view" tabindex="0" aria-label="流程图画布，可滚动查看"><p class="fallback" role="status">正在加载流程图…</p></div></section>`;
        const view = root.querySelector(".view");
        let svg;
        try { svg = document.importNode(await loadDiagram(), true); }
        catch (e) {
            view.innerHTML = `<p class="fallback">流程图暂时无法加载。<button type="button">重新加载</button></p>`;
            view.querySelector("button").onclick = () => mount(host, selectNode);
            return;
        }
        if (!root.contains(view)) return;
        view.replaceChildren(svg);
        const dimensions = svg.viewBox.baseVal;
        let scale = 1, mode = "width";
        function resize() {
            if (!view.clientWidth || !view.clientHeight) return;
            if (mode !== "manual") {
                const width = (view.clientWidth - 6) / dimensions.width;
                scale = mode === "all" ? Math.min(width,(view.clientHeight - 6)/dimensions.height) : width;
            }
            svg.style.width = dimensions.width * scale + "px";
            svg.style.height = dimensions.height * scale + "px";
            root.querySelector("output").textContent = Math.round(scale * 100) + "%";
            root.querySelector('[data-zoom="out"]').disabled = scale <= 0.15;
            root.querySelector('[data-zoom="in"]').disabled = scale >= 2.5;
        }
        root.querySelector(".tools").onclick = e => {
            const choice = e.target.closest("[data-zoom]")?.dataset.zoom;
            if (!choice) return;
            if (choice === "width" || choice === "all") {
                mode = choice; resize(); view.scrollTo(0,0);
            } else {
                const x = view.scrollLeft + view.clientWidth/2, y = view.scrollTop + view.clientHeight/2;
                const previous = scale;
                scale = Math.max(0.15, Math.min(2.5, scale * (choice === "in" ? 1.3 : 1/1.3)));
                mode = "manual"; resize();
                view.scrollTo(x*scale/previous-view.clientWidth/2, y*scale/previous-view.clientHeight/2);
            }
        };
        if (selectNode) {
            svg.setAttribute("role","group");
            for (const node of svg.querySelectorAll("[data-node]")) {
                node.setAttribute("role","button");
                node.setAttribute("tabindex","0");
            }
            view.onclick = e => {
                const target = e.target.closest("[data-node]");
                if (target) selectNode(target.dataset.node);
            };
            view.onkeydown = e => {
                const node = e.target.closest("[data-node]");
                if (node && ["Enter", " "].includes(e.key)) {
                    e.preventDefault(); selectNode(node.dataset.node);
                }
            };
        }
        // The modal, form tab and builder all have resizable or initially hidden containers.
        resize();
        const observer = new ResizeObserver(resize);
        observer.observe(view);
        $(host).on("remove", () => observer.disconnect());
        return () => observer.disconnect();
    }
    frappe.tjyMealMap = {mount};
})();
