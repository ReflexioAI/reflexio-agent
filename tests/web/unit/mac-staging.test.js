import test from "node:test";
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {createHash} from "node:crypto";
import {mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {prepare, serveArchive} from "../../../packaging/macos/staging.cjs";

function archivePair(t) {
  const dir = mkdtempSync(join(tmpdir(), "mac-delta-"));
  t.after(() => rmSync(dir,{recursive:true,force:true}));
  const base = "Reflexio-Agent-arm64", current = join(dir,base+"-1.0.0.zip");
  const zip = base+".zip", delta = base+".from-1.0.0.rxd";
  // Run the actual release generator. Exercise a shifted stable runtime,
  // changed files and signed metadata without relying on external downloads.
  execFileSync("python3", ["-c", `
import sys, random, plistlib, zipfile
from pathlib import Path
sys.path.insert(0, 'packaging/macos')
from delta import generate
previous, target = map(Path,sys.argv[1:])
stable = random.Random(1).randbytes(4 * 1024 * 1024)
for version, archive in [('1.0.0',previous), ('1.1.0',target)]:
    with zipfile.ZipFile(archive,'w') as z:
        z.writestr('Reflexio Agent.app/Contents/Info.plist',
                   plistlib.dumps({'CFBundleShortVersionString':version}))
        z.writestr('code',version * (17 if version == '1.0.0' else 1234))
        z.writestr('runtime',stable)
generate(previous,target)
`,current,join(dir,zip)]);
  const data = {[zip]:readFileSync(join(dir,zip)),[delta]:readFileSync(join(dir,delta))};
  const requests = [], stages = [];
  const run = () => prepare({dir,base,installed:"1.0.0",tag:"v1.1.0",url:"",
    assets:Object.entries(data).map(([name,body])=>({name,size:body.length,
      digest:"sha256:"+createHash("sha256").update(body).digest("hex")})),
    signal:new AbortController().signal, report:stage=>stages.push(stage),
    request:async name=>{requests.push(name);return new Response(data[name]);}});
  return {dir,current,run,requests,stages,data,zip,delta};
}

test("one small patch rebuilds the exact release and repeated staging is offline", async t => {
  const {dir,run,requests,stages,data,zip,delta} = archivePair(t);
  assert.ok(data[delta].length < data[zip].length / 10);
  const path = await run();
  assert.deepEqual(readFileSync(path),data[zip]);
  assert.equal(await run(),path);
  assert.equal(stages.at(-1),"cached");
  assert.deepEqual(requests,[delta]);
  assert.ok(!readdirSync(dir).some(name=>name.endsWith(".part") || name.endsWith(".delta")));
});

for (const reason of ["missing", "damaged", "oversized", "wrong target", "truncated"]) {
  test("safe full fallback when patch/base is "+reason, async t=>{
    const {current,run,requests,data,zip,delta} = archivePair(t);
    if (reason==="missing") rmSync(current);
    if (reason==="damaged") writeFileSync(current, "bad");
    if (reason==="oversized") data[delta].writeUInt32BE(0xffffffff,8);
    if (reason==="wrong target") data[delta][12]^=1;
    if (reason==="truncated") data[delta]=data[delta].subarray(0,9);
    assert.deepEqual(readFileSync(await run()),data[zip]);
    assert.deepEqual(requests,reason==="missing"?[zip]:[delta,zip]);
  });
}

test("native feed refuses changed bytes after cache verification", async t=>{
  const {run,data,zip} = archivePair(t);
  const path = await run();
  const feed = await serveArchive(path,"1.1.0",{size:data[zip].length,
    digest:"sha256:"+createHash("sha256").update(data[zip]).digest("hex")});
  t.after(()=>feed.close());
  const url = (await (await fetch(feed.url)).json()).releases[0].updateTo.url;
  data[zip][0]^=1;
  writeFileSync(path,data[zip]);
  await assert.rejects(async ()=>(await fetch(url)).arrayBuffer());
});

test("Mac rejects a signed release packaged under another version", {skip:process.platform !== "darwin"}, async t=>{
  const {verifyVersion} = await import("../../../packaging/macos/updates.cjs");
  const path = await archivePair(t).run();
  await verifyVersion(path,"1.1.0");
  await assert.rejects(verifyVersion(path,"1.2.0"),/Unexpected app version/);
});

for (const supportsRange of [true,false,416]) {
  test("interrupted ZIP resumes or restarts when Range support is "+supportsRange,async t=>{
    const dir = mkdtempSync(join(tmpdir(),"mac-resume-"));
    t.after(()=>rmSync(dir,{recursive:true,force:true}));
    let attempt = 0;
    const run = ()=>prepare({dir, base:"App", installed:"1.0.0",tag:"v1.1.0",url:"",
      assets:[{name:"App.zip",size:7,digest:"sha256:"+createHash("sha256").update("archive").digest("hex")}],
      signal:new AbortController().signal,report:()=>{},request:async (_,options)=>{
        if (!attempt++) return new Response("arc");
        if (attempt === 3) {
          assert.equal(options.headers.Range,undefined);
          return new Response("archive");
        }
        assert.equal(options.headers.Range,"bytes=3-");
        if (supportsRange === 416) return new Response(null,{status:416});
        return supportsRange ? new Response("hive",{status:206,headers:{"Content-Range":"bytes 3-6/7"}})
          : new Response("archive");
      }});
    await assert.rejects(run(),/Incomplete/);
    assert.equal(readFileSync(await run(),"utf8"),"archive");
  });
}

test("patch and cache hits discard superseded partial downloads",async t=>{
  const {dir,run,zip,data} = archivePair(t);
  const digest = createHash("sha256").update(data[zip]).digest("hex");
  const partial = join(dir,"Reflexio-Agent-arm64-1.1.0.zip."+digest+".part");
  for (let i=0;i<2;i++) {
    writeFileSync(partial,"arc");
    await run();
    assert.throws(()=>readFileSync(partial),{code:"ENOENT"});
  }
  mkdirSync(partial); // Simulate a stale path that cannot be unlinked as a file.
  assert.deepEqual(readFileSync(await run()),data[zip]);
});

test("blocked patch scratch paths still allow full ZIP fallback",async t=>{
  const {dir,run,zip,data,requests} = archivePair(t);
  for (const ext of ["part","delta"]) mkdirSync(join(dir,"Reflexio-Agent-arm64-1.1.0.zip."+ext));
  assert.deepEqual(readFileSync(await run()),data[zip]);
  assert.equal(requests.at(-1),zip);
});
