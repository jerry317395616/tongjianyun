Page({
  data: { src: "" },
  onLoad(options) {
    const app = getApp().globalData;
    const code = app.pending;
    delete app.pending;
    const tab = ["home", "tasks", "apps", "scan", "stock", "photo", "safety", "mine"].includes(options.tab)
      ? options.tab
      : "home";
    this.setData({
      src: app.origin + "/mobile_work?tab=" + tab + (code ? "#scan=" + encodeURIComponent(code) : ""),
    });
  },
  failed() {
    this.setData({ src: "" });
  },
});
