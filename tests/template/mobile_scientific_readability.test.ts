// Actual phone/tablet scientific views; text remains readable and inside the drawing.
import assert from 'node:assert/strict';
import test from 'node:test';
import { createRequire } from 'node:module';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { mkdir, writeFile } from 'node:fs/promises';
const frontend=resolve(dirname(fileURLToPath(import.meta.url)),'../../frontend');
const require=createRequire(join(frontend,'package.json'));
const {chromium}=require('playwright');
const {servePages}=require('@fasl-work/caos-app-shell/serve');

test('adversarial: mobile scientific views retain readable quantities and both phase axes',async()=>{
  assert.ok(process.argv[2],'provide an external capture directory');
  const output=resolve(process.argv[2]);await mkdir(output,{recursive:true});
  const server=await servePages(join(frontend,'dist'),'/',0);
  let browser;const records=[],findings=[];
  try{
    browser=await chromium.launch({headless:true,args:['--no-proxy-server']});
    for(const width of [390,768,1280])for(const lang of ['en','es'])for(const theme of ['light','dark'])for(const wide of [false,true]){
      const page=await browser.newPage({viewport:{width,height:width===390?844:1024}});
      await page.addInitScript(({lang,theme})=>{localStorage.setItem('caos.lang',lang);localStorage.setItem('caos.theme',theme);},{lang,theme});
      for(const step of ['context','method','phase']){
        await page.goto(`${server.url.replace(/\/$/,'')}/story/${step}?case=EX02_epidemic`,{waitUntil:'domcontentloaded'});
        const selector=step==='context'?'[data-system-diagram]':step==='method'?'svg[data-euler-step]':'[data-phase-plane]';
        await page.locator(selector).waitFor();await page.evaluate(()=>document.fonts.ready);
        if(wide)await page.addStyleTag({content:':root, :root[data-theme] { --font-sans: Verdana, "DejaVu Sans", sans-serif !important; }'});
        await page.evaluate(async()=>{await Promise.all(document.getAnimations().filter(a=>a.playState==='running'&&a.effect?.getTiming().iterations!==Infinity).map(a=>a.finished.catch(()=>{})));});
        const geometry=await page.locator(selector).evaluate(svg=>{
          const box=svg.getBoundingClientRect(),matrix=svg.getScreenCTM();
          const scale=Math.min(Math.hypot(matrix.a,matrix.b),Math.hypot(matrix.c,matrix.d));
          return {width:box.width,height:box.height,viewBox:svg.getAttribute('viewBox'),labels:[...svg.querySelectorAll('text')].map(text=>{
            const r=text.getBoundingClientRect();return {text:text.textContent,px:Number.parseFloat(getComputedStyle(text).fontSize)*scale,
              inside:r.left>=box.left-1&&r.right<=box.right+1&&r.top>=box.top-1&&r.bottom<=box.bottom+1};
          })};
        });
        const record={width,lang,theme,wide,step,geometry};records.push(record);
        if(geometry.labels.length<8)findings.push({...record,error:'missing numerical drawing labels'});
        for(const label of geometry.labels)if(label.px<12.99||!label.inside)findings.push({width,lang,theme,wide,step,label});
        if(step==='phase'&&!geometry.labels.some(label=>label.text.includes('I/N')))findings.push({width,lang,theme,step,error:'missing visible infected-fraction axis I/N'});
        if(step==='phase'){
          const target=await page.locator(selector).evaluate(svg=>{
            const points=svg.querySelector('[data-phase-trajectory]').getAttribute('d').match(/[ML][^ML]+/g).map(s=>s.slice(1).split(',').map(Number));
            const peak=points.reduce((best,p,index)=>p[1]<points[best][1]?index:best,0);
            const index=Math.min(points.length-2,peak+8),point=points[index];
            const screen=new DOMPoint(point[0],point[1]).matrixTransform(svg.getScreenCTM());
            return {index,x:screen.x,y:screen.y};
          });
          await page.mouse.move(target.x,target.y);
          await page.waitForFunction(({selector,index})=>document.querySelector(`${selector} [data-linked-cursor-marker]`).getAttribute('data-linked-cursor-position')===String(index),{selector,index:target.index});
        }
        await page.screenshot({path:join(output,`${width}-${lang}-${theme}-${wide?'wide':'regular'}-${step}.png`),fullPage:true});
      }
      await page.close();
    }
    await writeFile(join(output,'measurements.json'),JSON.stringify({records,findings},null,2));
    assert.deepEqual(findings,[],`readable scientific figures: ${JSON.stringify(findings.slice(0,8))}`);
    console.log(`Mobile scientific readability: ${records.length} actual story contexts passed`);
  }finally{await browser?.close();await server.close();}
});
