// Run with Node, Playwright and Chrome from hosted/ with .venv installed.
// All network traffic is intercepted. No live account or provider needed.
const {chromium}=require("playwright");
const fs=require("node:fs"), assert=require("node:assert/strict");
const {execFileSync}=require("node:child_process");
const sample = execFileSync(".venv/bin/python", ["-c", `
from reportlab.pdfgen import canvas
import sys
c = canvas.Canvas(sys.stdout.buffer)
c.setAuthor("PRIVATE_METADATA")
c.drawString(50, 700, "REMOVE_ME")
c.showPage()
c.drawString(50, 700, "Example value 42 mg")
c.showPage()
c.rect(50, 400, 100, 100, fill=1)
c.showPage()
c.save()`]);

(async()=>{
 const browser=await chromium.launch({channel:"chrome",headless:true});
 try{
 const p=await browser.newPage({viewport:{width:390,height:820}});
 const requests=[], sent=[];
 p.setDefaultTimeout(5000);
 p.on("pageerror",console.error);
 p.on("console",msg=>console.log(msg.text().slice(0,160)));
 p.on("dialog",d=>d.accept());
 const model="openrouter://inclusionai/lingsante-3.1-air-vl", route="metered-openrouter-lingsante-3-1-air-vl";
 const profile={model,route,provider:"openrouter",credit:"care",name:"ClearCare",pricing:"metered-v2",
   input_per_million:0,output_per_million:5000,output:4096,ceiling:21,tender:1000,rate_version:"verified"};
 const work={reports:[],version:1,managed:[{handle:"managed:"+"c".repeat(32),name:"ClearCare"}]};
 await p.context().route("**/*",r=>{
   const req=r.request(), path=new URL(req.url()).pathname;
   requests.push([path,req.postData()]);
   if(path==="/")return r.fulfill({contentType:"text/html",headers:{"Content-Security-Policy":"default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'"},body:
    fs.readFileSync("balances.html","utf8").replace('id="funding"','id="funding" data-unified="yes"')
    .replace('<script defer src="/balances.js"></script>', '<script defer src="/stub.js"></script><script defer src="/assignments.js"></script><script defer src="/session_link.js"></script>')});
   if(path==="/stub.js")return r.fulfill({contentType:"text/javascript",body:`
     const el=id=>document.getElementById(id), csrf="test", balances=[];
     let busy=false;
     function node(tag,text){const e=document.createElement(tag);e.textContent=text;return e;}`});
   if(path==="/preview.css")return r.fulfill({path:"preview.css"});
   if(path.endsWith(".js")||path.endsWith(".mjs"))return r.fulfill({path:path.slice(1),contentType:"text/javascript"});
   if(path.startsWith("/balances/")){
     if(!req.postData())return r.fulfill({json:work});
     if(req.postData().includes('"op":"start"')){sent.push(req.postDataJSON());return r.fulfill({status:202,json:{}});}
     return r.fulfill({json:{name:"ClearCare",available:12,reserved:0,state:"active",models:[{model,route}],profiles:[profile]}});
   }
   return r.fulfill({status:204});
 });
 await p.goto("https://taskwell.test/");
 const box=p.locator("#healthAttachment"), input=box.locator('input[type=file]');
 const attach=()=>input.setInputFiles({name:"secret-name.pdf",mimeType:"application/pdf",buffer:sample});
 const run=()=>p.evaluate(()=>document.querySelector("#sessionRun").onclick());
 const review=box.locator(".pdf-review"), check=review.locator("input");
 await input.waitFor({state:"attached"});
 await p.fill("#sessionTask","Explain this synthetic result");
 await attach();
 await run();
 assert.equal(sent.length,0);
 await review.locator("textarea").waitFor();
 assert.match(await review.locator("textarea").inputValue(),/REMOVE_ME[\s\S]*42 mg/);
 assert.match(await review.innerText(),/pages 3/);
 await check.check();
 await review.locator("textarea").evaluate(el=>el.setSelectionRange(el.value.indexOf("Example value"),el.value.length));
 await review.getByText("Keep selected text only").click();
 assert.equal(await review.locator("textarea").inputValue(),"Example value 42 mg");
 assert.equal(await check.isChecked(),false);
 await run();
 assert.equal(sent.length,0);
 await check.check();
 await run();
 assert.equal(sent[0].pdf_text,"Example value 42 mg");
 assert.equal(sent[0].attachment,undefined);
 await p.fill("#sessionTask","Describe the square");
 await attach();
 await review.locator("select").selectOption("3");
 await review.locator("canvas").waitFor();
 assert.ok(await review.locator("canvas").evaluate(c=>Math.max(c.width,c.height)<=1024));
 await check.check();
 await review.locator("select").selectOption("2");
 assert.equal(await check.isChecked(),false);
 await review.locator("select").selectOption("3");
 await check.check();
 await run();
 assert.equal(sent.length,2);
 assert.match(sent[1].attachment,/^data:image\/png;base64,/);
 assert.equal(sent[1].pdf_text,undefined);
 assert.equal(sent[1].save_attachment,true);
 await p.fill("#sessionTask","Check input validation");
 assert.equal(await input.evaluate(el=>el.multiple),false);
 await input.setInputFiles({name:"broken.pdf",mimeType:"application/pdf",buffer:Buffer.from("invalid")});
 await review.getByText(/Cannot read this PDF/).waitFor();
 await run();
 await input.setInputFiles({name:"large.pdf",mimeType:"application/pdf",buffer:Buffer.alloc(10485761)});
 await review.getByText(/nonempty PDF/).waitFor();
 await run();
 assert.equal(sent.length,2);
 await box.getByText("Remove file").click();
 assert.equal(await review.isVisible(),false);
 assert.doesNotMatch(JSON.stringify(requests),/secret-name|REMOVE_ME|PRIVATE_METADATA|JVBERi0|%PDF/);
 console.log("Local review, consent reset, edited excerpt and selected page passed.");
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
