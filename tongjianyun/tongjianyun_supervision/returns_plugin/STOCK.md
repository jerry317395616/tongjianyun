# 实时库存监管

「区域监管中心 → 库存监管 → 实时库存监管」显示插件已收到的分校账存。网页每 30 秒查询一次，数据的新鲜度取决于各校报送进度。所有时间按北京时间展示。插件不读取宿主库存，未对接数据源时页面会显示“未接入”。

## 单机验收

依赖 Python 3.10 及以上版本、Werkzeug 3.1。以下命令从解压或仓库根目录运行，使用全新私有目录。样例仅供本机验证。

```powershell
python -m pip install 'Werkzeug>=3.1,<4'
$plugin = 'tongjianyun.tongjianyun_supervision.returns_plugin'
$data = Join-Path ([IO.Path]::GetTempPath()) ('stock-demo-' + [guid]::NewGuid().ToString('N'))
python -m $plugin --home $data stock-school DEMO-01 示例学校
python -m $plugin --home $data account reviewer
python -m $plugin --home $data stock-grant reviewer DEMO-01 查看 金额 导出
python -m $plugin --home $data stock-import tongjianyun/tongjianyun_supervision/returns_plugin/stock-example.json
python -m $plugin --home $data serve --local-http
```

浏览器打开 `http://127.0.0.1:8765/regional-returns/stock/`。样例的大米入库 40 kg、出库 12 kg、领料退库 2 kg，账存 30 kg，金额 156 元。盘点 29 kg，差异为 −1 kg。样例是历史快照，会显示同步超时。重复导入同一文件不会改变库存。

## 启用和授权

沿用[插件运行说明](README.md)中的私有目录、账号、HTTPS 和网关设置。升级已有插件时，使用原私有目录运行一次 CLI 命令创建新增表，已有退库记录和授权保留。菜单服务探测需要保留 `HEAD /regional-returns/` 返回的 `X-TJY-Plugin` 和 `X-TJY-Stock` 两个响应头。直接访问库存页不需要宿主。

1. 每校执行一次 `stock-school 学校编码 学校名称`。已有学校编码必须匹配原校名。
2. 新账号使用 `account 用户名` 交互创建。已有账号跳过此步，重复执行会重置密码。
3. `stock-grant 用户名 学校编码 查看 [金额] [导出]` 替换该账号在该校的库存权限，`stock-grant 用户名 学校编码 撤销` 取消该校库存权限。网页只读。跨校汇总只要有一所参与计算的学校未授权金额，就隐藏合计金额。未授权金额的批次不返回价格。批次导出需要结果覆盖的每所学校授权导出，混合金额权限会省略全部价格列。每次最多导出 5 万条。
4. 需自动同步时，为每个学校单独运行 `stock-key 学校编码`，输出一次专用同步密钥。重新运行使旧密钥失效。学校端保管明文，插件仅保存摘要。让网关转发同步接口的 Authorization 请求头。同步密钥不能查询库存、导出或访问其他学校，浏览器登录账号无法写入流水。

## 数据源接入

学校端在单据过账后推送增量。每校使用单独的有序流水序列，保留已发送记录直到得到确认。手动导入命令 `stock-import 路径` 和网络推送共用相同序列。退库单监管中的清单不会重复计入库存。只有确实改变账存的已过账退货或领料退库才发一条库存流水。

两个接口均使用 HTTPS，提供 `Authorization: Bearer <该校同步密钥>`。

- `GET /regional-returns/api/stock/cursor` 返回学校编码、已接收序号 `through`、数据截止时间 `as_of` 和待补传最高序号 `missing_through`。从 `through + 1` 恢复。
- `POST /regional-returns/api/stock/sync` 使用 `Content-Type: application/json`。请求结构见 [stock-example.json](stock-example.json)。每次最多 2,000 条、4 MiB。成功响应包含 `through`、新增条数 `added` 和是否还需补传 `gap`。HTTP 409 表示缺号，本批没有写入流水，请查询进度并按序补齐。401 表示凭据不匹配。400 表示业务数据未通过校验，整批回滚。

每个请求包含 `school`、`through`、`as_of` 和 `events`。截止时间须包含时区，不能晚于当前时间或早于前次截止时间。流水序号从 1 连续递增。每条 `id` 在校内唯一，建议取来源单据和行号。原样重发可去重，同序号改写会被拒绝。冲销用新的反向流水。没有变动时，数据源核对已无新流水后可用当前序号、最新截止时间和空数组报送心跳。不得用心跳掩盖源系统断连。首次推送空数组且序号为 0 表示已确认空库存。

| 字段 | 约定 |
| --- | --- |
| seq、id、kind、ref、at | 流水序号、唯一标识、业务类型、原单号、含时区的过账时间。同批次按过账时间顺序发送 |
| canteen、warehouse、code、lot | 食堂、仓库、标准食材编码和批次号，与学校共同定位批次。跨校使用一致的标准食材编码 |
| food、unit、supplier、expiry | 新批次必填食材名称和单位。供应商、到期日期可补录。效期采用 YYYY-MM-DD |
| operator、rate、qty | 经办人、人民币批次单价和业务数量。数值最多六位小数，推荐用十进制字符串。金额按批次账存乘单价，四舍五入到分后汇总，缺价时标记待核价 |
| isolated | 新批次可用布尔值声明隔离，之后通过专门流水更新 |

- 期初仅允许在批次首次出现时设置。入库、调入、领料退库增加账存，出库、调出、采购退货、耗用、损耗减少账存。除期初外，方向由业务类型确定，增减量均填正数。调拨的调入和调出一起发送。验收拒收不入账。
- 预留和解除预留只影响可用量。盘点的数量为实盘数量，记录当时实盘减账存的差异。盘点调整按当前未处理差异调整账存，保留盘点后新增的流水。
- 隔离、解除隔离、盘点调整、核价、补录批次均不传数量。核价传新单价。补录批次只可填写缺失的供应商或到期日。
- 库存数量按单位分开。过期、隔离和缺效期批次可用量为零，其他批次可用量为账存减预留且最低为零。到期日在今天至未来 7 天内标记临期。异常按批次去重。默认隐藏已清零且无异常的批次。
- 截止时间超过 15 分钟或流水缺号时保留最后收到的库存，标注超时或待补传。未接入学校不当作零库存。查看同步状态可核对每校的截止时间和最后收到的序号。
