// Run the hosted page script with synthetic balance responses and no network.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const script = require("node:fs").readFileSync(__dirname + "/balances.js", "utf8");
const tick = () => new Promise(resolve => setImmediate(resolve));

test("compare by credit and model without adding remote offers to paid choices", async () => {
  const elements = {}, offered = [];
  function element() {
    return {value:"", children:[], dataset:{}, append(...items){this.children.push(...items)},
      prepend(){}, replaceChildren(...items){this.children=items}};
  }
  const el = id => elements[id] ??= element();
  el("comparisons").dataset.enabled = "yes";
  el("credit").value = "a";
  const row = {credit:"a", price:2, route:"same", enabled:true, model:"shared",provider:"test"};
  const context = vm.createContext({
    window:{addEventListener(){},assignments:{choices(){},render(){},offer(card,b,r){offered.push(r)}}},
    Option:function(text,value){this.value=value},
    document:{getElementById:el,createElement:element,querySelector:()=>({content:"csrf"}),querySelectorAll:()=>[]},
    async fetch(url) {
      const data = {
        "/balances/data":[{id:"a",name:"A",available:10},{id:"b",name:"B",available:5}],
        "/balances/metered":{checked:"now",notice:"Comparison only",services:[
          {service:"primary",rows:[{model:"metered-only",provider:"example",rate:"Coding"}]}]},
        "/balances/rates":{offers:[row],service:"primary",checked:"today"},
        "/balances/comparisons":{services:[{service:"other",checked:"today",
          offers:[{...row,price:1},{...row,credit:"b"}]}]}
      };
      return {ok:true,json:()=>data[url]};
    }
  });
  vm.runInContext(script,context);
  await tick();
  assert.equal(el("offers").children.length,3);
  assert.match(el("offers").children[1].children[1].textContent,/other.*Comparison only/);
  el("model").value="shared";
  el("direction").value="model";
  el("direction").onchange();
  assert.equal(el("offers").children[0].textContent,"shared");
  assert.equal(el("offers").children.length,4);
  assert.match(el("offers").children.at(-1).children[3].textContent,/up to 2 calls/);
  assert.equal(el("model").children.length,1);
  assert.ok(offered.length && offered.every(r=>r.service==="primary"));
  const count = offered.length;
  await el("metered").onclick();
  assert.equal(offered.length,count);
  assert.match(el("metered-results").children.at(-1).children[0].textContent,/metered-only/);
  assert.equal(el("model").children.length,1);
  assert.equal(vm.runInContext("snapshot.offers.length",context),1);
});

async function page(overrides = {}, paste = true, exchange = null, sessionWork = null) {
  const elements = {}, calls = [], events = {}, workspace = {};
  const element = () => ({value:"", focus(){}, scrollIntoView(){}, append(){}, prepend(){}, replaceChildren(){}});
  const current = {id:"a", name:"Inference Credits", version:3, available:10, count:1};
  const target = {id:"b", name:"Clear Brazil", mint:"https://mint.example", unit:"cmu-test",
                  version:7, available:4, count:1, ...overrides};
  vm.runInNewContext(script, {
    window:{sessionWork, funding:{}, addEventListener(name, fn){events[name]=fn}}, Option:function(){},
    document:{
      getElementById:id => elements[id] ??= element(), createElement:element,
      querySelector:() => ({content:"csrf"}), querySelectorAll:s => s.includes(".funds") ? [workspace] : []
    },
    confirm() { assert.fail("Unexpected pop-up"); },
    async fetch(url, options) {
      if (url.endsWith("/rates")) return {ok:false};
      if (!options.body) return {ok:true, json:() => [current,target]};
      const data = JSON.parse(options.body);
      calls.push(data);
      if (sessionWork && data.op === "detect") return {ok:false,status:sessionWork.status};
      if (exchange && data.op !== "detect") return {ok:true, json:() => exchange(data, target)};
      return {ok:true, json:() => data.op === "detect" ? {amount:2, credit:"b"} :
        {deposit_status:"complete",balance:{...target, available:target.available + 2, version:9}}};
    }
  });
  await tick();
  elements.credit.value = "a"; elements.credit.onchange();
  elements.input.value = " cashuBsample ";
  elements.input.oninput({inputType:paste ? "insertFromPaste" : "insertText"});
  await tick();
  return {elements, calls, events, target, workspace};
}

test("Available Credits hands unsupported keys to session review only after a definite detection rejection", async () => {
  for (const status of [400, 503]) {
    const reviewed = [];
    const {elements, calls} = await page({}, true, null, {
      status, async reviewCredit(token){ reviewed.push(token); return ""; }
    });
    assert.deepEqual(calls.map(c => c.op), ["detect"]);
    assert.deepEqual(reviewed, status === 400 ? ["cashuBsample"] : []);
    assert.equal(elements.input.value, "");
    assert.equal(elements["deposit-review"].hidden, true);
  }
});

test("inline review shows the detected destination before a single confirmed deposit", async () => {
  const {elements, calls} = await page({available:999});
  assert.deepEqual(calls, [{op:"detect", token:"cashuBsample"}]);
  assert.equal(elements["deposit-review"].hidden, false);
  assert.equal(elements["deposit-title"].textContent, "Add 2 to Clear Brazil?");
  assert.equal(elements["deposit-mint"].textContent, "https://mint.example");
  assert.equal(elements["deposit-unit"].textContent, "cmu-test");
  assert.equal(elements["deposit-total"].textContent, "999 → 1,001");
  assert.equal(elements.input.value, "");
  await Promise.all([elements["confirm-deposit"].onclick(), elements["confirm-deposit"].onclick()]);
  assert.deepEqual(calls.slice(1), [{op:"fund", token:"cashuBsample", credit:"b", version:7}]);
  assert.equal(elements.credit.value, "b");
  assert.equal(elements["deposit-review"].hidden, true);
  assert.match(elements["deposit-status"].textContent, /1,001/);
});

test("manual review also waits for confirmation and cancellation clears the token", async () => {
  const {elements, calls} = await page({}, false);
  assert.equal(calls.length, 0);
  await elements.review.onclick();
  assert.equal(elements["deposit-review"].hidden, false);
  elements["cancel-deposit"].onclick();
  await elements["confirm-deposit"].onclick();
  assert.deepEqual(calls.map(c => c.op), ["detect"]);
  assert.equal(elements.credit.value, "a");
  assert.equal(elements.input.value, "");
  assert.equal(elements["deposit-review"].hidden, true);
});

test("switching balance, leaving the page or a changed version invalidates a review", async () => {
  for (const action of ["switch", "leave", "stale"]) {
    const {elements, calls, events, target} = await page();
    if (action === "switch") elements.credit.onchange();
    if (action === "leave") events.pagehide();
    if (action === "stale") target.version++;
    await elements["confirm-deposit"].onclick();
    assert.equal(elements["deposit-review"].hidden, true);
    assert.deepEqual(calls.map(c => c.op), ["detect"]);
  }
});

test("blocked destinations never offer confirmation or fund", async () => {
  for (const state of [{pending:2}, {assignment:{}}, {count:100}, {funding:2}, {deposit:{amount:2}}]) {
    const {elements, calls} = await page(state);
    assert.equal(elements["deposit-review"].hidden, true);
    assert.deepEqual(calls.map(c => c.op), ["detect"]);
  }
});

test("workspace lists all balances and binds resume and new work independently", async () => {
  const elements = {}, actions = [];
  function element() {
    return {value:"", children:[], dataset:{}, append(...items){this.children.push(...items)},
      replaceChildren(...items){this.children = items}, scrollIntoView(){}};
  }
  const el = id => elements[id] ??= element();
  const row = {credit:"b", route:"imagineif-gemma", price:1, model:"gemma3:1b", provider:"ollama",
    enabled:true, max_tender:1000};
  const report = {id:"r", title:"Plan", charged:2, cap:3, status:"complete", answers:[]};
  const balances = [
    {id:"a", version:4, name:"Inference Credits", reports:[{...report, id:"first"}],
      assignment:{id:"saved", status:"pending", title:"Original", cap:3, charged:1, reserved:8}},
    {id:"b", version:7, name:"ImagineIF Credits", available:29, largest:29, reports:[{...report,...row}]}
  ];
  const context = vm.createContext({
    window:{}, document:{getElementById:el, querySelectorAll:()=>[]}, el, node:(tag,text)=>({...element(),text}),
    clearTimeout, Option:function(text,value){this.text=text; this.value=value}, confirm:()=>true, busy:false, balances,
    snapshot:{offers:[row,
      {...row, route:"router", provider:"openrouter", model:"openrouter://openai/gpt-4.1-nano"},
      {...row, route:"numes", provider:"numes-btc", model:"numes-btc://meta-llama/llama-3.1-8b-instruct"}
    ]}, label:r=>r.model, render(){}, compare(){},
    async request(data){if (data) actions.push({...data}); return balances}
  });
  vm.runInContext(require("node:fs").readFileSync(__dirname + "/assignments.js","utf8"),context);
  const workspace = context.window.assignments;
  workspace.render();
  workspace.choices();
  assert.deepEqual(el("funding").children.slice(1).map(o => o.text), ["Ideas Wizard · ImagineIF Credits"]);
  const option = name => el("funding").children.find(o=>o.text.startsWith(name)).value;
  assert.equal(el("reports").children.length, 2);
  assert.match(el("reports").children[1].children[0].children[1].text,
    /Gemma 3 1B · Ollama · ImagineIF Credits · 2 of 3 credits spent/);
  el("credit").value = "b";
  el("funding").value = option("Ideas Wizard");
  el("funding").onchange();
  el("task").value = "Draft a menu";
  await el("active").children[0].children.at(-1).onclick();
  assert.deepEqual(actions[0],{op:"continue", credit:"a", version:4, id:"saved"});
  await el("run").onclick();
  assert.deepEqual(actions[1],{op:"assign", credit:"b", version:7, route:"imagineif-gemma",
    title:"Draft a menu Suggest three distinct ideas and a practical first step for each.", cap:3, price:1, max_tender:1000});
  const qwen = {credit:"a", route:"metered-openrouter-qwen3-coder", model:"openrouter://qwen/qwen3-coder",
    pricing:"metered-v2", input_per_million:0, cached_input_per_million:0, output_per_million:4000000,
    provider:"openrouter", enabled:true, metered:true, output_limit:16384, max_charge:10000, max_tender:100000, rate_version:"b".repeat(64)};
  context.fetch = async (path, options) => {
    if (path === "/balances/mistral" || path === "/balances/local") return {ok:false};
    assert.equal(path, "/balances/qwen");
    assert.equal(options.headers["X-Taskwell-Pricing"], "metered-v2");
    return {ok:true, json:async()=>qwen};
  };
  el("funding").dataset.metered = "yes";
  Object.assign(balances[0], {assignment:null, largest:700, available:900, version:5});
  await workspace.loadMetered();
  el("funding").value = option("Web App Wizard");
  el("funding").onchange();
  assert.match(el("wizardGuide").children[2].text, /Up to 700 credits/);
  assert.match(el("risk").textContent, /Free input · 4 credits per output token/);
  assert.equal(el("fixedCap").hidden, true);
  el("task").value = "A short plan";
  await el("run").onclick();
  assert.deepEqual(actions[2], {op:"meter", credit:"a", version:5, route:qwen.route,
    title:"A short plan Build a responsive web app. Return one complete, self-contained HTML file with inline CSS and JavaScript.", cap:700, rate_version:qwen.rate_version, mode:"standard"});
  Object.assign(balances[0], {largest:100000, available:200000, fixed_available:0, version:6});
  context.snapshot.offers.push({...row,credit:"a",route:"small"});
  workspace.choices();
  assert.equal(el("funding").children.some(o=>o.value==="small"), false);
  el("funding").value = option("Web App Wizard");
  el("funding").onchange();
  assert.match(el("wizardGuide").children[2].text, /Up to 10,000 credits/);
  assert.match(el("risk").textContent, /100,000-credit token/);
  el("task").value = "Plan";
  await el("run").onclick();
  assert.equal(actions[3].cap,10000);
  qwen.max_charge = 2500;
  el("task").value = "New plan";
  await workspace.loadMetered();
  assert.match(el("wizardGuide").children[2].text, /Up to 2,500 credits/);
  await el("run").onclick();
  assert.equal(actions[4].cap,2500);
  balances[0].assignment = {id:"meter", title:"Calc", model:qwen.model, provider:qwen.provider,
    mode:"standard", phase:"pay", charged:0, reserved:100000, cap:10000, status:"pending",
    failure:"coding_output_limit", counts:{input:60,output:512,limit:512},can_cancel:true};
  workspace.render();
  const text = el("active").children[0].children.map(n => n.text).join(" ");
  assert.match(text, /100,000-credit token reserved · maximum charge 10,000/);
  assert.match(text, /reached its output limit/);
  assert.match(text, /limit 512 · input 60 · output 512/);
  assert.match(text, /Cancel and verify release/);
});

test("QR funding follows the selected credit, displays a request and refreshes only on receipt", async () => {
  const js = require("node:fs").readFileSync(__dirname + "/funding.js","utf8");
  const elements = {}, calls = [], timers = new Map();
  const el = id => elements[id] ??= {dataset:{},getContext:()=>({fillRect(){}})};
  const balance = {name:"Inference Credits",id:"a",available:4,version:3,qr_limit:100000};
  let state = "idle", updated = false;
  const context = {
    window:{addEventListener(){}}, el, balances:[balance], busy:false, selected:()=>context.balances[0],
    setTimeout(fn,ms){timers.set(ms,fn);return ms},clearTimeout(ms){timers.delete(ms)},
    render(id,polling){updated=id==="a" && polling; context.window.funding.show(context.balances[0])},
    async request(body){
      if (!body) return [{...balance,available:14,version:4}];
      calls.push(body.op);
      assert.equal(body.credit,"a");
      if (body.op==="qr-status") return {state,amount:10};
      assert.equal(body.amount,10);
      return {state:"waiting",amount:10,remaining:300,qr:["01","10"]};
    }
  };
  vm.runInNewContext(js,context);
  context.window.funding.show(balance);
  await tick();
  assert.equal(el("qr-amount").max,100000);
  el("qr-amount").value="100001";
  await el("qr-create").onclick();
  assert.match(el("qr-status").textContent,/100,000/);
  el("qr-amount").value="10";
  await el("qr-create").onclick();
  assert.equal(el("qr-image").hidden,false);
  assert.match(el("qr-status").textContent,/10 Inference Credits/);
  assert.equal(balance.available,4);
  assert.equal(el("qr-transit").hidden,true);
  assert.equal(el("qr-settled").hidden,true);
  state = "refreshing";
  await timers.get(4000)();
  assert.equal(el("qr-image").hidden,true);
  assert.equal(el("qr-transit").hidden,false);
  assert.equal(el("qr-image").width,0);
  assert.match(el("qr-status").textContent,/in transit/);
  state = "ready";
  await timers.get(4000)();
  assert.equal(el("qr-transit").hidden,false);
  assert.equal(el("qr-settled").hidden,true);
  assert.equal(balance.available,4);
  state = "complete";
  await timers.get(4000)();
  assert.equal(el("qr-image").hidden,true);
  assert.equal(el("qr-transit").hidden,true);
  assert.equal(el("qr-settled").hidden,false);
  assert.equal(el("qr-image").width,0);
  assert.equal(el("qr-form").hidden,false);
  assert.equal(context.balances[0].available,14);
  assert.ok(updated);
  assert.deepEqual(calls,["qr-status","qr-create","qr-status","qr-status","qr-status"]);

  // Fast settlement skips both intermediate states between polls.
  await el("qr-create").onclick();
  assert.equal(el("qr-settled").hidden,true);
  assert.ok(el("qr-image").width > 0);
  const done = timers.get(4000)();
  await tick();
  assert.equal(el("qr-transit").hidden,false);
  assert.equal(el("qr-settled").hidden,true);
  timers.get(700)();
  await done;
  assert.equal(el("qr-settled").hidden,false);
  for (state of ["preparing","checking","expired","review","disabled"]) {
    await el("qr-create").onclick();
    await timers.get(4000)();
    assert.equal(el("qr-image").hidden,true);
    assert.equal(el("qr-transit").hidden,true);
    assert.equal(el("qr-settled").hidden,true);
  }
});

test("HTML actions are opt-in, local and limited to completed final documents", async () => {
  const elements = {}, sent = [], copied = [], downloads = [];
  let blob, revoke;
  function node(tag, text) {
    return {tag, text, children:[], dataset:{}, events:{},
      append(...items){this.children.push(...items)}, replaceChildren(){this.children=[]},
      setAttribute(k,v){this[k]=v}, addEventListener(k,v){this.events[k]=v},
      showModal(){this.open=true}, close(){this.events.close()}, remove(){this.removed=true},
      click(){downloads.push([this.href,this.download])},
      contentWindow:{postMessage(value){sent.push(value)}}};
  }
  const el = id => elements[id] ??= node("div");
  const html = '<!DOCTYPE html>\n<html lang="en"><body><script>run()</script></body></html>';
  const reports = [html, "Here you go\n\x60\x60\x60html\n"+html+"\n\x60\x60\x60\nDone",
    "normal text", "<html>incomplete", html, html].map((answer,i) => ({
      id:String(i), status:i===4?"cancelled":"complete",title:"Test",model:"test",provider:"test",
      answers:[{step:i===5?"Draft":"Final",answer}]
    }));
  const context = vm.createContext({
    window:{}, document:{getElementById:el, body:node("body"), createElement:node},
    el,node,clearTimeout,setTimeout(fn){revoke=fn},
    navigator:{clipboard:{async writeText(value){copied.push(value)}}},
    Blob, URL:{createObjectURL(value){blob=value;return "blob:test"},
      revokeObjectURL(url){assert.equal(url,"blob:test");blob=null}},
    balances:[{id:"a", name:"Test",reports}]
  });
  vm.runInContext(require("node:fs").readFileSync(__dirname+"/assignments.js","utf8"),context);
  context.window.assignments.render();
  assert.equal(context.document.body.children.length,0);
  const rows = el("reports").children;
  const actions = row => row.children.find(c=>c.className==="html-actions");
  assert.deepEqual(rows.map(row=>!!actions(row)),[true,true,false,false,false,false]);
  assert.equal(rows[1].children.find(c=>c.tag==="details").open,false);
  assert.equal(rows[2].children.find(c=>c.tag==="details").open,true);
  const [preview,download,copy] = actions(rows[1]).children;
  await copy.onclick();
  assert.deepEqual(copied,[html]);
  download.onclick();
  assert.equal(await blob.text(),html);
  assert.deepEqual(downloads,[["blob:test","index.html"]]);
  revoke();
  assert.equal(blob,null);
  preview.onclick();
  const dialog=context.document.body.children[0], frame=dialog.children.at(-1);
  assert.equal(frame.sandbox,"allow-scripts");
  assert.equal(frame.src,"/html-preview");
  frame.events.load();
  assert.deepEqual(sent,[html]);
  dialog.children[0].children[1].onclick();
  assert.equal(dialog.removed,true);
  delete context.navigator.clipboard;
  await copy.onclick();
  assert.match(rows[1].children.find(c=>c.tag==="small").textContent,/manually/);
});

test("redemption locks the workspace until recovery or a definitive rejection", async () => {
  let finish;
  const {elements, calls, workspace, target} = await page({}, true,
    () => new Promise(resolve => { finish = resolve; }));
  const sending = elements["confirm-deposit"].onclick();
  await tick();
  assert.equal(elements.redeeming.hidden, false);
  assert.equal(workspace.inert, true);
  await elements["confirm-deposit"].onclick();
  finish({deposit_status:"pending", balance:{...target, version:8, deposit:{amount:2}}});
  await sending;
  assert.equal(workspace.inert, true);
  assert.equal(elements.redeeming.hidden, true);
  assert.equal(elements["deposit-recovery"].hidden, false);
  const replay = elements["resume-deposit"].onclick();
  await tick();
  assert.equal(elements.redeeming.hidden, false);
  assert.deepEqual(calls[2], {op:"resume-deposit", credit:"b", version:8});
  finish({deposit_status:"complete", balance:{...target, version:9, available:6}});
  await replay;
  assert.equal(workspace.inert, false);
  assert.equal(elements.redeeming.hidden, true);
  assert.equal(elements["deposit-recovery"].hidden, true);
  const rejected = await page({}, true, (_, b) => ({deposit_status:"rejected", balance:b}));
  await rejected.elements["confirm-deposit"].onclick();
  assert.equal(rejected.workspace.inert, false);
  assert.match(rejected.elements["deposit-status"].textContent, /No credits were added/);
});

test("wizards share verified routes without sharing prompts or bypassing eligibility", async () => {
  const elements = {}, actions = [], confirmations = [];
  const el = id => elements[id] ??= {value:"", dataset:{}, children:[], scrollIntoView(){},
    replaceChildren(...items){this.children=items}, append(...items){this.children.push(...items)}};
  const b = {id:"inference", name:"Inference Credits", version:1, available:20000, largest:20000, fixed_available:20};
  const planning = {route:"inference-mistral", credit:b.id, price:1, max_tender:1000,
    model:"openrouter://mistralai/mistral-small-3.2-24b-instruct", provider:"openrouter", enabled:true};
  const coding = {route:"metered-openrouter-qwen3-coder", credit:b.id, metered:true, enabled:true,
    model:"openrouter://qwen/qwen3-coder", provider:"openrouter", max_tender:100000, max_charge:10000,
    output_limit:16384, pricing:"metered-v1", rate_version:"verified"};
  const context = vm.createContext({balances:[b], snapshot:{offers:[planning]}, window:{}, busy:false,
    el, document:{getElementById:el,querySelectorAll:()=>[]}, label:r=>r.model,
    node:(tag,text)=>({text,dataset:{},children:[],append(...items){this.children.push(...items)}}), Option:function(text,value){this.text=text;this.value=value},
    confirm:text=>confirmations.push(text), render(){}, compare(){},
    async request(data){if(data) actions.push(data);return [b]},
    async fetch(path){return {ok:path==="/balances/qwen",json:async()=>coding}}});
  vm.runInContext(require("node:fs").readFileSync(__dirname + "/assignments.js","utf8"),context);
  const workspace = context.window.assignments, picker = el("funding");
  const find = name => picker.children.find(o=>o.text.startsWith(name));
  function choose(name) {picker.value=find(name).value; picker.onchange()}
  workspace.choices();
  assert.equal(find("Web App Wizard"),undefined);
  picker.dataset.metered="yes";
  await workspace.loadMetered();
  el("task").value="My project";
  choose("Web App Wizard");
  assert.equal(el("wizardGuide").children[0].text,"Web App Wizard");
  assert.doesNotMatch(require("node:fs").readFileSync(__dirname + "/balances.html","utf8"), /meterCap|meterMode|meterBudget/);
  choose("Game Wizard");
  assert.equal(el("task").value,"My project");
  assert.match(el("task").placeholder,/matching game/);
  await el("run").onclick();
  choose("Web App Wizard");
  el("task").value="x".repeat(2001);
  await el("run").onclick();
  assert.equal(actions.length,1);
  el("task").value="My project";
  await el("run").onclick();
  assert.match(actions[0].title,/playable game/);
  assert.match(actions[1].title,/responsive web app/);
  for (const a of actions) {
    assert.equal(a.route,coding.route);
    assert.equal(a.credit,b.id);
    assert.equal(a.rate_version,"verified");
    assert.equal(a.mode,"standard");
    assert.equal(a.cap,10000);
  }
  assert.equal(find("Planning Wizard"),undefined);
  assert.equal(find("Recipe Wizard"),undefined);
  const sonar={...planning,route:"inference-sonar-pro",model:"openrouter://perplexity/sonar-pro",max_tender:100000};
  context.snapshot.offers.push(sonar);
  workspace.choices();
  assert.equal(find("Market Research Wizard"),undefined);
  picker.value=sonar.route;
  await el("run").onclick();
  assert.equal(actions.length,2);
  const recipe={...coding, model:planning.model, route:"metered-openrouter-mistral-small",
    output_limit:4096, pricing:"metered-v2", input_per_million:0, cached_input_per_million:0,
    output_per_million:1000000,rate_version:"recipe-version"};
  const local={...recipe,model:"qwen2.5-coder:7b",route:"metered-boumster-qwen25-coder-7b",
    provider:"ollama",output_limit:2048,output_per_million:500000,rate_version:"local-version"};
  context.fetch=async path=>({ok:true,json:async()=>path==="/balances/local"?local:path==="/balances/mistral"?recipe:coding});
  await workspace.loadMetered();
  assert.deepEqual(picker.children.slice(1).map(o=>o.text.split(" · ")[0]).sort(),
    ["Game Wizard","Local Wizard","Planning Wizard","Recipe Wizard","Web App Wizard"]);
  choose("Planning Wizard");
  assert.doesNotMatch(el("risk").textContent,/allergens/);
  el("task").value="Organize a picnic";
  await el("run").onclick();
  assert.equal(actions[2].op,"meter");
  assert.equal(actions[2].route,recipe.route);
  assert.equal(actions[2].mode,"standard");
  assert.equal(actions[2].cap,4096);
  assert.match(confirmations[2], /Spend up to 4,096 credits/);
  assert.match(confirmations[2],/timeline.*Planning Wizard/s);
  choose("Game Wizard");
  choose("Recipe Wizard");
  assert.match(el("wizardGuide").children[2].text,/Up to 4,096 credits/);
  assert.match(el("risk").textContent,/1 credit per output token/);
  el("task").value="A soup for two";
  await el("run").onclick();
  assert.equal(actions[3].mode,"standard");
  assert.equal(actions[3].route,recipe.route);
  assert.equal(actions[3].rate_version,recipe.rate_version);
  assert.equal(actions[3].cap,4096);
  assert.equal(actions[3].op,"meter");
  assert.match(actions[3].title,/A soup for two.*Markdown recipe card/);
  choose("Local Wizard");
  el("task").value="x".repeat(1001);
  el("task").oninput();
  assert.match(el("taskLimit").textContent,/Shorten by 1 /);
  await el("run").onclick();
  assert.equal(actions.length,4);
  el("task").value="x".repeat(998)+"\ny";
  el("task").oninput();
  assert.match(el("taskLimit").textContent,/1000 of 1,000/);
  await el("run").onclick();
  assert.ok(actions[4].title.startsWith("x".repeat(998)+" y Give"));
  assert.equal(actions[4].route,local.route);
  assert.equal(actions[4].cap,1024);
  assert.match(confirmations[4], /Spend up to 1,024 credits/);
  assert.match(confirmations[4], /1 credit per 2 output tokens, rounded up per answer/);
  assert.equal(actions[4].mode,"standard");
  choose("Game Wizard");
  assert.doesNotMatch(confirmations.join(" "),/standard|pass-through/i);
  b.reports=[{id:"research",model:sonar.model,title:"Survey",status:"complete",answers:[
    {step:"Final",answer:"Report [1]\n\nSources\n[1] https://example.org/price\n[2] javascript:bad\n[3] https://user@host/test"}]}];
  context.URL=URL;
  context.clearTimeout=clearTimeout;
  workspace.render();
  const sourceBox=el("reports").children[0].children.find(c=>c.open).children[1];
  assert.equal(sourceBox.children.length,3);
  const link=sourceBox.children[2].children[0];
  assert.equal(link.href,"https://example.org/price");
  assert.equal(link.rel,"noopener noreferrer");
  b.assignment={};
  workspace.choices();
  assert.equal(picker.value,"");
  assert.equal(el("run").disabled,true);
  assert.equal(el("wizardGuide").hidden,true);
});

test("completed reports render on demand with source toggle and private PDF link", async () => {
  const elements = {}, urls = [];
  const node = (tag,text) => ({tag,text,children:[],dataset:{},
    append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items}});
  const el = id => elements[id] ??= node("div","");
  const report = {id:"saved",status:"complete",title:"Research",model:"test",
    answers:[{step:"Final",answer:"## Market"},{step:"Draft",answer:"Notes"}]};
  const context = vm.createContext({el,node,clearTimeout,window:{},
    document:{getElementById:el,createTextNode:v=>v},balances:[{id:"credit",reports:[report]}],
    async fetch(url){urls.push(url);return {ok:true,json:async()=>[{tag:"h2",children:["Market"]}]}}});
  vm.runInContext(require("node:fs").readFileSync(__dirname+"/assignments.js","utf8"),context);
  context.window.assignments.render();
  const row = el("reports").children[0];
  assert.equal(urls.length,0);
  row.open=true;
  await row.ontoggle();
  assert.deepEqual(urls,["/balances/reports/credit/saved/formatted"]);
  const actions = row.children.filter(n=>n.className==="report-actions");
  assert.equal(actions.length,1);
  const [download, toggle]=actions[0].children;
  assert.equal(download.href,"/balances/reports/credit/saved/pdf");
  const [, original, view]=row.children.find(n=>n.tag==="details" && n.open).children;
  assert.equal(view.children[0].tag,"h2");
  assert.equal(original.hidden,true);
  toggle.onclick();
  assert.equal(original.hidden,false);
  assert.equal(view.hidden,true);
  toggle.onclick();
  assert.equal(view.hidden,false);
});

test("wrapped Credit Keys preserve punctuation through review and exchange", async () => {
  const {elements, calls} = await page({}, false);
  elements.input.value = " cashuBAb-\r\n_C\u200BD\u00AD12== ";
  await elements.review.onclick();
  await elements["confirm-deposit"].onclick();
  assert.deepEqual(calls.map(c => c.token), ["cashuBAb-_CD12==", "cashuBAb-_CD12=="]);
});

test("tap, double-click and blocked clipboard select the entire return token", async () => {
  const {elements} = await page({}, false);
  let selections = 0;
  elements.output.value = "cashuBAb-_CD12==";
  elements.output.select = () => { selections++; };
  elements.output.onclick();
  elements.output.ondblclick();
  await elements.copy.onclick();
  assert.equal(selections, 3);
  assert.equal(elements.output.value, "cashuBAb-_CD12==");
});

test("cash-out defaults to Bech32m and switches locally without another withdrawal", async () => {
  const {elements, calls, events} = await page({}, false, (_, balance) => ({
    balance: {...balance, id:"a", pending:2}, token:"cashuBoriginal", shared_token:"cashub1shared"
  }));
  await elements.resume.onclick();
  const format = elements["token-format"];
  assert.equal(elements.output.value, "cashub1shared");
  format.value = "cashuB";
  format.onchange();
  assert.equal(elements.output.value, "cashuBoriginal");
  format.value = "bech32m";
  format.onchange();
  assert.equal(elements.output.value, "cashub1shared");
  assert.deepEqual(calls.map(c => c.op), ["resume"]);
  events.pagehide();
  format.onchange();
  assert.equal(elements.output.value, "");
});

test("workspace orders dated results across balances and separates credit history", () => {
  const elements = {};
  const node = (tag,text) => ({tag,text,children:[],dataset:{},
    append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items}});
  const el = id => elements[id] ??= node("div","");
  const report = (title,finished_at) => ({id:title,title,finished_at,status:"complete",
    model:"test",answers:[],charged:5,cap:10});
  const balances = [
    {id:"a",name:"First",spent:5,reports:[report("Legacy")]},
    {id:"b",name:"Second",spent:12,monthly:{"2025-01":12},
     charges:[{at:1735689600000,task:"Latest",amount:12,model:"test"}],
     reports:[report("Latest",1735689600000),report("Earlier",1735689500000)]}
  ];
  const context = vm.createContext({el,node,clearTimeout,window:{},document:{getElementById:el},balances});
  vm.runInContext(require("node:fs").readFileSync(__dirname+"/assignments.js","utf8"),context);
  context.window.assignments.render();
  assert.deepEqual(el("reports").children.map(r=>r.children[0].text.trim()),["Latest","Earlier","Legacy"]);
  assert.equal(el("historyCredit").value,"b");
  assert.equal(el("charges").children[0].children[1].text,"12 credits");
  el("historyCredit").value="a";
  el("historyCredit").onchange();
  assert.equal(el("historyTotals").children[1].children[0].text,"5");
  assert.match(el("months").children[0].text,/dates unavailable/);
  assert.equal(el("charges").children[1].children[0].text,"Legacy");
});

test("completed work requires inline confirmation before deletion", async () => {
  const elements = {}, calls = [];
  const node = (tag,text) => ({tag,text,children:[],dataset:{},focus(){},
    append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items}});
  const el = id => elements[id] ??= node("div","");
  const saved = {id:"done",status:"complete",title:"Meal",model:"test",answers:[]};
  const balance = {id:"a",version:3,name:"Credits",reports:[saved,{...saved,id:"stop",status:"stopped"}]};
  const context = vm.createContext({el,node,clearTimeout,window:{},document:{getElementById:el},
    balances:[balance],busy:false,render(){context.window.assignments.render()},
    async request(data){calls.push({...data});return {balance:{...balance,version:4,reports:balance.reports.slice(1)}}}});
  vm.runInContext(require("node:fs").readFileSync(__dirname+"/assignments.js","utf8"),context);
  context.window.assignments.render();
  const [done,stopped] = el("reports").children;
  const actions = row => row.children.find(c=>c.className==="delete-taskwell");
  assert.equal(actions(stopped),undefined);
  const [start,panel] = actions(done).children;
  start.onclick();
  assert.equal(panel.hidden,false);
  panel.children[1].onclick();
  assert.equal(panel.hidden,true);
  assert.equal(calls.length,0);
  start.onclick();
  await panel.children[2].onclick();
  assert.deepEqual(calls,[{op:"delete-report",credit:"a",version:3,id:"done"}]);
  assert.equal(el("reports").children.length,1);
  assert.equal(el("reports").children[0],stopped);
});

test("Continue Taskwell confirms fresh terms and sends only the selected version ID and change", async () => {
  const elements = {}, actions = [], confirmations = [];
  const node = (tag,text) => ({tag,text,value:"",dataset:{},children:[],focus(){},scrollIntoView(){},
    append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items}});
  const el = id => elements[id] ??= node("div","");
  const offer = {credit:"a",model:"openrouter://qwen/qwen3-coder",route:"metered-openrouter-qwen3-coder",
    provider:"openrouter",rate_version:"fresh",enabled:true,metered:true,max_charge:10000,max_tender:100000,
    pricing:"metered-v2",input_per_million:0,output_per_million:1000000,output_limit:16384};
  const saved = {id:"original",title:"Build app",status:"complete",model:offer.model,mode:"standard",
    rate_version:"old",charged:300,cap:1000,answers:[{step:"Final",answer:"Private prior answer"}]};
  const b = {id:"a",name:"Inference Credits",version:1,available:700,largest:700,reports:[saved]};
  const context = vm.createContext({el,node,clearTimeout,window:{},document:{getElementById:el,querySelectorAll:()=>[]},
    balances:[b],busy:false,snapshot:null,render(){},compare(){},Option:function(text,value){this.value=value},
    confirm(text){confirmations.push(text);return confirmations.length>1},
    async request(data){if(data) actions.push({...data}); return [b]},
    async fetch(path){return {ok:path==="/balances/qwen",json:async()=>offer}}});
  el("funding").dataset.metered="yes";
  vm.runInContext(require("node:fs").readFileSync(__dirname+"/assignments.js","utf8"),context);
  const workspace = context.window.assignments;
  workspace.render();
  await workspace.loadMetered();
  const panel = el("reports").children[0].children.find(n=>n.className==="revision");
  const [start,form,status]=panel.children;
  assert.equal(start.text,"Continue Taskwell");
  start.onclick();
  const picker=form.children[0].children[0].children[0];
  picker.value="1";
  picker.onchange();
  const input=form.children[1].children[0], review=form.children[3];
  input.value="Add dark mode";
  b.pending=700;
  await review.onclick();
  assert.match(status.textContent,/pending/);
  b.pending=0;
  await review.onclick();
  assert.equal(actions.length,0);
  assert.match(confirmations[0],/700 Inference Credits/);
  b.version=2;
  b.largest=400;
  await review.onclick();
  assert.match(confirmations[1],/400 Inference Credits/);
  assert.deepEqual(actions,[{op:"meter",credit:"a",version:2,route:offer.route,parent:"original",
    parent_store:"a",wizard:"Game Wizard",instruction:actions[0].instruction,
    title:"Add dark mode",rate_version:"fresh",cap:400,mode:"standard"}]);
  assert.match(actions[0].instruction,/game/i);
});

test("Test Drive reset warns about uncollected change and binds confirmation to the reviewed visit", async () => {
  const elements = {}, calls = [], destinations = [];
  const element = () => ({value:"",dataset:{},focus(){},setAttribute(){},append(){},prepend(){},replaceChildren(){}});
  const el = id => elements[id] ??= element();
  const balance = {id:"a",name:"Inference Credits",version:4,available:0,pending:1250,reports:[],spent:50};
  el("credit").value="a";
  el("rateDetails").hidden=true;
  let status=409;
  vm.runInNewContext(script, {
    window:{addEventListener(){}},Option:function(){},setTimeout(){},
    document:{body:{dataset:{drive:String(Date.now()/1000+3600)}},getElementById:el,createElement:element,
      querySelector:()=>({content:"csrf"}),querySelectorAll:()=>[]},
    location:{replace(url){destinations.push(url)}},
    async fetch(url,options) {
      if (url.endsWith("/rates")) return {ok:false};
      if (url==="/testdrive/data") return {ok:true,json:()=>[balance]};
      calls.push([url,options]);return {status};
    }
  });
  await tick();
  assert.equal(el("driveReset").hidden,false);
  el("driveClear").onclick();
  assert.match(el("clearAmount").textContent,/1,250 Inference Credits/);
  assert.equal(el("discardDrive").disabled,true);
  await el("discardDrive").onclick();
  el("clearConsent").checked=true;
  el("clearConsent").onchange();
  el("keepDrive").onclick();
  assert.equal(el("clearConsent").checked,false);
  assert.equal(calls.length,0);
  async function discard() {
    el("driveClear").onclick();
    el("clearConsent").checked=true;
    el("clearConsent").onchange();
    await el("discardDrive").onclick();
  }
  await discard();
  assert.equal(calls[0][0],"/testdrive/clear");
  assert.equal(calls[0][1].headers["X-Taskwell-Versions"],'{"a":4}');
  assert.equal(calls[0][1].headers["X-Taskwell-Confirm"],"discard-credit-keys");
  assert.match(el("clearStatus").textContent,/Nothing was cleared/);
  assert.equal(destinations.length,0);
  status=204;
  el("output").value="saved-token";
  el("task").value="private task";
  await discard();
  assert.equal(el("output").value,"");
  assert.equal(el("task").value,"");
  assert.deepEqual(destinations,["/testdrive"]);
});

test("guest can revise a completed version until collecting change or running out", async () => {
  const elements={}, calls=[];
  const node = (tag,text) => ({tag,text,value:"",dataset:{},children:[],focus(){},scrollIntoView(){},
    setAttribute(){},prepend(){},append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items}});
  const get = id => elements[id] ??= node("div","");
  const model="openrouter://qwen/qwen3-coder";
  const offer={credit:"a",model,route:"metered-openrouter-qwen3-coder",provider:"openrouter",
    rate_version:"fresh",enabled:true,metered:true,max_charge:10000,max_tender:100000,
    pricing:"metered-v2",input_per_million:0,output_per_million:1000000,output_limit:16384};
  const original={id:"first",title:"App",status:"complete",model,mode:"standard",
    charged:300,cap:1000,answers:[{step:"Final",answer:"Result"}]};
  const b={id:"a",name:"Inference Credits",version:2,available:700,largest:700,count:1,
    pending:0,spent:300,reports:[original]};
  get("credit").value="a";
  get("funding").dataset.metered="yes";
  get("rateDetails").hidden=true;
  const context=vm.createContext({window:{addEventListener(){}},clearTimeout,setTimeout(){},Option:function(){},
    document:{body:{dataset:{drive:String(Date.now()/1000+3600)}},getElementById:get,createElement:node,
      querySelector:()=>({content:"csrf"}),querySelectorAll:()=>[]},
    confirm:text=>text.includes("700 Inference Credits"),
    async fetch(url,opts){
      if(url==="/testdrive/qwen")return {ok:true,json:()=>offer};
      if(url==="/testdrive/mistral" || url==="/testdrive/local")return {ok:false};
      assert.equal(url,"/testdrive/data");
      if(!opts.body)return {ok:true,json:()=>[b]};
      const action=JSON.parse(opts.body);
      calls.push(action);
      if(action.op==="withdraw"){
        Object.assign(b,{pending:600,available:0,largest:0,count:0,returned:true});
        return {ok:true,json:()=>({token:"synthetic",balance:b})};
      }
      Object.assign(b,{version:3,available:600,largest:600,spent:400,
        reports:[{...original,id:"next",parent:"first",title:action.title},original]});
      return {ok:true,json:()=>({id:"next"})};
    }});
  vm.runInContext(require("node:fs").readFileSync(__dirname+"/assignments.js","utf8"),context);
  vm.runInContext(script,context);
  await tick();
  const latest=()=>get("reports").children[0];
  const revision=()=>latest().children.find(n=>n.className==="revision");
  assert.equal(get("newWork").hidden,true);
  assert.equal(get("driveFinish").hidden,true);
  assert.equal(get("withdraw").textContent,"Collect change");
  assert.equal(latest().children.some(n=>n.className==="delete-taskwell"),false);
  const [start,panel]=revision().children;
  start.onclick();
  const wizard=panel.children[0].children[0].children[0];
  wizard.value="0";
  wizard.onchange();
  panel.children[1].children[0].value="Add colour";
  await panel.children[3].onclick();
  assert.equal(calls[0].wizard,"Web App Wizard");
  assert.equal(calls[0].parent,"first");
  assert.equal(calls[0].cap,700);
  assert.equal(get("reports").children.length,2);
  assert.equal(latest().open,true);
  assert.ok(revision());
  await get("withdraw").onclick();
  assert.equal(calls[1].op,"withdraw");
  assert.equal(revision(),undefined);
  assert.equal(get("output").value,"synthetic");
  assert.equal(get("driveFinish").hidden,true);
  Object.assign(b,{pending:0,returned:false,spent:1000});
  vm.runInContext('render("a")',context);
  assert.equal(get("driveFinish").hidden,false);
  assert.equal(get("withdraw").hidden,true);
  assert.match(get("driveResult").textContent,/All credits spent/);
  assert.equal(revision(),undefined);
});

test("session inspection matches wizards independently and forgets late replies", async () => {
  const elements = {}, calls = [];
  const el = id => elements[id] ??= {value:"", children:[], append(n){this.children.push(n)},
    replaceChildren(){this.children=[]}};
  let reply;
  const context = vm.createContext({window:{addEventListener(){}}, document:{getElementById:el},
    node:(tag,text)=>({tag,text,append(){}}), csrf:"csrf", el, AbortController, clearTimeout,
    fetch:async (path, options) => {
      if (path === "/balances/session/work") return {ok:true,json:()=>({reports:[],version:0})};
      calls.push([path,options.body]);
      return {ok:true,json:()=>reply};
    }});
  for (const file of ["assignments.js","session_link.js"])
    vm.runInContext(require("node:fs").readFileSync(__dirname+"/"+file,"utf8"),context);
  el("sessionKey").value = "rk-"+"a".repeat(64);
  await el("sessionConnect").onclick();
  assert.equal(calls.length,0);
  const key = "sk-"+"a".repeat(64);
  el("sessionKey").value = key;
  reply = {available:15,reserved:0,state:"active",models:[
    {model:"openrouter://qwen/qwen3-coder",route:"metered-openrouter-qwen3-coder"},
    {model:"qwen3:8b",route:"other"}]};
  await el("sessionConnect").onclick();
  assert.equal(el("sessionKey").value,"");
  assert.match(el("sessionModels").children[0].text,/Web App Wizard, Game Wizard/);
  assert.match(el("sessionModels").children[1].text,/No matching wizard/);
  assert.match(el("sessionAmounts").textContent,/15 available/);
  const refresh = el("sessionRefresh").onclick();
  el("sessionForget").onclick();
  await refresh;
  assert.equal(el("sessionDetails").hidden,true);
  assert.equal(el("sessionAmounts").textContent,"");
  await el("sessionRefresh").onclick();
  assert.deepEqual(calls,Array(2).fill(["/balances/session",key]));
});

test("session-only Web App runs once after approval, refreshes shared balance and renders history",async()=>{
  const elements={}, calls=[];
  const node=(tag,text)=>({tag,text,value:"",dataset:{},children:[],focus(){},scrollIntoView(){},
    setAttribute(){},prepend(){},append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items}});
  const el=id=>elements[id]??=node("div","");
  const model="openrouter://qwen/qwen3-coder", key="sk-"+"a".repeat(64);
  let approved=false, work={reports:[],version:0};
  const context=vm.createContext({window:{addEventListener(){}},clearTimeout,AbortController,
    Option:function(label,value){this.label=label;this.value=value}, balances:[], el,node,csrf:"csrf",busy:false,
    document:{body:{dataset:{}},getElementById:el,createElement:node},
    confirm:text=>approved && text.includes("Spend from this balance?") && !text.includes(key),
    async fetch(url,options){
      if(url==="/balances/session")return {ok:true,json:()=>({
        available:work.version ? 22 : 145611,reserved:0,state:"active",
        models:[{model,route:"metered-openrouter-qwen3-coder"}],
        profiles:[{model,route:"metered-openrouter-qwen3-coder",name:"Inference Credits",rate_version:"rate",pricing:"metered-v2",input_per_million:0,output_per_million:1000000,
               ceiling:10000,tender:100000,balance_limit:2147483647}]})};
      assert.equal(url,"/balances/session/work");
      if(!options.body)return {ok:true,json:()=>work};
      const data=JSON.parse(options.body);
      calls.push(data);
      work={version:2,reports:[{id:"done",model,provider:"openrouter",title:data.title,
        mode:"session",status:"complete",answers:[{step:"Final",answer:"Done",input_tokens:12,output_tokens:8,estimate:8}]}]};
      return {status:202};
    }});
  for(const file of ["assignments.js","session_link.js"])
    vm.runInContext(require("node:fs").readFileSync(__dirname+"/"+file,"utf8"),context);
  await tick();
  el("sessionKey").value=key;
  await el("sessionConnect").onclick();
  assert.equal(el("sessionRun").disabled,false);
  el("sessionWizard").value=el("sessionWizard").children.find(o=>o.label.includes("Web App Wizard")).value;
  el("sessionTask").value="Clock";
  await el("sessionRun").onclick();
  assert.equal(calls.length,0);
  approved=true;
  await Promise.all([el("sessionRun").onclick(),el("sessionRun").onclick()]);
  assert.equal(calls.length,1);
  assert.equal(calls[0].key,key);
  assert.match(calls[0].title,/Clock Build a responsive web app/);
  assert.equal(calls[0].rate_version,"rate");
  assert.match(el("sessionAmounts").textContent,/22 available/);
  assert.equal(el("reports").children[0].dataset.id,"session/done");
  assert.equal(context.balances.length,0);
});

test("ImagineIF session offers only Local Wizard and shows its own rate", async () => {
  const elements = {};
  const el = id => elements[id] ??= {value:"",children:[],append(n){this.children.push(n)},
    replaceChildren(...items){this.children=items}};
  const model = "qwen3:8b", route = "metered-boumster-qwen3-8b-secondary";
  const name = "ImagineIF Credits";
  const context = vm.createContext({window:{addEventListener(){}}, document:{getElementById:el},
    node:(tag,text)=>({tag,text,append(){}}), csrf:"csrf", el, AbortController, clearTimeout,
    Option:function(label,value){this.label=label;this.value=value},
    fetch:async path => ({ok:true,json:()=>path.endsWith("/work") ? {reports:[],version:0} :
      {available:100,reserved:0,state:"active",name,models:[{model,route}],
        profiles:[{model,route,name,pricing:"metered-v2",input_per_million:0,
          output_per_million:5000,ceiling:21,tender:1000}]}})});
  for (const file of ["assignments.js","session_link.js"])
    vm.runInContext(require("node:fs").readFileSync(__dirname+"/"+file,"utf8"),context);
  el("sessionKey").value = "sk-"+"c".repeat(64);
  await el("sessionConnect").onclick();
  assert.equal(el("sessionCredit").textContent,name + " · External key");
  assert.deepEqual(el("sessionWizard").children.map(w=>w.label),["Local Wizard · Qwen3 8B · Boumster"]);
  assert.match(el("sessionTerms").textContent,/1 credit per 200 output tokens/);
  assert.match(el("sessionTerms").textContent,/21 ImagineIF Credits/);
});

for (const hold of [false, true]) test(hold ?
  "managed funding without models shows a balance and permits closure without starting work" :
  "managed funding confirms inline, selects the matching session and sends only its handle",async()=>{
  const elements={}, calls=[];
  const node=(tag,text)=>({tag,text,value:"",dataset:{},children:[],focus(){},scrollIntoView(){},
    setAttribute(){},prepend(){},append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items}});
  const el=id=>elements[id]??=node("div","");
  const model="qwen3:8b", route="metered-boumster-qwen3-8b-secondary", name=hold?"ClearCare":"ImagineIF Credits";
  const handle="managed:"+"a".repeat(32);
  const work={reports:[],version:0,managed:[]};
  const context=vm.createContext({window:{addEventListener(){}},clearTimeout,AbortController,
    Option:function(label,value){this.value=value},balances:[],el,node,csrf:"csrf",busy:false,
    document:{body:{dataset:{}},getElementById:el,createElement:node},confirm:()=>true,
    async fetch(url,options){
      if(!options.body)return {ok:true,json:()=>work};
      const data=JSON.parse(options.body);
      calls.push(data);
      if(url==="/balances/session/work")return {status:202};
      assert.equal(url,"/balances/session/managed");
      if(data.op==="review")return {ok:true,json:()=>({name,action:"create",amount:50,before:0,independent_limit:hold?1000:null,review:"binding"})};
      if(data.op==="fund"){
        work.version++;
        work.managed.push({handle,name});
        return {ok:true,json:()=>({handle,available:50,name})};
      }
      assert.equal(data.op,"connect");
      if(hold)return {ok:true,json:()=>({available:50,reserved:0,state:"active",name,models:[],profiles:[]})};
      return {ok:true,json:()=>({available:50,reserved:0,state:"active",name,models:[{model,route}],
        profiles:[{model,route,name,rate_version:"current",pricing:"metered-v2",input_per_million:0,
          output_per_million:5000,ceiling:21,tender:1000}]})};
    }});
  for(const file of ["assignments.js","session_link.js"])
    vm.runInContext(require("node:fs").readFileSync(__dirname+"/"+file,"utf8"),context);
  await tick();
  if(hold){
    assert.equal(await context.window.sessionWork.reviewCredit("cashuBsynthetic"),"");
    assert.match(await context.window.sessionWork.reviewCredit("cashuBother"),/Finish/);
  }else{
    el("managedToken").value=" cashuB\nsynthe\u200Btic ";
    await el("managedReview").onclick();
  }
  assert.equal(calls[0].token,"cashuBsynthetic");
  assert.equal(el("managedToken").value,"");
  assert.equal(calls.length,1);
  assert.ok(el("managedSummary").textContent.includes("Create a managed balance with 50 "+name));
  if(hold)assert.match(el("managedSummary").textContent,/even if no model accepts/);
  await Promise.all([el("managedApprove").onclick(),el("managedApprove").onclick()]);
  assert.deepEqual(calls.map(c=>c.op),["review","fund","connect"]);
  assert.equal(calls[1].review,"binding");
  assert.equal(el("managedToken").value,"");
  assert.equal(el("sessionCredit").textContent,name+" · Managed by Taskwell");
  if(hold){
    assert.match(el("sessionAmounts").textContent,/50 available/);
    assert.equal(el("sessionBalances").hidden,false);
    const credit=el("sessionBalanceRows").children[0];
    assert.equal(credit.text,"ClearCare · 50 available");
    const pane=credit.children[1];
    assert.equal(pane.tag,"details");
    assert.equal(pane.open,false);
    assert.equal(pane.children[0].text,"Compatible Models (0)");
    assert.equal(pane.children[1].text,"No compatible models yet.");
    assert.equal(el("sessionForm").hidden,true);
    assert.ok(el("managedList").children.some(n=>n.text==="Close balance and collect change"));
    return;
  }
  assert.equal(JSON.parse(el("sessionWizard").value)[0],"local");
  el("sessionTask").value="Write a poem";
  await el("sessionRun").onclick();
  assert.equal(calls[3].op,"start");
  assert.equal(calls[3].key,handle);
  assert.doesNotMatch(JSON.stringify(calls.slice(2)),/cashuBsynthetic/);
});

test("Wizard-first discovery selects the last successful managed balance on ties and sends only the approved handle and rate",async()=>{
  const elements={}, calls=[], approvals=[];
  const node=(tag,text)=>({tag,text,value:"",dataset:{},children:[],focus(){},scrollIntoView(){},
    setAttribute(){},prepend(){},append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items}});
  const el=id=>elements[id]??=node("div","");
  const first="managed:"+"a".repeat(32), second="managed:"+"b".repeat(32);
  const managed=[{handle:first,name:"Inference Credits"},{handle:second,name:"ImagineIF Credits"},
    {handle:"pending",name:"A",action:"topup"},{handle:"closed",name:"B",refund:20}];
  const work={version:7,managed,reports:[{id:"old",model:"qwen3:8b",provider:"ollama",
    wizard:"Local Wizard",source:second,credit:"credit-b",title:"Previous poem",answers:[]}]};
  let offline=false, reserved=0;
  const context=vm.createContext({window:{addEventListener(){}},clearTimeout,AbortController,
    Option:function(label,value){this.label=label;this.value=value},balances:[],el,node,csrf:"csrf",busy:false,
    document:{body:{dataset:{}},getElementById:el,createElement:node},confirm:text=>{approvals.push(text);return true},
    async fetch(url,options){
      if(!options.body)return {ok:true,json:()=>work};
      const data=JSON.parse(options.body);
      calls.push(data);
      if(url==="/balances/session/work")return {status:202};
      const a=data.handle===first;
      if(a && offline)throw Error("unavailable");
      const name=managed[a?0:1].name;
      const models=[{model:"qwen3:8b",route:"metered-boumster-qwen3-8b-"+(a?"coding":"secondary")}];
      if(a) models.push({model:"gemini://gemini-3.1-flash-lite",route:"metered-gemini-3-1-flash-lite"},
        {model:"openrouter://anthropic/claude-sonnet-4.6",route:"metered-openrouter-claude-sonnet-4-6"},
        {model:"demo/new",route:"example"});
      return {ok:true,json:()=>({name,available:a?800:reserved?0:30,reserved:a?0:reserved,state:"active",models,
        profiles:models.map(r=>({...r,name,credit:a?"credit-a":"credit-b",provider:r.model.startsWith("gemini")?"gemini":r.model.startsWith("openrouter")?"openrouter":"ollama",rate_version:r.route,pricing:"metered-v2",input_per_million:0,
          output_per_million:a?500000:5000,ceiling:21,tender:1000}))})};
    }});
  for(const file of ["assignments.js","session_link.js"])
    vm.runInContext(require("node:fs").readFileSync(__dirname+"/"+file,"utf8"),context);
  await tick();
  assert.deepEqual(calls.map(d=>[d.op,d.handle]),[["connect",first],["connect",second]]);
  const {wizardGroup,preferred} = context.window.assignments;
  const local = {id:"local",model:"qwen3:8b",terms:{provider:"ollama"},managed:true};
  assert.notEqual(wizardGroup(local),wizardGroup({...local,model:"qwen2.5-coder:7b"}));
  const shared = {managed:false}, working = {working:true};
  assert.equal(preferred([shared,working,local]),local);
  assert.equal(preferred([shared,working]),working);
  const wizard=el("sessionWizard"), pay=el("sessionPay");
  assert.deepEqual(wizard.children.map(o=>o.label),["Local Wizard · Qwen3 8B · Boumster",
    "Gemini Wizard · Gemini 3.1 Flash-Lite","Strategy Wizard · Claude Sonnet 4.6","General Wizard · demo/new"]);
  assert.equal(el("sessionRun").disabled,false);
  assert.equal(pay.value,pay.children[1].value);
  assert.match(pay.children[0].label,/Inference Credits.*800/);
  assert.match(pay.children[1].label,/ImagineIF Credits.*30/);
  assert.doesNotMatch(JSON.stringify(pay.children),/managed:/);
  el("sessionTask").value="Write a poem";
  await el("sessionRun").onclick();
  assert.match(approvals[0],/ImagineIF Credits.*30 available/);
  assert.equal(calls[2].key,second);
  assert.equal(calls[2].rate_version,"metered-boumster-qwen3-8b-secondary");
  wizard.value=wizard.children.find(o=>o.label.includes("Gemini Wizard")).value;
  wizard.onchange();
  assert.equal(el("sessionPayLabel").hidden,true);
  el("sessionTask").value="Another poem";
  await el("sessionRun").onclick();
  const starts=calls.filter(d=>d.op==="start");
  assert.equal(starts.length,2);
  assert.equal(starts[1].key,first);
  assert.equal(starts[1].rate_version,"metered-gemini-3-1-flash-lite");
  const revision = node("div"), feedback = node("p");
  const previous = {title:"A poem",model:"qwen3:8b",credit:"credit-b",source:second};
  const original = context.window.sessionWork.revisionPicker(node("div"),
    {...previous,credit:"credit-a",source:first});
  assert.equal(original().key,first);
  const choice = context.window.sessionWork.revisionPicker(revision,previous);
  const [modelLabel, balanceLabel, terms] = revision.children;
  const model = modelLabel.children[0];
  assert.equal(balanceLabel.open,false);
  assert.equal(choice().key,second);
  assert.match(terms.textContent,/ImagineIF Credits/);
  assert.doesNotMatch(JSON.stringify(revision),/managed:/);
  model.value=model.children.find(o=>o.label.includes("Gemini Wizard")).value;
  model.onchange();
  assert.equal(choice().key,first);
  assert.match(terms.textContent,/Google may use/);
  assert.equal(await context.window.sessionWork.start("Rewrite", "parent", feedback, choice),true);
  const revised=calls.filter(c=>c.op==="start").at(-1);
  assert.equal(revised.key,first);
  assert.equal(revised.parent,"parent");
  assert.equal(revised.target.wizard,"Gemini Wizard");
  assert.equal(revised.target.credit,"credit-a");
  assert.match(approvals.at(-1),/original instructions.*Gemini Wizard/);
  assert.equal(await context.window.sessionWork.start("Retry","parent",feedback,choice),false);
  assert.equal(calls.filter(c=>c.op==="start").length,3);
  offline=true;
  await el("sessionDiscover").onclick();
  assert.match(el("sessionDiscovery").textContent,/could not be checked/);
  assert.deepEqual(el("sessionBalanceRows").children.map(r=>r.text),[
    "Inference Credits · balance unavailable","ImagineIF Credits · 30 available",
    "A · operation pending"
  ]);
  assert.equal(el("cashoutRows").children[0].children[0].text,"B · 20 awaiting collection");
  assert.match(el("sessionTerms").textContent,/ImagineIF Credits/);
  reserved=30;
  await el("sessionDiscover").onclick();
  assert.match(el("sessionBalanceRows").children[1].text,/0 available · 30 reserved/);
  assert.equal(el("sessionForm").hidden,true);
  assert.equal(el("sessionRun").disabled,true);
});

test("Session progress follows the saved job on reload and strips text Wizard guidance", async()=>{
  const elements={};
  const node=(tag,text)=>({tag,text,value:"",dataset:{},children:[],append(){},replaceChildren(){}});
  const el=id=>elements[id]??=node("div","");
  const job={model:"openrouter://openai/gpt-image-2",wizard:"Image Wizard",title:"A summer picnic"};
  let poll;
  const context=vm.createContext({window:{addEventListener(){}},clearTimeout,setTimeout:fn=>{poll=fn},
    el,node,balances:[],busy:false,document:{body:{dataset:{}},getElementById:el,createElement:node},
    async fetch(){return {ok:true,json:()=>({version:1,running:true,job,reports:[]})}}});
  for(const file of ["assignments.js","session_link.js"])
    vm.runInContext(require("node:fs").readFileSync(__dirname+"/"+file,"utf8"),context);
  await tick();
  const progress=el("sessionProgress");
  assert.equal(progress.textContent,"Image Wizard · GPT Image 2 — Creating your image “A summer picnic”");
  const {sessionProgress,sessionWizards}=context.window.assignments;
  const row={model:"openrouter://qwen/qwen3-coder",route:"metered-openrouter-qwen3-coder"};
  const game=sessionWizards([row]).find(w=>w.id==="game");
  assert.equal(sessionProgress({...row,title:"Make a maze "+game.instruction}),
    "Game Wizard · Qwen3 Coder — Working on “Make a maze”");
  assert.equal(sessionProgress({...row,wizard:"Game Wizard",revision:true,title:"Add a timer"}),
    "Game Wizard · Qwen3 Coder — Revising “Add a timer”");
  assert.match(sessionProgress({title:"🌲".repeat(120)}),/🌲{99}…”$/u);
  assert.equal(sessionProgress(null),"Checking your saved work…");
  await poll();
  assert.match(progress.textContent,/summer picnic/);
});

for (const mode of ["fixed","metered","vector"])
test(mode === "vector" ? "Graphic Design Wizard confirms one capped purchase and displays a private SVG" :
  "Image Wizard confirms one " + mode + " purchase and displays a private PNG", async()=>{
  const vector=mode==="vector", metered=mode==="metered";
  const elements={}, calls=[];
  const node=(tag,text)=>({tag,text,value:"",dataset:{},children:[],focus(){},scrollIntoView(){},
    setAttribute(){},prepend(){},append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items}});
  const el=id=>elements[id]??=node("div","");
  const model=vector ? "cheaperinference://recraft-v4" : "openrouter://openai/gpt-image-2", key="sk-"+"c".repeat(64);
  const image={model,provider:"openrouter",price:5000,max_tender:100000,max_prompt_chars:1500,rate_version:"image-only"};
  if(vector){
    delete image.price;
    Object.assign(image,{provider:"cheaperinference",output_format:"svg",max_charge:1000,
      output_per_million:100000,denominator:1000000});
  }
  if(metered){
    delete image.price;
    Object.assign(image,{max_charge:5000,output_per_million:25000000,denominator:1000000});
  }
  let approved=false, work={reports:[],version:0};
  const context=vm.createContext({window:{addEventListener(){}},clearTimeout,AbortController,
    Option:function(name,value){this.value=value}, balances:[], el,node,csrf:"csrf",busy:false,
    document:{body:{dataset:{}},getElementById:el,createElement:node},
    confirm:text=>approved && text.includes(vector ? "Spend up to 1,000" : metered ? "Spend up to 5,000" : "Spend 5,000") && !text.includes(key),
    async fetch(url,options){
      if(url==="/balances/session")return {ok:true,json:()=>({
        available:vector ? (work.version ? 427 : 1000) : work.version ? 1000 : 6000,reserved:0,state:"active",name:"Inference Credits",
        [vector ? "vector" : "image"]:image,models:[],profiles:[]})};
      assert.equal(url,"/balances/session/work");
      if(!options.body)return {ok:true,json:()=>work};
      const data=JSON.parse(options.body);
      calls.push(data);
      work={version:2,reports:[{id:"done",model,provider:image.provider,title:data.title,
        mode:"session",status:"complete",answers:[],image:{charged:5000,remaining:1000,expires_at:Date.now()/1000+3600}}]};
      if(vector) Object.assign(work.reports[0].image,{charged:573,remaining:427,terms:image,usage:{svg_tokens:5721}});
      if(metered) Object.assign(work.reports[0].image,{charged:4900,remaining:1100,terms:image,
        usage:{prompt_tokens:99,completion_tokens:196,total_tokens:295}});
      return {status:202};
    }});
  for(const file of ["assignments.js","session_link.js"])
    vm.runInContext(require("node:fs").readFileSync(__dirname+"/"+file,"utf8"),context);
  await tick();
  el("sessionKey").value=key;
  await el("sessionConnect").onclick();
  assert.equal(JSON.parse(el("sessionWizard").value)[0],vector ? "vector" : "image");
  if(vector) assert.match(el("sessionTerms").textContent,/Recraft V4.*1 Inference Credit per 10 SVG tokens/);
  if(metered) assert.match(el("sessionTerms").textContent,/25 Inference Credits per output token/);
  assert.match(el("sessionTerms").textContent,/24 hours/);
  el("sessionTask").value="A summer picnic";
  await el("sessionRun").onclick();
  assert.equal(calls.length,0);
  approved=true;
  await Promise.all([el("sessionRun").onclick(),el("sessionRun").onclick()]);
  assert.deepEqual(calls,[{op:"image",key,rate_version:"image-only",title:"A summer picnic",version:0}]);
  const report=el("reports").children[0];
  if(vector) assert.ok(report.children.some(e=>e.text?.includes("5,721 SVG tokens")));
  if(metered) assert.ok(report.children.some(e=>e.text?.includes("196 output tokens")));
  assert.equal(report.children.find(e=>e.tag==="img").src,"/balances/session/images/done");
  const links=report.children.find(e=>e.className==="report-actions").children;
  assert.equal(links[0].download,vector ? "taskwell-done.svg" : "taskwell-done.png");
  if(vector) assert.match(links[1].text,/Save as PDF/);
  else assert.equal(links[1].href,"/balances/reports/session/done/pdf");
  assert.equal(el("sessionForm").hidden,true);
});

test("My Wizards excludes old credits from totals, new purchases and revisions while showing recovery", async()=>{
  const elements={}, payments=[], requests=[];
  const node=(tag,text)=>({tag,text,value:"",dataset:{},children:[],focus(){},scrollIntoView(){},
    append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items}});
  const el=id=>elements[id]??=node("div","");
  el("funding").dataset={metered:"yes",unified:"yes"};
  const handle="managed:"+"d".repeat(32), name="Inference Credits";
  const offer={credit:"a",model:"openrouter://qwen/qwen3-coder",route:"metered-openrouter-qwen3-coder",
    provider:"openrouter",rate_version:"working-rate",enabled:true,metered:true,max_charge:10000,max_tender:100000,
    pricing:"metered-v2",input_per_million:0,output_per_million:1000000,output_limit:16384};
  const b={id:"a",name,version:4,available:700,largest:700,reports:[]};
  const work={version:9,managed:[{handle,name},{name:"Other",action:"topup",handle:"pending"}],reports:[]};
  const context=vm.createContext({el,node,clearTimeout,AbortController,window:{addEventListener(){}},
    document:{getElementById:el,querySelectorAll:()=>[]},csrf:"test",busy:false,balances:[b],
    render(){},compare(){},Option:function(label,value){this.label=label;this.value=value},
    confirm:()=>true,async request(data){if(data) payments.push(data);return [b]},
    async fetch(path,options){
      if(path==="/balances/session/work"){
        if(!options.body)return {ok:true,json:()=>work};
        requests.push(JSON.parse(options.body));return {status:202};
      }
      if(path==="/balances/session/managed")return {ok:true,json:()=>({
        state:"active",name,credit:b.id,available:300,reserved:0,models:[offer],
        profiles:[{...offer,name,rate_version:"managed-rate",ceiling:300,tender:100000}]})};
      return {ok:path==="/balances/qwen",json:()=>offer};
    }});
  for(const file of ["assignments.js","session_link.js"])
    vm.runInContext(require("node:fs").readFileSync(__dirname+"/"+file,"utf8"),context);
  await tick();
  await context.window.assignments.loadMetered();
  assert.equal(el("manageCredits").open,true);
  assert.ok(el("managedList").children.some(c=>c.text==="Resume top-up"));
  assert.deepEqual(el("sessionWizard").children.map(o=>o.label),["Web App Wizard · Qwen3 Coder","Game Wizard · Qwen3 Coder"]);
  const pay=el("sessionPay");
  assert.equal(pay.value,pay.children.find(o=>o.label.includes("Managed by Taskwell")).value);
  assert.equal(el("sessionRun").disabled,false);
  assert.equal(el("sessionPayLabel").open,false);
  const total=el("sessionBalanceRows").children[0];
  assert.match(total.text,/300 available/);
  assert.equal(pay.children.length,1);
  assert.equal(el("sessionPayLabel").hidden,true);
  const revision=node("div");
  const pick=context.window.sessionWork.revisionPicker(revision,
    {model:offer.model,provider:offer.provider,title:"Prior task",wizard:"Web App Wizard"},b.id);
  const modelSelect=revision.children[0].children[0];
  modelSelect.value=modelSelect.children.find(o=>o.label.includes("Web App Wizard")).value;
  modelSelect.onchange();
  assert.equal(pick().key,handle);
  assert.equal(pick().terms.rate_version,"managed-rate");
  el("sessionTask").value="Make a clock";
  await el("sessionRun").onclick();
  assert.equal(payments.length,0);
  assert.equal(requests.length,1);
  assert.equal(requests[0].key,handle);
  assert.equal(requests[0].rate_version,"managed-rate");
});

test("Remember is opt-in, reload discovers Image Wizard by handle and Forget removes it", async()=>{
  const key="sk-"+"a".repeat(64), handle="remembered:"+"a".repeat(32), calls=[];
  let work={reports:[],version:0,remembered:[]};
  async function signIn(){
    const elements={};
    const node=(tag,text)=>({tag,text,value:"",dataset:{},children:[],focus(){},scrollIntoView(){},
      setAttribute(){},prepend(){},append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items}});
    const el=id=>elements[id]??=node("div","");
    el("funding").dataset={unified:"yes",metered:"yes"};
    const context=vm.createContext({window:{addEventListener(){}},clearTimeout,AbortController,
      Option:function(label,value){this.label=label;this.value=value}, balances:[],el,node,csrf:"csrf",busy:false,
      document:{body:{dataset:{}},getElementById:el,createElement:node},confirm:()=>true,
      async fetch(url,options){
        if(url==="/balances/session/work")return {ok:true,json:()=>work};
        assert.equal(url,"/balances/session/remembered");
        const data=JSON.parse(options.body);
        calls.push(data);
        if(data.op==="remember"){
          work={...work,version:1,remembered:[{handle,name:"Inference Credits",number:1}]};
          return {ok:true,json:()=>({handle})};
        }
        assert.equal(data.handle,handle);
        if(data.op==="forget"){
          work={...work,version:2,remembered:[]};
          return {ok:true,json:()=>({forgotten:true})};
        }
        return {ok:true,json:()=>({name:"Inference Credits",state:"active",available:8000,reserved:0,
          models:[],image:{model:"gpt-image-2",price:5000}})};
      }});
    for(const file of ["assignments.js","session_link.js"])
      vm.runInContext(require("node:fs").readFileSync(__dirname+"/"+file,"utf8"),context);
    await tick();
    return el;
  }
  const first=await signIn();
  assert.equal(calls.length,0);
  first("sessionKey").value=key;
  first("sessionRemember").checked=true;
  await first("sessionConnect").onclick();
  assert.equal(first("sessionRemember").checked,false);
  assert.equal(first("sessionKey").value,"");
  assert.deepEqual(calls[0],{op:"remember",key,version:0});
  const next=await signIn();
  assert.match(next("sessionWizard").children[0].label,/Image Wizard/);
  assert.match(next("sessionBalanceRows").children[0].children[0].children[1].text,/Saved key 1/);
  assert.equal(next("rememberedList").children[0].children.length,0);
  const models=next("sessionBalanceRows").children[0].children[1];
  assert.equal(models.children[0].text,"Compatible Models (1)");
  assert.equal(models.children[1].children[0].text,"GPT Image 2");
  await next("rememberedList").children.find(b=>b.text==="Forget key").onclick();
  assert.equal(next("sessionWizard").children.length,0);
  assert.equal(next("sessionBalanceRows").children.length,0);
  assert.deepEqual(calls.map(d=>d.op),["remember","connect","connect","forget"]);
  assert.ok(!JSON.stringify(calls.slice(1)).includes(key));
});

test("My Credits groups exact identities once and each Wizard spends from one eligible session", async()=>{
  const elements={}, requests=[];
  const node=(tag,text)=>({tag,text,value:"",dataset:{},children:[],focus(){},scrollIntoView(){},
    append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items}});
  const el=id=>elements[id]??=node("div","");
  el("funding").dataset={metered:"yes",unified:"yes"};
  const name="Inference Credits", model="openrouter://qwen/qwen3-coder";
  const route="metered-openrouter-qwen3-coder";
  const saved=[1,2,3,4].map(number=>({name,number,handle:"remembered:"+String(number).repeat(32),
    credit:number===3?"other":"same",reference:"opaque"+number}));
  const work={version:1,remembered:saved,reports:[],managed:[]};
  let offline=false;
  const context=vm.createContext({el,node,clearTimeout,AbortController,window:{addEventListener(){}},
    document:{getElementById:el,querySelectorAll:()=>[]},csrf:"test",busy:false,balances:[],
    Option:function(label,value){this.label=label;this.value=value},confirm:()=>true,refresh:async()=>{},
    async fetch(path,options){
      if(!options.body)return {ok:true,json:()=>work};
      if(path==="/balances/session/work"){requests.push(JSON.parse(options.body));return {status:202}}
      const item=path==="/balances/session"?saved[1]:saved.find(s=>s.handle===JSON.parse(options.body).handle);
      if(offline && (item.number===2 || item.number===3)) throw Error("offline");
      const available=[2300,3100,90000,0][item.number-1];
      return {ok:true,json:()=>({name,credit:item.credit,reference:item.reference,state:"active",
        available,reserved:item.number===4?70:0,models:item.number===4?[]:[{model,route}],
        image:item.number===1?null:{model:"gpt-image-2",price:5000},
        profiles:[{model,route,name,credit:item.credit,provider:"openrouter",ceiling:10000,tender:100000,
          pricing:"metered-v2",input_per_million:0,output_per_million:1000000,rate_version:"rate"+item.number}]})};
    }});
  for(const file of ["assignments.js","session_link.js"])
    vm.runInContext(require("node:fs").readFileSync(__dirname+"/"+file,"utf8"),context);
  await tick();
  const rows=el("sessionBalanceRows"), pay=el("sessionPay"), wizard=el("sessionWizard");
  assert.equal(rows.children.length,2);
  assert.match(rows.children[0].text,/5,?400 available · 70 reserved/);
  assert.match(rows.children[1].text,/90,?000 available/);
  const details=rows.children[0].children[0];
  assert.equal(details.tag,"details");
  assert.equal(details.children[0].text,"Balance details (3)");
  assert.match(details.children[3].text,/Saved key 4.*0 available.*70 reserved/);
  const models=rows.children[0].children[1];
  assert.equal(models.tag,"details");
  assert.equal(models.children[0].text,"Compatible Models (2)");
  assert.deepEqual(models.children[1].children.map(n=>n.text),[model,"GPT Image 2"]);
  assert.equal(rows.children[1].children[1].children[0].text,"Compatible Models (2)");
  assert.equal(models.open,false);
  assert.ok(details.children.slice(1,4).every(line=>line.children.length===0));
  details.isConnected=true;
  details.open=true;
  details.ontoggle();
  el("sessionKey").value="sk-"+"a".repeat(64);
  await el("sessionConnect").onclick();
  assert.equal(rows.children[0].children[0].open,true);
  assert.equal(rows.children[0].children[1].open,false);
  assert.match(rows.children[0].text,/5,?400 available/);
  assert.equal(pay.children.length,3);
  assert.match(el("wizardCost").textContent,/Saved key 2/);
  assert.doesNotMatch(JSON.stringify(rows),/opaque|remembered:|sk-/);
  el("sessionTask").value="Build a clock";
  await el("sessionRun").onclick();
  assert.equal(requests.length,1);
  assert.equal(requests[0].key,saved[1].handle);
  assert.equal(requests[0].rate_version,"rate2");
  const revision=node("div");
  const pick=context.window.sessionWork.revisionPicker(revision,
    {model,provider:"openrouter",title:"Original",wizard:"Web App Wizard",credit:"same",source:saved[0].handle});
  assert.equal(pick().key,saved[1].handle);
  wizard.value=wizard.children.find(o=>o.label.includes("Image Wizard")).value;
  wizard.onchange();
  assert.equal(pay.children.length,1);
  assert.match(pay.children[0].label,/Saved key 3/);
  offline=true;
  await el("sessionDiscover").onclick();
  assert.match(rows.children[0].text,/2,?300 available · 70 reserved · partial total/);
  assert.match(rows.children[0].children[0].children[2].text,/balance unavailable/);
  assert.equal(rows.children[1].children[1].children[0].text,"Compatible Models (unavailable)");
  assert.equal(requests.length,1);
});

test("My Credits retrieves one closed balance at a time and keeps recovery until confirmed",async()=>{
  const handle="managed:"+"a".repeat(32), token="synthetic-change", calls=[];
  const work={version:7,reports:[],managed:[
    {name:"Food Bank",refund:1,handle},{name:"ClearCare",refund:5,handle:"managed:"+"b".repeat(32)}]};
  let fail=true, copied;
  async function open(){
    const elements={};
    const node=(tag,text)=>({tag,text,value:"",dataset:{},children:[],focus(){},scrollIntoView(){},
      append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items}});
    const el=id=>elements[id]??=node("div","");
    el("funding").dataset={unified:"yes"};
    const context=vm.createContext({el,node,window:{addEventListener(){}},clearTimeout,AbortController,
      navigator:{clipboard:{async writeText(value){copied=value}}},
      document:{getElementById:el,querySelectorAll:()=>[]},csrf:"test",busy:false,balances:[],
      async fetch(url,options){
        if(!options.body)return {ok:true,json:()=>work};
        const data=JSON.parse(options.body);
        calls.push(data.op);
        assert.equal(data.handle,handle);
        assert.equal(data.version,7);
        if(data.op==="collect")return {ok:true,json:()=>({token,amount:1,name:"Food Bank"})};
        if(fail)return {ok:false,status:409,json:()=>({detail:"Try again"})};
        work.managed.shift();
        work.version++;
        return {ok:true,json:()=>({confirmed:true})};
      }});
    for(const file of ["assignments.js","session_link.js"])
      vm.runInContext(require("node:fs").readFileSync(__dirname+"/"+file,"utf8"),context);
    await tick();
    assert.equal(el("sessionBalances").hidden,true);
    assert.equal(el("cashouts").hidden,false);
    assert.equal(el("managedChange").value,"");
    await el("cashoutRows").children[0].children[1].onclick();
    assert.equal(el("managedChange").value,token);
    assert.equal(el("cashoutRows").children[0].children[1].disabled,true);
    assert.equal(el("managedAck").disabled,true);
    return el;
  }
  const first=await open();
  await first("managedCopy").onclick();
  assert.equal(copied,token);
  await first("managedAck").onclick();
  first("refundHide").onclick();
  assert.equal(first("managedChange").value,"");
  assert.deepEqual(calls,["collect"]);
  const el=await open();
  el("refundSaved").checked=true;
  el("refundSaved").onchange();
  assert.equal(el("managedAck").disabled,false);
  await el("managedAck").onclick();
  assert.equal(el("cashoutStatus").textContent,"Try again");
  assert.equal(el("managedChange").value,token);
  fail=false;
  await Promise.all([el("managedAck").onclick(),el("managedAck").onclick()]);
  assert.deepEqual(calls,["collect","collect","ack","ack"]);
  assert.equal(el("managedChange").value,"");
  assert.equal(el("managedRefund").hidden,true);
  assert.equal(el("refundSaved").checked,false);
  assert.equal(el("cashoutRows").children[0].children[0].text,"ClearCare · 5 awaiting collection");
});

test("ClearCare selects LingSante, confirms attachments and keeps them out of text revisions", async () => {
  const elements={}, sent=[], approvals=[];
  const node=(tag,text)=>({tag,text,value:"",dataset:{},children:[],focus(){},scrollIntoView(){},
    setAttribute(){},prepend(){},append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items}});
  const el=id=>elements[id]??=node("div","");
  el("funding").dataset.unified="yes";
  const key="managed:"+"c".repeat(32), name="ClearCare - for Healthcare";
  const model="openrouter://inclusionai/lingsante-3.1-air-vl", route="metered-openrouter-lingsante-3-1-air-vl";
  const profile={model,route,provider:"openrouter",credit:"care",name,pricing:"metered-v2",
    input_per_million:0,output_per_million:5000,output:8192,ceiling:41,tender:1000,rate_version:"verified"};
  const work={reports:[],version:1,managed:[{handle:key,name}]};
  const context=vm.createContext({window:{addEventListener(){}},clearTimeout,AbortController,
    Option:function(label,value){this.label=label;this.value=value}, balances:[],el,node,csrf:"csrf",busy:false,
    document:{body:{dataset:{}},getElementById:el,createElement:node},
    confirm:text=>{ approvals.push(text); return true; },
    createImageBitmap:async file=>({width:file.width || 64,height:file.height || 64,close(){}}),
    FileReader:class { readAsDataURL(){this.result="data:image/png;base64,AA==";this.onload();} },
    async fetch(url,options){
      if(!options.body)return {ok:true,json:()=>work};
      const data=JSON.parse(options.body);
      if(data.op==="start"){sent.push(data);return {status:202};}
      return {ok:true,json:()=>({name,available:12,reserved:0,state:"active",models:[{model,route}],profiles:[profile]})};
    }});
  for(const file of ["assignments.js","session_link.js"])
    vm.runInContext(require("node:fs").readFileSync(__dirname+"/"+file,"utf8"),context);
  await tick();
  assert.equal(el("sessionWizard").children[0].label,"Health and Wellness Wizard · LingSante 3.1 Air VL");
  assert.match(el("sessionTerms").textContent,/1 credit per 200 output tokens/);
  assert.equal(el("healthAttachment").hidden,false);
  const link=el("healthAttachment").children.find(child=>child.tag==="a");
  assert.equal(link.href,"/model-disclaimer#lingsante");
  assert.equal(link.target,"_blank");
  assert.equal(link.rel,"noopener noreferrer");
  const input=el("healthAttachment").children[1].children[0];
  input.files=[{type:"image/png",size:100}];
  el("sessionTask").value="Describe the sample chart";
  await el("sessionRun").onclick();
  assert.match(approvals[0],/attached image and text/);
  assert.equal(sent[0].key,key);
  assert.equal(sent[0].rate_version,"verified");
  assert.equal(sent[0].save_attachment,true);
  assert.match(approvals[0],/share link/);
  assert.equal(sent[0].attachment,"data:image/png;base64,AA==");
  const revision=node("div","");
  const choice=context.window.sessionWork.revisionPicker(revision,{model,credit:"care",source:key,wizard:"Health and Wellness Wizard"});
  assert.equal(choice().upload.type,"file");
  assert.equal(await context.window.sessionWork.start("Shorter","parent",node("p",""),choice),true);
  assert.equal(sent[1].attachment,undefined);
  assert.equal(sent[1].target.wizard,"Health and Wellness Wizard");

  // Attach a large photo to a fresh revision. Require a second pass to fit the byte limit.
  const sizes=[];
  context.document.createElement=tag=>tag==="canvas" ? {
    getContext:()=>({drawImage(){}}),
    toBlob(done,type){
      sizes.push([this.width,this.height]);
      done({type,size:this.width===1024 ? 2097153 : 2097152});
    }
  } : node(tag,"");
  context.FileReader=class {
    readAsDataURL(blob){
      assert.equal(blob.size,2097152);
      this.result="data:image/jpeg;base64,AQ==";
      this.onload();
    }
  };
  const retry=context.window.sessionWork.revisionPicker(revision,{model,credit:"care",source:key,wizard:"Health and Wellness Wizard"});
  retry().upload.files=[{type:"image/jpeg",size:4000000,width:3000,height:2000}];
  assert.equal(await context.window.sessionWork.start("Use this chart","parent",node("p",""),retry),true);
  assert.deepEqual(sizes[0],[1024,683]);
  assert.deepEqual(sizes.at(-1),[819,546]);
  assert.equal(sent[2].attachment,"data:image/jpeg;base64,AQ==");
});

test("session versions distinguish normal, resumed and automatically recovered answers", () => {
  const elements = {};
  const node = (tag,text) => ({tag,text,children:[],dataset:{},focus(){},
    append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items}});
  const el = id => elements[id] ??= node("div","");
  const reports = ["normal","recovered","resumed","resume_recovered",undefined].map((delivery,i) =>
    ({id:String(i),status:"complete",mode:"session",title:"Plan",model:"test",answers:[],delivery}));
  const context = vm.createContext({el,node,clearTimeout,window:{},document:{getElementById:el},
    balances:[{id:"session",version:1,name:"ClearCare",reports}],busy:false});
  vm.runInContext(require("node:fs").readFileSync(__dirname+"/assignments.js","utf8"),context);
  context.window.assignments.render();
  const rows = el("reports").children;
  assert.deepEqual(rows.map(row => row.children[0].children[0].text),
    ["Completed normally","Automatically recovered","Completed after resume",
     "Automatically recovered after resume","Completed"]);
  assert.equal(rows.filter(row=>row.children.some(c=>c.text?.includes("lookup was free"))).length,2);
});
