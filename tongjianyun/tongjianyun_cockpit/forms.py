"""Typed fields shared by the editor, validation, record detail and CSV."""

from datetime import date, time
from tongjianyun.canteen_ops import common as c
from .access import text

# * indicates mandatory. Older flat records remain readable.
SCHEMAS = {
    "工作会议及培训": "*主题 *参加人数:int 主讲人 培训时长分钟:qty",
    "监督检查": "检查类型 检查结果:正常/异常 发现问题 整改期限:date",
    "岗前健康检查": "*班次:晨检/午检/晚检 *检查人数:int 异常人数:int 处置措施",
    "食堂陪餐": "*陪餐职务 *陪餐时间:time 评价:满意/一般/待改进 改进意见",
    "食品及相关用品": "*批号 供货单位 *数量:qty 计量单位 验收结果:合格/退回",
    "食品留样": "存放位置 留样温度℃:temp 样品编号",
    "取样": "*样品编号 *取样时间:time *取样量克:qty 检验单位 检验结果",
    "餐厨垃圾回收": "*回收单位 *回收时间:time *回收重量千克:qty 交接人",
    "紫外线消毒灯": "*设备编号 *累计运行分钟:qty 消毒区域",
    "高温消毒柜": "*设备编号 *累计运行分钟:qty 最高温度℃:temp",
    "食材库温湿度": "*库房 *温度℃:temp *湿度百分比:pct",
    "可燃气体": "*点位 *浓度%LEL:pct *阈值%LEL:pct",
    "感烟火灾": "*点位 *报警次数:count 处置措施",
    "挡鼠板": "*点位 *关闭分钟:qty 状态:关闭/开启",
    "病媒生物防控": "*防控区域 *病媒种类 *防控措施 复查日期:date",
    "投诉处理": "*受理编号 投诉类别 *处置状态:受理/跟进/办结 处理结果",
    "日管控": "*检查区域 *风险项数:count 整改措施 复核人",
    "周排查": "*排查范围 *问题数:count 隐患清单 责任人",
    "月调度": "*主持人 *调度结论 下月安排 跟进日期:date",
    "反食品浪费登记": "剩余原因 处置去向 复核人",
    "供应商补充资料": "*档案类型:配送车辆/送货人健康证/采购合同 生效日期:date 车牌号 车型 送货人 联系电话 健康证编号 合同编号 供货范围",
}


def schemas():
    result = {}
    for kind, spec in SCHEMAS.items():
        result[kind] = []
        for item in spec.split():
            label, _, typ = item.lstrip("*").partition(":")
            result[kind].append(
                dict(label=label, type=typ or "text", required=item.startswith("*"))
            )
    return result


FIELDS = schemas()


def validate(kind, data):
    fields = data.get("attributes", {})
    valid = {}
    c.require(isinstance(fields, dict), "请检查专项登记字段")
    for f in FIELDS.get(kind, []):
        name, typ = f["label"], f["type"]
        v = text(fields.get(name, ""), 140, f["required"])
        if not v:
            continue
        if "/" in typ:
            c.require(v in typ.split("/"), "请核对" + name)
        elif typ in ("int", "count", "qty", "temp", "pct"):
            from .devices import number

            n = number(
                v,
                -100 if typ == "temp" else 1 if typ == "int" else 0,
                100 if typ == "pct" else 10000000,
            )
            c.require(typ not in ("int", "count") or n.is_integer(), "请填写整数")
        elif typ in ("date", "time"):
            try:
                if typ == "date":
                    date.fromisoformat(v)
                else:
                    time.fromisoformat(v)
            except ValueError:
                c.require(False, "请核对" + name)
        valid[name] = v
    c.require(
        set(fields).issubset({f["label"] for f in FIELDS.get(kind, [])}),
        "请核对所属台账",
    )
    if kind == "岗前健康检查":
        c.require(
            float(valid.get("异常人数", 0)) <= float(valid["检查人数"]),
            "异常人数超出检查人数",
        )
    if kind == "供应商补充资料":
        key = {
            "配送车辆": "车牌号",
            "送货人健康证": "健康证编号",
            "采购合同": "合同编号",
        }[valid["档案类型"]]
        c.require(
            valid.get(key) and (key != "健康证编号" or valid.get("送货人")),
            "请填写" + key + ("和送货人" if key == "健康证编号" else ""),
        )
        end = data.get("end")
        c.require(end or key == "车牌号", "请填写证件或合同有效期")
        if end:
            try:
                finish = date.fromisoformat(end)
                c.require(
                    not valid.get("生效日期")
                    or date.fromisoformat(valid["生效日期"]) <= finish,
                    "有效期早于生效日期",
                )
            except ValueError:
                c.require(False, "请核对有效期")
    return valid
