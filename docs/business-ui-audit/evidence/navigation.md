# 隔离站浏览器入口走查

岗位分别经过登录表单认证，从该账号加载的童健云侧栏取得入口，并在浏览器打开。表内列出首个通过验证的岗位。单据校验了对应列表或表单，报表校验了报表名称和容器，专用页校验了路由和可见内容。检查同时记录接口错误、前端错误和可见错误弹窗。

| 入口 | 岗位 | 实际视图 |
| --- | --- | --- |
| 标准菜品库 | 膳食业务经办员 | List → Item → List |
| 采购申请 | 膳食业务经办员 | List → Material Request → List |
| 逐餐供餐与日结 | 膳食业务经办员 | List → Meal Kitchen Day → List |
| 自定义周食谱 | 膳食业务经办员 | List → Meal Planning Week → List |
| 采购订单 | 膳食业务经办员 | List → Purchase Order → List |
| 食堂资质与场所档案 | 膳食园方负责人 | List → Tongjianyun Canteen → List |
| 食堂证照与健康证 | 膳食业务经办员 | List → Tongjianyun Canteen Credential → List |
| 供应商配送批次 | 膳食业务经办员 | List → Tongjianyun Canteen Delivery → List |
| 食堂会计凭证申请 | 财务经办 | List → Tongjianyun Canteen Finance Request → List |
| 监管整改 | 膳食园方负责人 | List → Tongjianyun Canteen Finding → List |
| 地方采购与财务流程 | 膳食业务经办员 | List → Tongjianyun Canteen Policy → List |
| 食材扫码验收 | 膳食业务经办员 | List → Tongjianyun Canteen Receiving → List |
| 供应商对账单 | 膳食供应商 | List → Tongjianyun Canteen Reconciliation → List |
| 食堂岗位配置 | 膳食业务经办员 | List → Tongjianyun Canteen Staffing Rule → List |
| 食材批次流转 | 膳食业务经办员 | List → Tongjianyun Canteen Stock Lot Movement → List |
| 从业人员培训记录 | 膳食业务经办员 | List → Tongjianyun Canteen Training → List |
| 食品留样 | 膳食园方负责人 | List → Tongjianyun Food Sample → List |
| 班级进餐反馈 | 膳食园方负责人 | List → Tongjianyun Meal Class Feedback → List |
| 陪餐登记与评价 | 膳食园方负责人 | List → Tongjianyun Meal Companion → List |
| 到园成品交接 | 膳食园方负责人 | List → Tongjianyun Meal Delivery Handover → List |
| 特殊膳食安排 | 膳食保健员 | List → Tongjianyun Meal Diet Arrangement → List |
| 特殊餐交接 | 膳食业务经办员 | List → Tongjianyun Meal Diet Handover → List |
| 家长膳食意见 | 膳食园方负责人 | List → Tongjianyun Meal Family Opinion → List |
| 食谱公示 | 膳食园方负责人 | List → Tongjianyun Meal Publication → List |
| 食品安全检查 | 膳食园方负责人 | List → Tongjianyun Meal Safety Check → List |
| 学期膳食项目 | 膳食业务经办员 | List → Tongjianyun Meal Term Project → List |
| 每周膳食任务 | 膳食业务经办员 | List → Tongjianyun Meal Weekly Task → List |
| 标准菜品配方审核 | 标准配方审核员 | dish-recipe-review |
| 配餐推荐规则 | 膳食管理员 | meal-menu-rules |
| 食堂账务记录 | 财务经办 | query-report → Tongjianyun Canteen Accounting Records |
| 食堂证照到期提醒 | 膳食业务经办员 | query-report → Tongjianyun Canteen Credential Expiry |
| 监管数据质量 | 膳食业务经办员 | query-report → Tongjianyun Canteen Data Quality |
| 食堂收支报表 | 财务经办 | query-report → Tongjianyun Canteen Income Expense |
| 食材采购报表 | 膳食业务经办员 | query-report → Tongjianyun Canteen Ingredient Purchases |
| 实时库存与效期 | 膳食食品安全监管 | query-report → Tongjianyun Canteen Inventory Batches |
| 食堂经营报表 | 膳食业务经办员 | query-report → Tongjianyun Canteen Operations Report |
| 人员配置分析 | 膳食业务经办员 | query-report → Tongjianyun Canteen Staffing Analysis |
| 食堂盘点报表 | 膳食业务经办员 | query-report → Tongjianyun Canteen Stock Count |
| 供应商对账与结算 | 采购经办 | query-report → Tongjianyun Canteen Supplier Accounts |
| 食材采购与消耗分析 | 膳食业务经办员 | query-report → Tongjianyun Ingredient Analysis |
| 膳食台账 | 膳食业务经办员 | query-report → Tongjianyun Meal Ledger |
| 周食谱报表 | 膳食业务经办员 | query-report → Tongjianyun Weekly Menu |
| 食谱分析 | 膳食业务经办员 | query-report → Weekly Recipe Nutrition Analysis |
