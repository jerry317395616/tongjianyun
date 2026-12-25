const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = name => fs.readFileSync(require.resolve("../public/js/" + name + ".js"), "utf8");

test("缺少同一张送货单只提示一次，另有短收或其他缺证的食材单列", () => {
	const frappe = {boot:{}, utils:{icon:()=>""}, listview_settings:{}};
	const window = {addEventListener() {}};
	const script = source("canteen_receiving_list").replace("frappe.tjyReceivingBoard={refresh}", "frappe.tjyReceivingBoard={refresh,refreshProgress}");
	vm.runInNewContext(script, {frappe, window, __: String});
	const result = {};
	const lines = Array.from({length:22}, (_, i) => ({
		id:String(i), title:"食材"+i, issues:["缺少送货单"], expected:2, actual:i === 5 ? 1 : 2
	}));
	lines[6].issues.push("缺少合格证");
	frappe.tjyReceivingBoard.refreshProgress({detail:{receipt:"REC", lines}, $:{find:key=>({
		html(text){result[key]=text;return this;}, prop(){}
	})}});
	const html = result[".rc-exceptions"];
	assert.equal(html.match(/缺少送货单/g).length, 1);
	assert.match(html,/影响 22 项/);
	assert.match(html,/食材5.*实收与随货数量不符/);
	assert.match(html,/食材6.*缺少合格证/);
	assert.equal(lines[6].issues.length,2);
});

test("点名沿用授权学校，切换后旧班级请求不能覆盖新名单", async () => {
	let dlg, open, release;
	const calls=[], values={}, box={text(t){this.value=t;},html(t){this.value=t;},find(){return {on(){}};}};
	const frappe = {listview_settings:{}, session:{user:"demo"}, user:{has_role:()=>true},
		utils:{escape_html:String}, datetime:{get_today:()=>"2026-12-25"},
		ui:{Dialog:class {
			constructor(config){dlg=this;this.fields_dict={people:{$wrapper:box}};
				for(const f of config.fields)if(f.fieldname){values[f.fieldname]=f.default;this[f.fieldname]=f;}}
			get_value(k){return values[k];} set_value(k,v){values[k]=v;}
			set_df_property(k,_,opts){values[k]=opts[0];} show(){}
		}},
		xcall:async (key, args)=>{
			if(key.endsWith("schools"))return ["甲","乙"];
			calls.push(args);
			if(!args.batch)return [args.company+"班"];
			if(args.company==="乙")return new Promise(resolve=>{release=resolve;});
			return {rows:[]};
		}};
	vm.runInNewContext(source("meal_rollcall"), {frappe, sessionStorage:{getItem:()=>'{"company":"乙"}'}});
	frappe.listview_settings.Student.onload({page:{add_inner_button(_,fn){open=fn;}}});
	await open();
	await new Promise(resolve=>setImmediate(resolve));
	assert.equal(calls[0].company,"乙");
	values.company="甲";
	await dlg.company.onchange();
	release({rows:[{name:"旧名单",id:"old"}]});
	await new Promise(resolve=>setImmediate(resolve));
	assert.equal(values.batch,"甲班");
	assert.equal(calls.at(-1).company,"甲");
	assert.doesNotMatch(box.value,/旧名单/);
	assert.match(box.value,/没有符合条件/);
});
