Page({
  data: {
    areas: [
      { tab: "stock", name: "进销存" },
      { tab: "photo", name: "拍照登记" },
      { tab: "safety", name: "食品安全" },
      { tab: "mine", name: "草稿与同步" },
    ],
  },
  open(ev) {
    const tab = ev.currentTarget.dataset.tab;
    wx.navigateTo({ url: "/pages/portal/index?tab=" + tab });
  },
  scan() {
    wx.scanCode({
      onlyFromCamera: true,
      scanType: ["qrCode"],
      success({ result }) {
        if (!/^TGY-MEAL:[A-Za-z0-9_-]{1,91}$/.test(result)) {
          wx.showToast({ title: "请扫描配送批次码", icon: "none" });
          return;
        }
        getApp().globalData.pending = result;
        wx.navigateTo({
          url: "/pages/portal/index?tab=stock",
          fail() {
            delete getApp().globalData.pending;
          },
        });
      },
    });
  },
});
