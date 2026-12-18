# 食材损耗监管

「区域监管中心 → 库存监管 → 食材损耗监管」提供损耗记录、学校损耗分析、食材损耗分析、异常损耗监管四个视图。默认查询本月至今。清空筛选后可查看全部历史记录。右侧抽屉始终展示选定单据的整单明细。监管页只读，不代学校审核或调整库存。

## 本机试用

从仓库或解压根目录运行。示例在独立临时目录内创建数据，使用 Python 3.10 及以上版本和 Werkzeug 3.1。

```powershell
python -m pip install 'Werkzeug>=3.1,<4'
$pkg = 'tongjianyun.tongjianyun_supervision.returns_plugin'
$files = 'tongjianyun/tongjianyun_supervision/returns_plugin'
$data = Join-Path ([IO.Path]::GetTempPath()) ('loss-demo-' + [guid]::NewGuid().ToString('N'))
python -m $pkg --home $data stock-school DEMO-01 示例学校
python -m $pkg --home $data account reviewer
python -m $pkg --home $data loss-grant reviewer DEMO-01 查看 金额 附件 导出
python -m $pkg --home $data loss-rule DEMO-01 2026-01-01 --category 蔬果类 --threshold 5 --frequency 3 --days 7
python -m $pkg --home $data stock-import "$files/loss-example.json"
python -m $pkg --home $data loss-note "$files/loss-note-example.json"
python -m $pkg --home $data serve --local-http
```

访问 `http://127.0.0.1:8765/regional-returns/losses/`，使用 reviewer 登录，选择 2026 年 1 月 1 日至 31 日。样例包含普通损耗 3 kg 和确认盘亏 1 kg，合计 18 元。正常耗用 36 kg，合计 162 元。综合损耗率为 10%，账存 55 kg。示例数据更新至 2 月 1 日，足以覆盖所选历史月份。

## 接入与授权

使用原[插件私有目录和账号](README.md)。升级后首次执行 CLI 会补建损耗表，旧库存流水中的“损耗”和“耗用”会自动纳入查询。原来未保存的价格不以当前价补算，缺少历史单价的金额标为待核价。已经有账号时无需再执行 account。菜单网关转发根路径 HEAD 响应中的 X-TJY-Plugin 和 X-TJY-Losses。可直接访问插件页面。

- 以 `loss-grant 用户名 学校编码 查看 [金额] [附件] [导出]` 单独设置该校权限。重复执行替换该校配置。撤销使用 `loss-grant 用户名 学校编码 撤销`。已有库存、盘点和退库权限不会自动开通损耗监管。
- 列表、明细、附件、预览和 CSV 按当前权限读取。有匹配学校未授权金额时，跨校合计隐藏，导出省略所有单价及金额列。仅在结果覆盖的每所学校均已授权导出时开放相应导出。单次最多五万行。原始照片和说明文字可能包含金额或个人信息，请按内容授权。
- 学校按[库存流水协议](STOCK.md)发送已过账数据。承载业务数据的存储、认证和同步均在插件内。业务人员可通过 `stock-import 路径` 导入同格式清单，见[库存示例](loss-example.json)。同一学校、日期、食堂、仓库和单号的损耗行归入同一张单，单号需在这个范围内唯一，审核通过或处理完成后不能再追加食材行。原样重传不会再次扣减。
- 新入库可填食材类别 `category`、规格 `spec`。损耗和耗用行在过账时保留批次对应的价格、类别和规格，后续核价不回写旧单。损耗行另填经办人 `operator`、原因分类 `loss_reason`、说明 `reason`、处理方式 `method`。内置分类有过期变质、储存不当、运输损坏、加工损耗、意外损坏、盘亏确认和其他。
- `receipt_seq`、`issue_seq` 分别引用同校同批次已过账的入库和出库流水序号。只有一笔历史入库时可自动关联，多笔入库须指定来源。缺少可靠关联时显示空值。
- 盘点差异本身不计损耗。确认盘亏时，在原负向“盘点调整”流水标记 `confirmed_loss: true`，可用 `count_seq` 指定同批次最近的盘点流水。该调整金额计入损耗一次，不得重复发送一笔普通损耗。正常耗用、普通出库、退货、调拨和餐后剩余不当作食材损耗。
- 学校审批、处理或补充现场照片时，使用 `loss-note 路径` 或使用该校库存同步密钥向 `POST /regional-returns/api/losses/note` 发送 JSON。见[追加记录示例](loss-note-example.json)。按学校和损耗行序号 `seq` 关联整单。每条记录使用独立 `id`，类型可选现场记录、审核通过、退回补充、处理结果、补充说明。经办人、时间和结论均须提供。审核结果来自学校报送记录。附件使用本地同目录文件名数组，网络提交使用包含 `name`、`base64` 的对象数组。支持 JPEG、PNG 和 PDF，每条最多 5 份，每份最大 8 MiB，网络请求总量上限 12 MiB。

## 统计口径

- 当时单价乘实际损耗数量，以元为单位逐行四舍五入到分。食材损耗分析按类别、食材编码、单位和原因分组，不累加不同单位的数量。
- 综合损耗率按同范围损耗金额除以损耗金额与正常耗用金额之和计算。跨校先汇总金额再计算。仅“耗用”作为正常耗用。可按日期、学校、食堂、仓库和食材类别比较。按原因、关键词、预警或单项食材筛选时暂停比率计算。无金额权限、数据缺价、缺少耗用、分母为零、缺少流水或同步未覆盖所选时段的学校不排名。历史日期结束后已收到完整同步进度时，允许计算该历史时段。排名按损耗率降序，相同百分比并列。
- 预警是筛查提示。默认单笔损耗数量达到变动前批次账存的 5% 提示高损耗。同一学校同一种食材在含当日的 7 天内达到 3 张不同损耗单提示频繁损耗。观察期可跨越查询开始日。另提示原因缺失、库存待核对及审核退回。预警不发送通知。
- 由插件管理员使用 `loss-rule 学校编码 生效日期 --category 类别 --threshold 百分比 --frequency 单数 --days 天数` 配置。省略类别时适用于全校。按损耗发生日优先使用生效的类别规则，其次为学校通用规则，再用默认值。变更采用新生效日期追加，页面“预警规则”可核对历次设置。
- 顶部指标按所有匹配行汇总。异常视图仅列示命中预警的行并按单号归并，导出也仅含异常行。查看详情可核对同张单据内的其余食材。
