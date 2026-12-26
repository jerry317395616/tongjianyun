// Local drafts, explicitly queued operations, and uncertain responses share the same request key.
(() => {
  "use strict";
  const enc = new TextEncoder(),
    dec = new TextDecoder();
  const request = (r) =>
    new Promise((ok, bad) => {
      r.onsuccess = () => ok(r.result);
      r.onerror = () => bad(r.error);
    });
  const done = (t) =>
    new Promise((ok, bad) => {
      t.oncomplete = ok;
      t.onerror = t.onabort = () => bad(t.error);
    });
  async function open(user) {
    if (!user || !window.crypto?.subtle || !window.indexedDB) throw Error("当前浏览器不支持离线存储");
    const dbReq = indexedDB.open("tjy.work." + user, 1);
    dbReq.onupgradeneeded = () => {
      dbReq.result.createObjectStore("local");
    };
    const db = await request(dbReq);
    const key = await crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
    const tx = db.transaction("local", "readwrite"),
      tab = tx.objectStore("local");
    const existing = await request(tab.get("key"));
    if (!existing) tab.put(key, "key");
    await done(tx);
    const secret = existing || key;
    const store = () => db.transaction("local", "readonly").objectStore("local");
    const ttl = 3 * 86400000;
    async function write(id, entry) {
      const t = db.transaction("local", "readwrite"),
        s = t.objectStore("local");
      if (entry) s.put(entry, id);
      else s.delete(id);
      return done(t);
    }
    async function save(data, status, reason = "") {
      const iv = crypto.getRandomValues(new Uint8Array(12)),
        id = data.uid;
      const body = await crypto.subtle.encrypt(
        { name: "AES-GCM", iv, additionalData: enc.encode(id) },
        secret,
        enc.encode(JSON.stringify({ data, status, reason }))
      );
      return write(id, { iv, body, id, stamp: Date.now() });
    }
    async function list() {
      const records = await request(store().getAll());
      const out = [];
      for (const row of records) {
        if (!row.id) continue;
        if (row.stamp + ttl < Date.now()) {
          await write(row.id);
          continue;
        }
        const raw = await crypto.subtle.decrypt(
          { name: "AES-GCM", iv: row.iv, additionalData: enc.encode(row.id) },
          secret,
          row.body
        );
        const value = JSON.parse(dec.decode(raw));
        if (value.data.user === user && value.data.uid === row.id) out.push({ ...value, stamp: row.stamp });
      }
      return out.sort((a, b) => a.stamp - b.stamp);
    }
    return { save, list, remove: (id) => write(id) };
  }
  window.tjyMobileQueue = { open };
})();
