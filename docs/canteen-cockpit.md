# 智慧食堂驾驶舱

模块 Tongjianyun Cockpit。登录后打开 `/desk/canteen-cockpit`，从顶部切换食堂，点击全屏用于值班大屏。设备点位页可以上传自包含 GLB 2.0 模型（不含 URI、扩展，8 MB 内），默认展示九区示意布局。点位 X、Z 坐标在水平投影中按 0 至 100 标定。没有 WebGL 时使用平面图。浏览器从站点加载本地 Three.js，构建入口见 [scene-runtime.mjs](../tongjianyun/tongjianyun_cockpit/scene-runtime.mjs)。

## 数据与权限

- 童健云管理员和系统管理员管理全站，园务负责人管理授权学校，食品安全员在授权食堂登记，岗位菜单可按校收窄。区域监管需显式授予驾驶舱只读权，台账、经费、报价、视频、抓拍、图片及导出另受相应功能权限约束。校内账号若限制到具体食堂，不展示全校收支。
- 公示资料先脱敏，批量上传可选最多 20 张 JPG 或 PNG，每张不超过 4 MB。由另一名负责人复核后公示。家长公示页仅展示已审核的标题、日期、正文和经复核的公示图片。该链接允许未登录查看，严禁上传身份证号、完整个人健康证等敏感信息。撤下后新请求不能读取相应图片。公示不直接复制员工、陪餐、供应商或视频原件。
- 首页以站点日历为准。就餐人数依已确认日结，按餐次汇总，全天为人次。园外供餐取已接收且已供餐的份数。学校收支按现有经费模型和本位币，缺依据显示空值。采购按已提交、能关联到本食堂周食谱的采购单交易日期，金额按本位币未税金额，品类按物料组。入库按有效关联的采购收货行和对应验收人追溯，累计金额按筛选期计算。
- 本月管控进度以本月截至所选日期有应供餐任务的日、周、月作为分母，按已提交食品安全检查去重。补录台账不能代替正式检查、入库、留样或销毁。
- 每周带量食谱使用已审周食谱、调整和原计价依据。原料为每份生重，成本按每份和计划人数计算，估算营养单独标识。学龄学生可选择年龄和性别，对照[《学生餐营养指南》WS/T 554—2017 表 1](https://www.nhc.gov.cn/ewebeditor/uploadfile/2018/06/20180613135619237.pdf#page=3)。单餐显示对全天目标的贡献，幼儿使用原有周食谱分龄评价。未配置时不判定合格。
- 数据提交成功后推送无业务载荷的刷新信号。首页每 30 秒、二级页面每 60 秒重新核对数据，编辑期间暂缓刷新。环境和视频显示当前状态，时间筛选用于历史记录。历史查询最长 93 天。原始台账可按类别、日期、人员、餐次、关键词查询并导出，导出有操作日志。

## 硬件接入

1. 运维配置专用非管理员 Frappe API 用户，将站点私有配置 `tjy_cockpit_gateway_user` 设置为该用户 ID。无需授予业务岗位。摄像机和分析盒另按[视频网关](video-gateway.md)及[报警上报](alarm-ingest.md)绑定。每个盒子绑定一个实际视频通道，事件中的 camera 必须与其一致。
2. 在设备点位登记设备，设功能区、坐标、离线时间和现场确认的阈值。密钥只在登记或重置时返回一次，停用设备或轮换密钥即可停止旧凭据上报。站点不附带设备账号、密钥、摄像机地址和训练权重。
3. POST HTTPS 路径 `/api/method/tongjianyun.tongjianyun_cockpit.devices.ingest`，请求头 `Authorization: token <API Key>:<API Secret>`、`X-Device-Key: <设备密钥>`。下例为智能留样柜请求示意，实际使用站点本地采集时间。

```json
{"device":"device-id","event":{"event_id":"cabinet-0007","at":"2026-12-21 12:15:00","temp":3,"grams":150,"title":"番茄炒蛋","slot":"午餐","person":"留样员","reference":"sample-id"}}
```

同设备、同事件编号、同报文重复提交返回 duplicate。不同报文复用同一编号会被拒绝。最多补传七天，旧数据只进入历史。现场传感器需按所设离线时间持续上报，不使用默认模拟读数。

| 设备 | event 的其余字段 |
| --- | --- |
| 紫外线灯、高温消毒柜 | minutes 累计运行分钟 |
| 食材库 | temp 摄氏度，rh 相对湿度百分数 |
| 燃气 | gas 浓度 %LEL，阈值按设备及现场配置 |
| 烟感 | count 本周期告警次数 |
| 挡鼠板 | closed 关闭分钟 |
| 智能电子秤 | kg 净重、title 食材、reference 配送明细编号。扫码验收 → 导入称重数据 → 读取电子秤最新净重，仅填未录入行，人工核验后提交 |
| 留样柜 | temp 摄氏度，存入时同时上传 grams、title、slot、person，可选 reference。上传记录与已确认的业务留样分别展示 |
| AI 分析盒 | running 为 0 或 1。抓拍时附 alarm 对象，字段与原报警上报接口一致，occurred_at 需带时区 |

## 可选边缘进程

在学校网关的独立 Python 环境运行 `python edge.py 配置文件.json`，每台设备运行一个实例。环境变量 TJY_GATEWAY_TOKEN 保存 KEY:SECRET，TJY_DEVICE_KEY 保存设备密钥。公共配置字段为 site（HTTPS 站点根地址）、timezone（站点时区）、device（设备 ID）、mode。始终由进程监督器管理重启。

- mqtt 需要 requests、paho-mqtt 2.x。配置 host、port、topic 和可选 CA 路径 ca，设置 MQTT_USER、MQTT_PASSWORD。使用 TLS 和专用主题，设备发送含 event_id、at 的 JSON，QoS 1。上报成功才确认。
- modbus 需要 requests、pymodbus 3.16。配置 host、port、unit、start、count、interval 秒、fields。只读连续保持寄存器，按厂家表定义每项的 offset、signed、factor、bias，例如 `{"temp":{"offset":0,"signed":true,"factor":0.1},"rh":{"offset":1,"factor":0.1}}`。
- video 需要 requests、OpenCV、NumPy，视频地址用 TJY_VIDEO_SOURCE。配置 camera、model（本地 YOLOv8 Detect ONNX 文件，未内嵌 NMS）、size、labels（模型类别顺序）、events（只上报其中的违规类）、confidence（0 到 1）、interval 和 cooldown 秒。需具有对应违规类别的已验证权重，例如 no_hat。只上传命中事件截图，原始视频由视频平台管理。也可由现有硬件盒子直接上报。现场验收需核对通道、时钟、断线、误报和重报，不能用测试事件代替真实联调。
