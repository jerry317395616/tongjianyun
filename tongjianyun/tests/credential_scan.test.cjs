/* Run with node --test. No browser, site, credential or external request required. */
const test = require("node:test");
const assert = require("node:assert/strict");

global.window = {};
require("../public/js/credential_scan.js");
const Reader = window.TjyCredentialScan;

function fixture(matches, beforeResponse, values = {}) {
	const data = {subject_kind:"食堂"};
	const calls = [];
	class TestReader extends Reader { draw() {} }
	const reader = new TestReader({
		host:{isConnected:true}, live:()=>true, scope:()=>({company:"A",canteen:"K"}),
		read:()=>data, write:async update=>Object.assign(data,update), defaultSubject:()=>true,
		saving:()=>{}, saved:()=>{},
	});
	global.fetch = async (url, req) => {
		const method = url.split(".").at(-1);
		calls.push({method, body:req.body});
		if (method === "recognize") {
			beforeResponse?.(reader, data);
			return {ok:true,json:async()=>({message:{
				notes:[], mode:"test", holder:"模拟甲", pages:1,
				values:{subject_kind:"从业人员", credential_type:"健康证", credential_number:"TEST-1",
					issuer:"虚拟中心", from_date:"2025-01-01", to_date:"2026-01-01", ...values},
			}})};
		}
		if (method === "inspect_fields") return {ok:true,json:async()=>({message:{matches,notes:[]}})};
		if (method === "save_draft") return {ok:true,json:async()=>({message:{name:"example"}})};
		throw new Error(method);
	};
	reader.file = new Blob(["fixture"]);
	return {reader,data,calls};
}

test("unique employee can be prefilled, scan never persists and hand entry survives",async()=>{
	const {reader,data,calls} = fixture([{name:"E1"}],(_,d)=>{d.issuer="人工输入";});
	await reader.scan();
	assert.equal(data.employee,"E1");
	assert.equal(data.issuer,"人工输入");
	assert.equal(data.credential_number,"TEST-1");
	assert.equal(calls[0].body.get("consent"),"");
	assert.deepEqual(calls.map(x=>x.method),["recognize","inspect_fields","inspect_fields"]);
	assert.equal(calls[1].body.has("file"),false);
	await reader.reset();
	assert.equal(data.credential_number,"");
	assert.equal(data.employee,"");
	assert.equal(data.issuer,"人工输入");
});
test("same names, no profiles and conflicting selections require human choice",async()=>{
	for (const matches of [[],[{name:"E1"},{name:"E2"}]]) {
		const {reader,data}=fixture(matches);
		await reader.scan();
		assert.ok(!data.employee);
	}
	const {reader,data} = fixture([{name:"E2"}]);
	Object.assign(data,{subject_kind:"从业人员",employee:"E1"});
	await reader.scan();
	assert.equal(data.employee,"E1");
});
test("ignore late responses after switching scope", async()=>{
	const {reader,data} = fixture([], r=>r.reset());
	await reader.scan();
	assert.equal(data.credential_type,undefined);
});
test("sending a whole page requires a fresh confirmation, saving has a separate confirmation",async()=>{
	const {reader,calls}=fixture([{name:"E1"}]);
	global.confirm=()=>false;
	await reader.scan(true);
	assert.equal(calls.length,0);
	global.confirm=()=>true;
	await reader.scan(true);
	assert.equal(calls[0].body.get("consent"),"send-selected-page-once");
	await reader.scan();
	assert.equal(calls.filter(x=>x.method==="recognize").at(-1).body.get("consent"),"");
	global.confirm=()=>false;
	await reader.save();
	assert.equal(calls.some(x=>x.method==="save_draft"),false);
	global.confirm=()=>true;
	await reader.save();
	assert.equal(calls.at(-1).method,"save_draft");
	assert.equal(calls.at(-1).body.has("file"),true);
});
