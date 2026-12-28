<p align="center">
  <img src="docs/images/overview/tongjianyun.svg" width="100%" alt="童健云 · Tongjianyun">
</p>

<h1 align="center">童健云 · 开源校园食品安全与营养膳食智慧管理平台</h1>

<p align="center">
  <a href="license.txt"><img alt="MIT" src="https://img.shields.io/badge/License-MIT-176B45"></a>
  <a href="docs/install.md"><img alt="Frappe 17 development baseline" src="https://img.shields.io/badge/Frappe-17%20dev-2765A6"></a>
  <a href="docs/install.md"><img alt="ERPNext 17 development baseline" src="https://img.shields.io/badge/ERPNext-17%20dev-2765A6"></a>
  <a href="https://github.com/jerry317395616/tongjianyun/actions/workflows/checks.yml?query=branch%3Adevelop"><img src="https://github.com/jerry317395616/tongjianyun/actions/workflows/checks.yml/badge.svg?branch=develop&amp;event=push" alt="CI · develop"></a>
</p>

<p align="center">
  <a href="README.en.md">English</a> ·
  <a href="https://github.com/jerry317395616/tongjianyun/releases/download/v2.0.1/tongjianyun-canteen-demo.mp4">90 秒演示 (v2.0.1)</a> ·
  <a href="#快速安装">快速安装</a> ·
  <a href="docs/features.md">功能清单</a> ·
  <a href="docs/gallery.md">界面图集</a> ·
  <a href="docs/marketing/">宣传资料</a> ·
  <a href="CHANGELOG.md">版本记录</a>
</p>

童健云把学校食堂、供应商、家长和教育主管部门连接起来。学校从一份带量食谱算出采购需求，验收后按批次跟踪食材，供餐后核对留样、成本和账款。监管人员可以从辖区汇总追溯到获准查看的学校记录。

项目基于 **Frappe 和 ERPNext**，支持自托管。单校可以从食谱和采购开始，多校可以按学校、食堂、岗位和数据范围分工。

[![区域监管中心的数据概览，比较五所虚构学校的供餐、采购、留样和整改情况](docs/images/overview/region.png)](docs/gallery.md)

> 本页介绍 **`develop` 开发分支**。上图用虚构数据渲染。**[v2.0.1 发布版](https://github.com/jerry317395616/tongjianyun/releases/tag/v2.0.1)** 和视频演示早期的膳食与食堂流程，体验下列新模块请使用开发分支。

## 从一份食谱到一天的账

以一次 **30 人、4 餐** 的示范园演练为例。厨房当天耗用 27.993 千克食材，其中 27.093 千克来自当日验收，另有 0.900 千克面粉来自原有库存。采购收货金额为 **264.52 元**，计入存货耗用后，当日食材成本为 **269.92 元**。查看[完整演练与核对方法](docs/day-in-the-kitchen.md)。

```mermaid
flowchart LR
    A[人数与带量食谱] --> B{可用库存够吗}
    B -->|够| C[领料备餐]
    B -->|有缺口| D[采购申请与审核]
    D --> E[询价与下单] --> F[配送与验收入库]
    F --> C
    C --> G[逐餐供餐与留样] --> H[日结复核]
    F --> I[供应商对账与发票]
```

- **保健与采购**　从班级名册、每份配方和可用库存核对需求。营养分析区分实有数据、估算值和待核对项。
- **厨房与食安**　按餐次登记供餐、留样和陪餐。检查发现问题后跟踪整改，复核时可以查回原记录。
- **园长与监管人员**　查看本周工作进度，按授权范围追查成本差异、未完成的检查和供应商履约情况。

[十分钟试用 · 12 人示例](docs/meal-demo.md) · [园内备餐与园外供餐流程](docs/meal-demo.md#本周供餐业务流程图) · [食谱与营养报表](docs/meal-reports.md)

## 11 个业务模块

| 模块与操作指南 | 主要使用场景 |
| --- | --- |
| [膳食与食堂](docs/desk-operations.md) | 编排带量食谱，办理采购、库存、供餐、留样、日结和对账 |
| [学校管理中心](docs/school-center.md) | 管理学校基础资料、人员和岗位，跟进本校待办与周进度 |
| [移动工作台](docs/mobile-work.md) | 在现场扫码、验收、填报台账、上传照片和处理待办 |
| [供应商协同中心](docs/supplier-center.md) | 供应商报价、接单、分批配送、对账和上传发票 |
| [家长监督中心](docs/family-center.md) | 查看学校开放的食谱和食安公示，预约陪餐 |
| [区域监管中心](docs/regional-supervision.md) | 对比辖内学校运行、采购与经费，追溯库存、报表和投诉 |
| [智慧食堂驾驶舱](docs/canteen-cockpit.md) | 大屏展示供餐、经费、设备点位与环境监测，支持平面图和三维模型 |
| [第三方集成中心](docs/dingtalk-school-sync.md) | 对照钉钉部门、人员和班级，核实身份后关联本校档案 |
| [AI 智能管理中心](docs/ai-center.md) | 汇总规则触发项、生成跟进任务，按权限使用原生 Frappe Flow |
| [AI 智能巡检中心](docs/ai-patrol.md) | 对接授权画面，检查现场风险，跟进人工确认和整改复核 |
| [AI 视觉核验中心](docs/ai-visual.md) | 对照班级就餐人数和教职工通行记录，由工作人员核实差异 |

### 手机现场作业

使用手机浏览器打开本站 `/mobile_work`。首页显示当前学校、食堂和日期，值班人员可以从待办进入相应业务。以下为虚构数据预览，实际菜单随岗位变化。

<p align="center">
  <a href="docs/images/overview/mobile-home.png"><img width="31%" src="docs/images/overview/mobile-home.png" alt="手机首页，显示今日事项和常用功能"></a>
  <a href="docs/images/overview/mobile-tasks.png"><img width="31%" src="docs/images/overview/mobile-tasks.png" alt="手机待办，支持按状态筛选"></a>
  <a href="docs/images/overview/mobile-apps.png"><img width="31%" src="docs/images/overview/mobile-apps.png" alt="手机应用，按业务分类查找入口"></a>
</p>

[查看桌面与手机图集](docs/gallery.md) · [核对岗位与权限](docs/business-access.md) · [了解可选集成](docs/features.md#接入前检查)

## 快速安装

使用已创建站点的 Bench。当前验证基线为 **Linux、Python 3.14、Node.js 24、Frappe 17 和 ERPNext 17 开发版本**。先按[安装指南](docs/install.md)核对上游提交和 ERPNext。使用学校名册或演示数据时，还需配套的 Frappe Education。

在 Bench 根目录执行，把 `school.example.test` 换成自己的站点名。

```bash
bench get-app --branch develop https://github.com/jerry317395616/tongjianyun.git
bench --site school.example.test install-app tongjianyun
bench build --app tongjianyun
bench --site school.example.test list-apps
```

看到 `tongjianyun` 后重新登录 Desk，从「学校管理中心」核对学校与岗位，再到「膳食与食堂」核对食堂、仓库和供餐班级。

[搭建独立演示站点](docs/install.md#建立可交互的演示站点) · [升级、备份与恢复](docs/install.md#升级备份和恢复) · [部署后检查](docs/operations-checks.md)

## 技术架构与数据范围

```mermaid
flowchart TB
    A[学校工作台与区域监管] --> D[童健云业务服务]
    B[手机与家长、供应商门户] --> D
    D --> F[Frappe 账号、权限、工作流与队列]
    D --> E[ERPNext 物料、配方、库存与财务]
    D -.-> G[Education 学年与班级名册]
    D -.-> H[钉钉与设备网关]
    D -.-> I[原生 Flow 与按需配置的模型服务]
```

- **访问范围**　按岗位核定学校、食堂、仓库和班级。童健云管理员具有全站学校业务权限，制单和独立复核仍须分工。家长和供应商通过各自的门户办理。
- **智能辅助**　本地规则可独立运行。启用 DeepSeek 等外部服务前，请核对发送内容、用途和费用。视觉采集默认关闭，启用前须核对授权。核验结果仅供人工确认。
- **公开资料**　示范站使用虚构数据。请勿将真实学生资料、证件、影像、密钥或站点备份上传至公开仓库。

## 参与项目

[项目路线图](docs/roadmap.md) · [贡献指南](CONTRIBUTING.md) · [自动化检查](https://github.com/jerry317395616/tongjianyun/actions/workflows/checks.yml) · [问题与建议](https://github.com/jerry317395616/tongjianyun/issues)

反馈问题时请附上版本、使用岗位、操作步骤和预期结果，并使用虚构数据复现。疑似越权、数据泄露等问题请按[安全报告指南](SECURITY.md)私下反馈。

童健云原创代码采用 [MIT 许可证](license.txt)。上游应用、依赖和第三方资料按各自许可使用，详见[第三方说明](docs/third-party.md)。
