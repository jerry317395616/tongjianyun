# 安装与升级

## 环境

项目持续集成的验证环境使用 Linux、Python 3.14、Node.js 24、Yarn 1、MariaDB 11.8 和 Redis。Frappe 与 ERPNext 使用 17 开发基线，Education 提供在园名册。三个上游版本固定在 [引导脚本](../scripts/bootstrap-bench.sh)。请用同一组提交在独立站点验证升级。

生产部署可以使用自己的 Bench 或 [Frappe Docker 自定义镜像](https://github.com/frappe/frappe_docker/blob/main/docs/02-setup/02-build-setup.md)。请把 Frappe、ERPNext、Education 和童健云一起构建，并使用生产环境的数据库、队列、HTTPS、备份和访问控制。

## 安装到已有 Bench

本页对应 `develop`。如需复现旧演示，请使用 [v2.0.1 的安装文档](https://github.com/jerry317395616/tongjianyun/blob/v2.0.1/docs/install.md)。开发分支会继续变化，部署前请记录各应用的提交号。已有童健云的站点直接看[升级、备份和恢复](#升级备份和恢复)。

新站请先安装 ERPNext 并完成基础初始化，确认有根客户组和在途仓库类型，再安装 Education 和童健云。若先装 Education，部分版本会将 Student 建成唯一的根节点，随后初始化客户组会失败。已有业务的站点请先备份并在副本核对客户组树，保留已有客户和分组。

在 Bench 根目录执行。把 `school.example.test` 换成已创建的站点。先用 `list-apps` 确认 ERPNext 已安装。使用班级名册、在读人数或演示数据时，请一并安装匹配版本的 Education。若 Bench 已有童健云源码，可跳过 `get-app`。

```bash
bench --site school.example.test list-apps
bench get-app --branch develop https://github.com/jerry317395616/tongjianyun.git
bench --site school.example.test install-app tongjianyun
bench build --app tongjianyun
bench --site school.example.test list-apps
```

确认列表中出现 `tongjianyun`，重新登录 Desk。在「学校管理中心」核对学校和人员，在「膳食与食堂」核对食堂、仓库、学年和供餐人数。用不同岗位检查[业务权限](business-access.md)，参阅[首次开园与初始化](#首次开园与初始化)，再按[运营检查指南](operations-checks.md)逐项验证。菜单按账号权限显示。

### 可选能力

按需安装下面的 Python 依赖。只运行所需的一行，随后按部署方式重启应用进程。

```bash
# 视频处理
./env/bin/python -m pip install -e './apps/tongjianyun[visual-video]'
# 手机端相关的服务端文字识别
./env/bin/python -m pip install -e './apps/tongjianyun[mobile-ocr]'
```

这些依赖只提供处理能力。摄像头需要 HTTPS 和终端权限，正式采集还需核定点位、时段、用途及授权。参见[视觉核验](ai-visual.md)和[移动工作台](mobile-work.md)。使用钉钉、Flow 或外部模型前分别核对[第三方集成](dingtalk-school-sync.md)和[智能管理](ai-center.md)的配置与数据范围。请将密钥保存在受控环境，公开仓库和问题报告只用占位符。

## 首次启用原生 Flow（可选）

使用站点系统管理员账号进入「膳食与食堂 → 我的工作台」，点击「配置 Flow」。也可从「AI 智能管理中心」顶部进入，无需先建食堂。输入 DeepSeek API Key，点击「验证并启用」。系统向 DeepSeek 官方接口查询可用模型，验证通过后将密钥保存到 Flow Provider 的密码字段，并初始化童健云业务模型与助手。请勿将密钥写入源码、安装脚本或截图。

页面刷新后，具备使用权限的内部账号可在左侧 Dock 的通知图标下方打开 Flow。已经登录的其他用户需刷新页面。家长和供应商仍在各自门户中使用解读功能。对话按服务商规则计费，视频采集和巡检授权需要另行配置。参见[工作台与 Flow 使用说明](desk-operations.md#可选的-frappe-flow)。

## 建立可交互的演示站点

以下操作使用 `develop` 源码。脚本会创建 `$HOME/tjy-demo-bench`，该目录必须尚不存在。请将演示数据与业务站点隔离。在 Linux 上准备 Git、Python 3.14（含 `venv`）、MariaDB 客户端、Redis、Node.js 24 和 Yarn 1。准备一个专用于演示的 MariaDB 库服务和 Redis 实例，默认地址为本机 3306 和 6379。

确认 `python --version` 指向 Python 3.14。在童健云源码目录运行以下命令。脚本会创建 Bench 目录、安装固定版本的依赖、生成演示站点和虚构业务数据。

```bash
bash scripts/bootstrap-bench.sh "$HOME/tjy-demo-bench"
read -rsp '演示数据库管理员密码：' TJY_DB_PASSWORD
printf '\n'
export TJY_DB_PASSWORD
bash scripts/check-site.sh "$HOME/tjy-demo-bench"
unset TJY_DB_PASSWORD
```

可用 `TJY_DB_PORT` 和 `TJY_REDIS_URL` 指定演示服务的端口和 Redis 地址。为演示站点单独设置管理员密码并构建 Desk 资源。以下命令在安装了 Frappe Bench CLI 的环境下运行。

```bash
cd "$HOME/tjy-demo-bench"
bench --site tjy-demo.test set-admin-password
bench setup requirements --node
bench build
bench use tjy-demo.test
bench --site tjy-demo.test serve --port 8000
```

在启动 Bench 的机器上打开 `http://127.0.0.1:8000/desk`，以 `Administrator` 登录，按[十分钟演示](meal-demo.md)查看业务。演示初始化是显式启用的，且只允许在没有其他公司数据的站点执行。

## 首次开园与初始化

园所建档、岗位检查、供应商报价与可选的 Frappe Flow 设置见[工作台与园务助手](desk-operations.md)。

先在 ERPNext 中设置园所公司、库存单位和采购基础资料。在 Education 中核对校历、在读班级和学生的归班信息。在童健云中建立「食堂资质与场所档案」，把公司和仓库绑定到食堂，再开始编排周食谱。账户按园所和岗位分配角色及 User Permission。

安装 Education 后，童健云在安装、升级、完成设置向导和新建园所时自动补齐园所校历及小一班、中一班和大一班。无校历时，学年从 9 月 1 日至次年 7 月 1 日，秋季学期至次年 1 月 31 日，春季学期为 3 月 1 日至 7 月 1 日。暑假期间初始化下一学年。已有本园或共用校历时复用已有记录，并在该学年内补齐与已有学期不重叠的默认学期。

班级可直接用于供餐，课程可稍后关联。已有本园同名班级会复用，跨园重名时在新班级名称后附园所名。新班级优先采用本园当前学年的起止日期，其次采用站点共用学年。尚未设置学年时，使用 9 月 1 日至次年 7 月 1 日。

童健云在安装、升级和新建园所公司时补齐原料仓、厨房仓、隔离仓。ERPNext 自动生成的四个明细仓全部保持初始状态且没有库存或业务引用时，系统清理这四个明细仓，并将公司原有的系统默认仓切换到原料仓。已经使用或调整过的仓库和单据继续保留。

安装结束后，在「工作流」列表可找到「本周供餐」，初始为停用。管理员核对经办和复核岗位后，打开该工作流，勾选「启用」并保存。[本周供餐办理说明](weekly-meal-workflow/README.md)

### 临潼区幼儿园的学年、学期与收费方案

默认按园所站点安装日期创建 9 月 1 日至次年 7 月 1 日的学年。秋季为 9 月 1 日至次年 1 月 31 日，春季为 3 月 1 日至 7 月 1 日。7 月 1 日之后、9 月 1 日之前安装时，创建下一学年。

学年建好后，应用创建小一班、中一班和大一班，供餐班级有效期沿用该学年。已有的本园同名班级会直接复用。

收费方案就绪后，应用创建小班、中班和大班课程，绑定对应班级，并为两个学期分别准备三门课程共用的幼儿观察评价模板。小班和中班报名时按招生学期选用保教费方案，大班使用免保教费方案。

小中班保教费按完整自然月等额设置，秋季 5 个月，春季 4 个月。伙食费按周一至周五、已发布的放假安排和本园的假期列表估算供餐天数，按有供餐的月份生成方案，每月 1 日到期。方案提交后，由园方按公示标准和实际供餐情况办理收费。

园所有独立校历和收费公示时，可在安装前写入站点的 `site_config.json`。以下字段值均为占位说明，请以同一园所的实际资料填写。

```json
{
  "tongjianyun_lintong_education": {
    "calendar_source": "<本园校历文件名或公示链接>",
    "fee_source": "<本园收费公示文件名或链接>",
    "year": {
      "name": "<学年名称>",
      "start_date": "<YYYY-MM-DD>",
      "end_date": "<YYYY-MM-DD>"
    },
    "terms": [
      {
        "name": "<学期名称>",
        "start_date": "<YYYY-MM-DD>",
        "end_date": "<YYYY-MM-DD>",
        "tuition": { "first_date": "<实际首期日期>", "months": "<应收月数，用 JSON 整数填写>" },
        "meals": {
          "<有供餐的月份 YYYY-MM>": {
            "due_date": "<公示到期日期 YYYY-MM-DD>",
            "serving_days": "<计划供餐天数，用 JSON 整数填写>"
          }
        }
      }
    ]
  }
}
```

应用按校历创建学年和各学期。保教费每学期一份方案，按已确认的月份等额设置。伙食费按有供餐的月份分别建立方案，使用各月公示的到期日和一条占当月金额 100% 的付款条件。符合配置校验的方案随安装提交。园方按公示金额办理实际收费。

已有站点补齐资料后，用以下命令同步。命令会列出成功创建、提交和待核对的项目。

```bash
bench --site school.example.test execute tongjianyun.setup.education_fee_templates.submit_configured
```

### 内置标准食材与营养数据

安装童健云后，打开「膳食与食堂 → 标准食材库」即可按分类查找食材。应用随附中国疾控中心营养与健康所食物营养成分查询平台 2026 年 11 月 30 日的 1,356 条食材及其营养数据，每条配有一张生成的食材示意图。数据和图片随应用离线安装。[食物营养成分查询平台](https://nlc.chinanutri.cn/fq/)

分类保留官网首页的 20 个大类、91 个子类。官网另有菊花和枸杞子两条记录只标为「其它」，新站将它们放在「其它（官网补充分类） → 未分亚类（官网其它）」。

在食材的「营养成分」页可以核对营养档案和来源链接。配方按每 100 克可食部的营养值和配方净用量计算。使用相近食材估算的指标须核对估算标识与来源。仍缺值或计量口径不匹配的项目要单独核实，不能当作零。

已有站点升级时，执行 `bench --site school.example.test migrate` 即可同步这批数据。每种食材按官网编号匹配，同名的不同食品可各自建档。已有的 USDA 五条试点数据继续保留。管理员可以手动重跑标准食材导入，查看结果中 `review` 列出的冲突及原因。

```bash
bench --site school.example.test execute tongjianyun.food_reference_import.install_reference_foods
```

## 升级、备份和恢复

1. 记录站点所有已安装应用的当前提交，使用 `bench --site school.example.test backup --with-files` 备份数据库和公私文件，单独保管站点配置、加密密钥、外部存储配置和自定义部署文件。
2. 把备份恢复到独立站点，切换童健云到目标发布标签或已核对的提交，重建静态资源，再执行 `bench --site school.example.test migrate`。用测试账号复查周报、采购、台账和园所访问权限。
3. 核对记录数量和关键业务状态后，再安排生产升级。遇到需要回退的故障，切回旧版应用及固定依赖，使用该版本对应的升级前备份恢复。保留失败现场日志以便排查。
4. 如果旧站点仍装有 IONE Core，按 [迁移说明](meal-reports.md) 先转移模块归属并验证原单据。之后由管理员在已备份的站点卸载旧应用。

周食谱和相应报表可使用 Frappe 的下载功能。园所数据导出按角色授权执行，交付前请核对范围和字段。公开演示和外部问题反馈统一采用虚构资料。
