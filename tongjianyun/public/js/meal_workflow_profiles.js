// Each entry describes a Desk workflow. Section and filter keys refer to native Frappe fields.
(() => {
	const records = {
		"食品留样": {
			icon:"archive", purpose:"每餐按成品留一份实物样本，记录重量、存放位置和照片，保留到期后再登记处置。",
			lookup:["storage_location","查存放位置"], actions:["生成并打印留样标签","留样到期处置"],
			sections:{section_company:"园内餐选厨房执行日，园外餐选已接收的到园交接单。",section_dish:"每份成品单独登记，填写实称重量和存放位置。保存后可上传现场照片。",section_disposed_at:"提交后可打印标签。实际处置时，使用「留样到期处置」记录原因。"}
		},
		"班级进餐反馈": {
			icon:"utensils", purpose:"老师在用餐后登记本班实际就餐人数，按本餐菜品记录幼儿接受程度和剩餐情况。",
			lookup:["service_date","按用餐日期查"], actions:["从本餐选菜"],
			sections:{section_company:"先选班级、日期和餐次，核对实际供餐来源与就餐人数。",section_observations:"点「从本餐选菜」添加观察对象。做过称重的菜品，再填供出量和剩余量。"}
		},
		"特殊餐交接": {
			icon:"handshake", purpose:"把已确认的替代餐交给对应班级和幼儿，留下实际餐品、接餐人和交接时间。",
			lookup:["service_date","按交接日期查"], actions:["选择待交接特殊餐"],
			sections:{section_company:"选定班级和供餐日后，从当日有效的特殊膳食安排中选择幼儿。",section_alternate:"当面核对实际替代餐，记录接餐人和交接时间。"}
		},
		"食品安全检查": {
			icon:"clipboard-check", purpose:"按日管控、周排查或月调度记录现场检查，发现异常时指定整改责任人和期限。",
			lookup:["service_date","按检查日期查"], actions:["查看本期检查"],
			sections:{section_company:"选择食堂、检查日期和检查类型，系统带出相应检查项。",section_checks:"逐项记录现场结果，异常项写清事实及处置。",section_assigned_to:"需要整改时，明确由谁负责、何时完成，并跟进关联整改记录。"}
		},
		"监管整改": {
			icon:"list-checks", purpose:"跟踪每个问题由谁整改、何时到期、凭什么销项。责任人提交处置证据后，由复核人检查结果。",
			lookup:["assigned_to","查责任人"], actions:["提交整改","通过","退回"],
			sections:{section_company:"写明发现的问题，保留来源单据，方便复核时追溯。",section_due_date:"指定整改责任人和期限，核对目前处理进度。",section_rectification:"填写采取的措施并附上证据，复核人记录检查结果。"}
		},
		"家长膳食意见": {
			icon:"message-circle", purpose:"查看家长针对公示食谱提出的意见，记录园方答复，并跟进需要整改的食品安全问题。",
			lookup:["service_date","按反馈日期查"],
			sections:{section_company:"核对家长反馈对应的菜单、日期及具体餐次或菜品。",section_opinion:"保留家长原意，将园方处理结果填写在答复栏。",section_assigned_to:"食品安全问题在这里指定责任人和期限，并查看关联的整改记录。"}
		},
		"食材批次流转": {
			icon:"route", purpose:"从一个批号追溯食材的验收来源、流转仓库和数量，点关联单据查看原始业务。",
			lookup:["lot_number","查供应商批号"],
			sections:{section_company:"先核对食材、供应商批号和有效期。",section_posting_date:"按流转日期核对出入仓库和库存单位数量。",section_source_type:"打开关联验收或库存单据，核查这笔流转的依据。"}
		},
		"食堂资质与场所档案": {
			icon:"warehouse", purpose:"建立园所供餐点，明确在哪里供餐、由谁负责，以及采购验收和厨房领用使用哪些仓库。",
			lookup:["canteen_name","查食堂名称"],
			sections:{section_company:"填写食堂名称、地区和实际供餐方式；涉及委托或园外供餐时补全供餐方资料。",section_raw_warehouse:"核对原料仓、厨房仓、责任人和验收地址，供后续业务引用。"}
		},
		"食堂证照与健康证": {
			icon:"badge-check", purpose:"按食堂、员工或供应商登记证照原件和有效期，供验收核验、到期提醒和续证使用。",
			lookup:["credential_number","查证号"],
			sections:{section_company:"先选证照归属，再选择持证员工或供应商。",section_credential_type:"对照原件录入证号、发证机构和有效起止日期。",section_evidence:"保存后上传证照原件，说明资质范围或适用岗位。"}
		},
		"食堂岗位配置": {
			icon:"users", purpose:"为值勤地点和班次规定最低在岗人数，让人员配置分析能识别缺岗时段。",
			lookup:["designation","查岗位"],
			sections:{days_section:"设置规则起止日期、适用日和最低配置人数。",coverage_section:"填写岗位需要有人值守的开始和结束时间。",load_section:"适用时关联厨房仓与餐次，便于按供餐负荷分析。"}
		},
		"从业人员培训记录": {
			icon:"graduation-cap", purpose:"按员工登记培训主题、学时、考核结果和签到凭据，便于查找待补训人员。",
			lookup:["employee","查参训员工"],
			sections:{section_company:"选择参训员工并核对所属食堂及岗位。",section_topic:"填写培训日期、讲师、学时和考核结果，保存后补充签到或培训证明。"}
		},
		"特殊膳食安排": {
			icon:"leaf", purpose:"为幼儿登记需避开的食材、已确认的替代餐和有效期，供厨房备餐和班级交接引用。",
			lookup:["student","查幼儿"],
			sections:{section_company:"核对幼儿、班级和安排的有效期。",section_avoid:"逐项写明需避开的食材或过敏原，以及已经确认的替代安排。"}
		},
		"供应商对账单": {
			icon:"receipt", purpose:"按供应商和期间汇集已验收的食材，核对数量与单价，将有争议的明细留待处理。",
			lookup:["supplier","查供应商"], actions:["加载已验收对账明细","确认供应商对账","生成采购发票草稿"],
			sections:{section_company:"先选食堂、供应商、期间和币种，再加载已验收明细。",section_items:"逐行核对收货数量与单价，有争议的行勾选暂缓结算并填原因。",section_supplier_statement_no:"核对无争议金额，记录供应商回执和书面确认。"}
		},
		"食堂会计凭证申请": {
			icon:"file-text", purpose:"把食堂资金调整的依据、金额和借贷科目交给财务核对，提交后可生成记账凭证草稿。",
			lookup:["posting_date","按拟入账日期查"], actions:["生成会计凭证草稿"],
			sections:{section_company:"填写业务依据、金额和拟入账日期，保存后上传资金依据。",section_debit_account:"核对借贷科目及适用规则，办理后可查看关联记账凭证。"}
		},
		"采购申请": {
			icon:"shopping-cart", purpose:"把食谱需要采购的食材交给采购审核，逐行核对需求日期、数量、单位和收货仓库。",
			lookup:["schedule_date","按需用日期查"], actions:["下发食堂采购"],
			sections:{}
		},
	};
	const lists = {
		"自定义周食谱":["calendar-days","按供餐周安排各餐菜品和份数，编排完毕后核对采购需求并提交审核。","week_start","按周起始日查"],
		"逐餐供餐与日结":["utensils","打开当天的厨房执行单，按领用备料、逐餐供餐、余料盘点和日结复核依次办理。","meal_date","按供餐日期查"],
		"学期膳食项目":["calendar","按学期组织供餐计划，打开项目查看供餐周、任务进度和对应的业务单据。","responsible_user","查项目负责人"],
		"标准菜品库":["book-open","按菜名查找标准菜品，维护适用餐次、制作配方与食材，供周食谱选菜。","item_name","查菜品名称"],
		"标准食材库":["carrot","按名称查找食材，维护分类、计量单位和采购方式，供配方与采购核算引用。","item_name","查食材名称"],
	};
	const reports = {
		"实时库存与效期":["warehouse","按食材批次和仓库核对现存量，重点查看临期、过期或需要核对的批次。","item_code","查食材"],
		"食堂盘点报表":["scale","核对盘点单上的账面数、实盘数和差异，从差异行追溯盘点依据。","warehouse","选盘点仓库"],
		"监管数据质量":["clipboard-check","找出供餐、资质等业务缺失或异常的记录，核对问题明细并跟进整改。","view","切换统计视图"],
		"膳食台账":["book-open","按供餐日核对实供人数、厨房日结和采购依据，也可切换到餐次或食材流水。","view","选择台账视图"],
		"食材采购报表":["shopping-cart","按采购单据日期查看食材采购与退货，核对供应商及库存单位数量。","supplier","选供应商"],
		"食材采购与消耗分析":["chart-bar","对照期间内的食材采购和厨房耗用，找到偏差较大的食材后查看明细。","item_code","查食材"],
		"膳食质量指标":["chart-bar","按食堂和期间检查各项膳食指标，结合分子、分母和数据依据判断完成情况。","canteen","选食堂"],
		"食堂证照到期提醒":["badge-check","按今天的有效状态找出临期或过期证照，打开证照原单核实续证对象。","canteen","选食堂"],
		"人员配置分析":["users","对照岗位最低配置与排班情况，定位缺岗的班次、岗位和日期。","designation","选岗位"],
		"供应商对账与结算":["receipt","核对供应商的对账金额、发票和已结算金额，定位有争议或尚未结清的明细。","supplier","选供应商"],
		"食堂账务记录":["file-text","按期间追溯食堂的已记账业务，从科目和金额查到对应原单。","canteen","选食堂"],
		"食堂经营报表":["chart-bar","按供餐日对照计划和实际供餐人数，结合日结状态核对食材耗用与损耗成本。","canteen","选食堂"],
		"食堂收支报表":["wallet","按园所和食堂核对期间已确认的收入、费用和收支差额。","canteen","选食堂"],
	};
	frappe.tjyMealWorkflows = {records, lists, reports};
})();
