// Run the hosted page script with synthetic balance responses and no network.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const script = require("node:fs").readFileSync(__dirname + "/balances.js", "utf8");
const tick = () => new Promise(resolve => setImmediate(resolve));

async function page(approve, overrides = {}) {
  const elements = {}, calls = [], prompts = [];
  const element = () => ({value:"", append(){}, prepend(){}, replaceChildren(){}});
  const current = {id:"a", name:"Inference Credits", version:3, available:10, count:1};
  const target = {id:"b", name:"Clear Brazil", mint:"https://mint.example", unit:"cmu-test",
                  version:7, available:4, count:1, ...overrides};
  vm.runInNewContext(script, {
    window:{addEventListener(){}}, Option:function(){},
    document:{
      getElementById:id => elements[id] ??= element(), createElement:element,
      querySelector:() => ({content:"csrf"}), querySelectorAll:() => []
    },
    confirm(message) { prompts.push(message); return approve; },
    async fetch(url, options) {
      if (url.endsWith("/rates")) return {ok:false};
      if (!options.body) return {ok:true, json:() => [current,target]};
      const data = JSON.parse(options.body);
      calls.push(data);
      return {ok:true, json:() => data.op === "detect" ? {amount:2, credit:"b"} :
        {balance:{...target, available:6, version:8}}};
    }
  });
  await tick();
  elements.credit.value = "a"; elements.credit.onchange();
  elements.input.value = " cashuBsample ";
  elements.input.oninput({inputType:"insertFromPaste"});
  await tick();
  return {elements, calls, prompts};
}

test("paste confirms the detected destination and uses its version", async () => {
  const {elements, calls, prompts} = await page(true);
  assert.match(prompts[0], /Add 2 to Clear Brazil.*\nMint: https:\/\/mint.example/);
  assert.deepEqual(calls, [{op:"detect", token:"cashuBsample"},
    {op:"fund", token:"cashuBsample", credit:"b", version:7}]);
  assert.equal(elements.credit.value, "b");
  assert.equal(elements.input.value, "");
});

test("cancellation keeps the original selection and makes no deposit", async () => {
  const {elements, calls, prompts} = await page(false);
  assert.equal(prompts.length, 1);
  assert.deepEqual(calls.map(c => c.op), ["detect"]);
  assert.equal(elements.credit.value, "a");
  assert.equal(elements.input.value, "");
});

test("blocked destinations never prompt or fund", async () => {
  for (const state of [{pending:2}, {assignment:{}}, {available:999}, {count:100}]) {
    const {calls, prompts} = await page(true, state);
    assert.equal(prompts.length, 0);
    assert.deepEqual(calls.map(c => c.op), ["detect"]);
  }
});
