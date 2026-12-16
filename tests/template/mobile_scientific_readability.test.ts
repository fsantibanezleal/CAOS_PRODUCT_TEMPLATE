// Actual phone/tablet scientific views; text remains readable and inside the drawing.
import assert from 'node:assert/strict';
import test from 'node:test';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { readFile, mkdir, writeFile } from 'node:fs/promises';
const frontend=resolve(dirname(fileURLToPath(import.meta.url)),'../../frontend');
const require=createRequire(join(frontend,'package.json'));
const {chromium}=require('playwright');
const {servePages}=require('@fasl-work/caos-app-shell/serve');
const critical=process.argv.includes('--critical');

test('adversarial: mobile scientific views retain readable quantities and both phase axes',async()=>{
  assert.ok(process.argv[2],'provide an external capture directory');
  const output=resolve(process.argv[2]);await mkdir(output,{recursive:true});
  const server=await servePages(join(frontend,'dist'),'/',0);
  let browser;const records=[],findings=[];
  try{
    browser=await chromium.launch({headless:true,args:['--no-proxy-server']});
    for(const width of (critical?[390]:[390,768,1280]))for(const lang of (critical?['en']:['en','es']))for(const theme of ['light','dark'])for(const wide of (critical?[false]:[false,true])){
      const page=await browser.newPage({viewport:{width,height:width===390?844:1024}});
      await page.addInitScript(({lang,theme})=>{localStorage.setItem('caos.lang',lang);localStorage.setItem('caos.theme',theme);},{lang,theme});
      for(const caseId of ['CTRL_degenerate','EX01_subcritical','EX02_epidemic','EX03_fast_burn','EX04_slow_spread']){
      const params=JSON.parse(await readFile(join(frontend,'../data/derived/manifests',caseId+'.json'),'utf8')).params;
      for(const step of ['context','method','phase']){
        await page.goto(`${server.url.replace(/\/$/,'')}/story/${step}?case=${caseId}`,{waitUntil:'domcontentloaded'});
        const selector=step==='context'?'[data-system-diagram]':step==='method'?'svg[data-euler-step]':'[data-phase-plane]';
        await page.locator(selector).waitFor();await page.evaluate(()=>document.fonts.ready);
        if(wide)await page.addStyleTag({content:':root, :root[data-theme] { --font-sans: Verdana, "DejaVu Sans", sans-serif !important; }'});
        await page.evaluate(async()=>{await Promise.all(document.getAnimations().filter(a=>a.playState==='running'&&a.effect?.getTiming().iterations!==Infinity).map(a=>a.finished.catch(()=>{})));});
        await page.locator(selector).scrollIntoViewIfNeeded();
        const geometry=await page.locator(selector).evaluate(svg=>{
          const box=svg.getBoundingClientRect(),matrix=svg.getScreenCTM();
          const scale=Math.min(Math.hypot(matrix.a,matrix.b),Math.hypot(matrix.c,matrix.d));
          const body=svg.closest('.caos-plot-body')?.getBoundingClientRect();
          return {width:box.width,height:box.height,bodyWidth:body?.width,viewBox:svg.getAttribute('viewBox'),labels:[...svg.querySelectorAll('text')].map(text=>{
            const r=text.getBoundingClientRect();return {text:text.textContent,px:Number.parseFloat(getComputedStyle(text).fontSize)*scale,
              inside:r.left>=box.left-1&&r.right<=box.right+1&&r.top>=box.top-1&&r.bottom<=box.bottom+1};
          })};
        });
        const record={width,lang,theme,wide,caseId,step,geometry};records.push(record);
        if(geometry.bodyWidth!==undefined&&geometry.width>geometry.bodyWidth+1)findings.push({...record,error:'scientific drawing exceeds its plot body width'});
        if(geometry.labels.length<8)findings.push({...record,error:'missing numerical drawing labels'});
        for(const label of geometry.labels)if(label.px<12.99||!label.inside)findings.push({width,lang,theme,wide,caseId,step,label});
        if(step==='phase'&&!geometry.labels.some(label=>label.text.includes('I/N')))findings.push({width,lang,theme,step,error:'missing visible infected-fraction axis I/N'});
        if(step==='phase'){
          const ticks=await page.locator(`${selector} g > text[text-anchor="end"]`).allTextContents();
          const numeric=ticks.map(text=>Number(text.replace(/[%\s\u00a0]/g,'').replace(lang==='es'?/\./g:/,/g,'').replace(',','.')));
          if(params.I0>0&&(new Set(ticks).size!==5||numeric.some(value=>!Number.isFinite(value))))findings.push({...record,error:'indistinguishable or nonnumeric infected-fraction ticks',ticks});
          if(params.I0>0&&params.beta*(params.N-params.I0)/params.N<=params.gamma){
            const expected=params.I0/params.N*100;
            if(Math.abs(numeric.at(-1)-expected)>expected*.001)findings.push({...record,error:'non-growing maximum tick mislabels the analytic initial maximum',expected,ticks});
          }
          const target=await page.locator(selector).evaluate(svg=>{
            const points=svg.querySelector('[data-phase-trajectory]').getAttribute('d').match(/[ML][^ML]+/g).map(s=>s.slice(1).split(',').map(Number));
            const nearestSeparation=points.map((point,index)=>{
              let nearest=Infinity;
              points.forEach((other,j)=>{if(j!==index)nearest=Math.min(nearest,(point[0]-other[0])**2+(point[1]-other[1])**2);});
              return nearest;
            });
            const maximumSeparation=Math.max(...nearestSeparation);
            const selectedIndex=maximumSeparation<1e-8?0:nearestSeparation.indexOf(maximumSeparation),point=points[selectedIndex];
            const screen=new DOMPoint(point[0],point[1]).matrixTransform(svg.getScreenCTM());
            return {index:selectedIndex,x:screen.x,y:screen.y,nearest_separation_sq:maximumSeparation,tie_case:maximumSeparation<1e-8};
          });
          await page.mouse.move(target.x,target.y);
          await page.waitForFunction(({selector,index})=>document.querySelector(`${selector} [data-linked-cursor-marker]`).getAttribute('data-linked-cursor-position')===String(index),{selector,index:target.index},{timeout:3000});
          record.pointer_selection=target;
        }
        const png=await page.screenshot({path:join(output,`${width}-${lang}-${theme}-${wide?'wide':'regular'}-${caseId}-${step}.png`),fullPage:true});
        record.capture_sha256=createHash('sha256').update(png).digest('hex');
      }
      }
      await page.close();
    }
    await writeFile(join(output,'measurements.json'),JSON.stringify({records,findings},null,2));
    assert.deepEqual(findings,[],`readable scientific figures: ${JSON.stringify(findings.slice(0,8))}`);
    console.log(`Mobile scientific readability: ${records.length} actual story contexts passed`);
  }finally{await browser?.close();await server.close();}
});
