# 库存监管插件

插件共用私有账号和会话，分开管理[出库单监管](ISSUES.md)、[食材损耗监管](LOSSES.md)、[库存盘点监管](COUNTS.md)、[实时库存监管](STOCK.md)和退库单监管的学校授权。已有账号不会自动获得新权限。

## 退库单监管

独立运行的只读监管台账。用户、授权、会话、单据、原单快照和凭证全部放在插件私有目录的 `returns.sqlite3`。不调用宿主的账号、业务接口或数据库，不写库存流水、采购单或退款记录。页面展示最后一次成功导入的数据。未导入的学校和历史单据不会自动出现。

## 本机试用

需要 Python 3.10 及以上版本和 Werkzeug 3.1，支持从仓库根目录直接运行。以下 PowerShell 示例只在独立的临时目录中写入三张样例单。账号口令交互输入，至少 12 位。

```powershell
python -m pip install 'Werkzeug>=3.1,<4'
$plugin = 'tongjianyun.tongjianyun_supervision.returns_plugin'
$data = Join-Path ([IO.Path]::GetTempPath()) ('returns-demo-' + [guid]::NewGuid().ToString('N'))
python -m $plugin --home $data import tongjianyun/tongjianyun_supervision/returns_plugin/example.json
python -m $plugin --home $data account reviewer
python -m $plugin --home $data grant reviewer DEMO-01 查看 金额 凭证 导出
python -m $plugin --home $data serve --local-http
```

浏览器访问 `http://127.0.0.1:8765/regional-returns/`。样例应显示 3 张记录、2 张退库单、25.50 元退库金额和 1 张拒收单。退出时点右上角“退出”，停止本机服务使用 Ctrl+C。

## 启用与授权

- 正式运行时使用专门的私有目录和服务账号。默认目录是 `~/.tongjianyun/regional-returns`。限制系统文件权限，POSIX 目录使用 0700，Windows 仅允许服务账号和维护人员访问。数据库和导入文件均置于公开目录之外。
- 使用相同的 `--home` 完成首次导入、账号创建和授权。正式环境通过 WSGI 服务加载 `web.App(home)`，保留默认的 HTTPS 安全会话。开发命令 `serve --local-http` 仅供本机验证。会话最多持续 8 小时。
- 保持请求路径 `/regional-returns/` 及其子路径不变。可独立访问，也可经同源 HTTPS 网关接入。网关应仅转发插件的 `tjy_returns` 会话 Cookie，保留根路径 HEAD 响应的 `X-TJY-Plugin` 头。童健云区域菜单识别服务后显示“库存监管 → 退库单监管”。菜单只提供链接，访问数据仍需插件授权。
- `account 用户名` 创建账号或重置密码，重置会注销旧会话。新账号默认没有学校权限。按学校重复执行 `grant 用户名 学校编码 查看 [金额] [凭证] [导出]`，每次替换该校全部权限。使用 `grant 用户名 学校编码 撤销` 取消该校访问。其他学校的授权保持不变。
- 列表、详情、同源记录、凭证和导出均按当前授权读取。若匹配学校中存在未授权导出的学校，需缩小范围。混合金额权限导出会省略全部价格列。凭证原件及原因等自由文本可能包含价格和个人信息，导入前请核对内容，独立控制凭证授权。
- 网页不提供写入或授权接口。按学校准备 UTF-8 JSON 清单，由维护人员用 `import 清单路径` 执行。每次导入仅更新清单包含的单据。每张单据使用该学校、业务类型和单号唯一定位。同版同内容重复导入跳过，修订和取消须提高 `revision`（默认为 1）并提供整张单据及附件。更新会替换旧快照，保留原始清单用于核对。任意记录校验失败会回滚整批。

## 数据口径

参见 [example.json](example.json)。每份清单只含一个学校的 `school`、`title` 和 `documents`。学校编码对应唯一校名。每张单须含业务类型、单号、状态、日期（YYYY-MM-DD）、食堂和 1 至 1000 行食材。

| 业务类型 | 额外必填字段 | 是否纳入已提交退库 |
| --- | --- | --- |
| 采购退货 | 供应商 supplier、仓库 warehouse、入库单 receipt | 是 |
| 领料退库 | 仓库 warehouse、领料单 issue | 是 |
| 验收拒收 | 供应商 supplier、验收单 acceptance | 否 |

- 状态取“已提交”“草稿”“已取消”。页签统计匹配的全部状态，顶部指标仅含匹配的已提交退库。供应商按采购退货记录的供应商名称去重，跨校导入请统一名称。金额按人民币单价乘以正数数量，逐行四舍五入至分后汇总。缺价时标记待核价，金额不代表已退资金。学校、日期等筛选对全部匹配页生效。导出上限为五万行。
- 食材行至少提供 `food`、`qty` 和 `unit`。数量和单价均最多保留六位小数。可提供规格、批次、单价、原单行号及逐行原因。行原因为空时沿用单据原因。没有单价请省略 `rate` 或填 null，零表示已明确的零单价。
- `purchase`、`receipt`、`issue`、`acceptance` 分别记录采购订单、入库单、领料单和验收单号。可在 `sources` 以相同键提供原单快照，学校和单号必须匹配。未提供快照时只显示单号。相关记录按同校同类原单号关联。
- `proofs` 可列出同目录的 PNG、JPEG 或 PDF 文件名，每张单最多 10 份，单份不超过 8 MB。导入会复制文件内容，凭证下载再次核对所属学校、单据和授权。
