// One short-lived, browser-bound video ticket for school and patrol views.
(() => {
  "use strict";
  async function connect(slot, stream) {
    const { video, control } = slot;
    if (control.signal.aborted) return;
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

  window.tjyConnectCamera = connect;
})();
