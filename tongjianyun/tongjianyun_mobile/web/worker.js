/* Dedicated narrow scope. No authenticated HTML, business responses, photos or drafts in Cache Storage. */
const prefix = "tjy-mobile-static-",
  name = prefix + "__MW_BUILD__";
const assets = new Set(__MW_ASSETS__);
self.addEventListener("install", (e) => {
  e.waitUntil(
    caches
      .open(name)
      .then((cache) => cache.addAll([...assets]))
      .then(() => self.skipWaiting()),
  );
});
self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((k) => k.startsWith(prefix) && k !== name).map((k) => caches.delete(k))),
      )
      .then(() => self.clients.claim()),
  );
});
self.addEventListener("fetch", (event) => {
  const req = event.request,
    url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== self.location.origin) return;
  if (assets.has(url.pathname + url.search)) {
    event.respondWith(
      caches
        .open(name)
        .then((cache) => cache.match(req))
        .then((hit) => hit || fetch(req)),
    );
  } else if (req.mode === "navigate" && ["/mobile_work", "/mobile_work/"].includes(url.pathname)) {
    event.respondWith(
      fetch(req).catch(
        () =>
          new Response(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>移动工作台</title>' +
              '<body style="margin:14vh 8vw;background:#f4f7f6;color:#23362e;font:16px/1.7 system-ui"><h2>当前离线</h2>' +
              "<p>请保留本机数据。重新联网后，用原账号打开「我的」核对暂存和待同步记录。本机暂存保留 72 小时。</p>" +
              '<a href="/mobile_work" style="display:inline-block;background:#0b7552;color:white;padding:10px 22px;border-radius:12px;text-decoration:none">重新连接</a></body></html>',
            { headers: { "Content-Type": "text/html; charset=UTF-8", "Cache-Control": "no-store" } },
          ),
      ),
    );
  }
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  e.waitUntil(self.clients.openWindow("/mobile_work?tab=tasks"));
});
