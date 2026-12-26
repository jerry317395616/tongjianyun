Page({
  data: {
    areas: [
      { tab: "tasks", name: "我的待办" },
      { tab: "apps", name: "全部应用" },
      { tab: "scan", name: "标签识别" },
      { tab: "mine", name: "我的与同步" },
    ],
  },
  open(ev) {
    const tab = ev.currentTarget.dataset.tab;
    wx.navigateTo({ url: "/pages/portal/index?tab=" + tab });
  },
  scan() {
    wx.scanCode({
      onlyFromCamera: true,
      scanType: ["qrCode", "barCode"],
      success({ result }) {
        const code = String(result || "").trim();
        const meal = /^TGY-MEAL:[A-Za-z0-9_-]{1,91}$/.test(code);
        if (
          !meal &&
          !/^TGY-(?:SAMPLE|FOOD|DEVICE|PLACE):[^/\\?#\r\n]{1,140}$/.test(code) &&
          !/^[A-Za-z0-9._-]{2,140}$/.test(code)
        ) {
          wx.showToast({ title: "仅支持业务标签或条形码", icon: "none" });
          return;
        }
        getApp().globalData.pending = code;
        wx.navigateTo({
          url: "/pages/portal/index?tab=" + (meal ? "stock" : "scan"),
          fail() {
            delete getApp().globalData.pending;
          },
        });
      },
      fail(err) {
        if (!/cancel/i.test(err.errMsg || ""))
          wx.showToast({ title: "相机不可用，可在标签识别中输入", icon: "none" });
      },
    });
  },
});
