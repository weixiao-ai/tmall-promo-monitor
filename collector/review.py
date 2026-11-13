"""Build a local-only, interactive model review document, with no backend or uploads."""
import argparse
import base64
import json
from pathlib import Path


def build(manifest, image_root, results, output):
    selected=json.loads(Path(manifest).read_text())
    cards=[]
    for image in selected['images']:
        path=Path(image_root)/image['relative_path']
        mime={'.jpg':'image/jpeg','.png':'image/png','.gif':'image/gif','.webp':'image/webp'}[path.suffix.lower()]
        models={}
        for model in ('qwen3.8-flash','qwen3.8-max'):
            result=Path(results)/(image['sha256']+'-'+model+'.json')
            models[model]=json.loads(result.read_text()) if result.exists() else {'status':'pending'}
        labels=sorted({p.get('role','') for p in image.get('prior_observations',[])})
        cards.append({'sha256':image['sha256'],'roles':labels,
            'src':'data:'+mime+';base64,'+base64.b64encode(path.read_bytes()).decode(),'models':models})
    payload=json.dumps(cards,ensure_ascii=False).replace('<','\\u003c').replace('\u2028','\\u2028').replace('\u2029','\\u2029')
    template=r'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>商品活动图片 · 模型核对</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f4f1;color:#23362c;font:15px/1.6 system-ui,-apple-system,sans-serif}header{background:#fff;padding:24px 32px;border-bottom:1px solid #dce3dc}h1{font-size:26px;margin:0}p{margin:6px 0;color:#627066}.bar{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-top:16px}button,select,textarea{font:inherit;border:1px solid #c5d1c8;border-radius:8px;padding:8px 12px;background:white;color:inherit}button{cursor:pointer}button:disabled{opacity:.35;cursor:default}.primary{background:#244e3a;color:#fff;border-color:#244e3a}.layout{display:grid;grid-template-columns:90px minmax(280px,36%) 1fr;gap:20px;padding:24px;max-width:1800px;margin:auto}nav{display:flex;flex-direction:column;gap:10px}nav button{padding:4px;position:relative}nav img{width:100%;height:74px;object-fit:contain}nav button[aria-current=true]{outline:3px solid #418263}nav span{position:absolute;bottom:1px;right:5px;background:white;padding:0 4px;border-radius:4px;font-size:11px}.imagepanel,.model{background:white;border:1px solid #dce3dc;border-radius:12px;padding:18px}.imagepanel{position:sticky;top:16px;align-self:start}.imagepanel img{width:100%;max-height:70vh;object-fit:contain;cursor:zoom-in}.imagepanel small{display:block;color:#69776e;margin-top:8px}.models{display:grid;grid-template-columns:1fr 1fr;gap:16px}.model h2{font-size:20px;margin:0}.tag{font-size:12px;padding:3px 8px;background:#edf3ec;border-radius:20px}.meta{font-size:12px;color:#69776e;margin:8px 0 16px}.model h3{font-size:14px;margin:16px 0 6px}.text{white-space:pre-wrap;word-break:break-word;background:#f7f8f5;padding:12px;border-radius:6px;max-height:320px;overflow:auto}.mechanism{border-top:1px solid #e3e8e1;padding:10px 0;word-break:break-word}.muted{color:#7b877e}.review-controls{border-top:1px solid #dce3dc;margin-top:18px;padding-top:14px}textarea{width:100%;height:95px;margin-top:8px;resize:vertical}label{display:block;font-size:13px}.status{color:#337150;font-size:13px}dialog{border:0;border-radius:12px;max-width:95vw;max-height:95vh;padding:12px}dialog img{max-width:90vw;max-height:85vh;object-fit:contain}dialog::backdrop{background:#000b}footer{padding:0 24px 30px;color:#6b786e;font-size:12px}@media(max-width:1100px){.models{grid-template-columns:1fr}.layout{grid-template-columns:70px minmax(240px,40%) 1fr}}@media(max-width:750px){.layout{display:block;padding:12px}nav{flex-direction:row;overflow:auto;margin-bottom:12px}nav button{min-width:65px}.imagepanel{position:static;margin-bottom:12px}.models{display:block}.model{margin-bottom:12px}header{padding:18px}.imagepanel img{max-height:45vh}}
</style>
<header><h1>商品活动图片 · 模型核对</h1><p>9张历史商品图的提前试验。比较Flash与Max的原文、促销机制和不确定项；不计入工单要求的50张正式样本。</p>
<div class="bar"><button id="prev">← 上一张</button><strong id="counter"></strong><button id="next">下一张 →</button><select id="filter" aria-label="筛选审核状态"><option value="all">全部图片</option><option value="pending">有待核对结果</option><option value="wrong">有错误标记</option><option value="done">两项均已核对</option></select><button class="primary" id="export">导出审核记录</button><span id="saveStatus" class="status" aria-live="polite"></span></div></header>
<main class="layout"><nav id="thumbs" aria-label="图片列表"></nav><section class="imagepanel"><img id="source" alt="当前商品原图"><small id="imageLabel"></small><small>点击图片可放大查看。费用为实际Token按标准价估算，不等于账单扣费。</small></section><section class="models" id="models"></section></main>
<footer>审核标记暂存在当前浏览器。离开前请导出JSON，交给Claude核对。页面不会上传图片或审核内容，也不会修改数据库。</footer>
<dialog id="zoom"><button id="closeZoom">关闭大图</button><br><img id="zoomImage" alt="放大的商品原图"></dialog>
<script>
const cards=__DATA__, key='tmall-historical-review-v1';let idx=0,review={};try{review=JSON.parse(localStorage.getItem(key)||'{}')}catch{}
const $=id=>document.getElementById(id), models=['qwen3.8-flash','qwen3.8-max'];
function id(c,m){return c.sha256+':'+m}function state(c,m){return (review[id(c,m)]||{}).status||'pending'}
function visible(){return cards.map((c,i)=>({c,i})).filter(({c})=>{const s=models.map(m=>state(c,m)),f=$('filter').value;return f==='all'||(f==='pending'&&s.includes('pending'))||(f==='wrong'&&s.includes('wrong'))||(f==='done'&&!s.includes('pending'))})}
function save(c,m,status,note){review[id(c,m)]={sha256:c.sha256,model:m,status,note,updated_at:new Date().toISOString()};try{localStorage.setItem(key,JSON.stringify(review));$('saveStatus').textContent='已暂存到当前浏览器'}catch{$('saveStatus').textContent='浏览器暂存不可用，请导出记录'}renderThumbs()}
function el(tag,text,cls){let x=document.createElement(tag);if(text!==undefined)x.textContent=text;if(cls)x.className=cls;return x}
function renderThumbs(){let v=visible();$('thumbs').replaceChildren();v.forEach(({c,i})=>{let b=el('button');b.setAttribute('aria-label','查看第'+(i+1)+'张');b.setAttribute('aria-current',String(i===idx));let im=el('img');im.src=c.src;im.alt='商品图'+(i+1);b.append(im,el('span',String(i+1)));b.onclick=()=>{idx=i;render()};$('thumbs').append(b)});let at=v.findIndex(x=>x.i===idx);$('prev').disabled=at<=0;$('next').disabled=at<0||at===v.length-1;$('counter').textContent=v.length?'第'+(idx+1)+'张 / 共'+cards.length+'张':'没有符合筛选的图片'}
function render(){renderThumbs();let v=visible();if(!v.some(x=>x.i===idx)){if(v.length){idx=v[0].i;render();return}$('models').replaceChildren(el('p','没有符合筛选的图片'));$('source').removeAttribute('src');return}let c=cards[idx];$('source').src=c.src;$('imageLabel').textContent='第'+(idx+1)+'张 · '+c.roles.map(x=>({sku_display:'规格图',gallery:'轮播图'}[x]||x)).join(' / ')+' · '+c.sha256.slice(0,12);$('models').replaceChildren();
models.forEach(m=>{let r=c.models[m],o=r.output||{},box=el('article',undefined,'model');box.append(el('h2',m==='qwen3.8-flash'?'Flash':'Max'),el('span',r.status==='ok'?'识别完成 · 待人工核对':'状态：'+r.status,'tag'));let u=r.usage||{};box.append(el('div',(r.elapsed_seconds??'—')+'秒 · 输入'+(u.prompt_tokens??'—')+' / 输出'+(u.completion_tokens??'—')+' Token · 估算¥'+(r.standard_cost_cny??'—'),'meta'));box.append(el('h3','图上原文'),el('div',(o.raw_text||[]).join('\n')||'没有可用结果','text'),el('h3','促销机制'));
(o.mechanisms||[]).forEach(p=>{let d=el('div',undefined,'mechanism');d.append(el('strong',p.type||'未知'),el('div','依据：'+(p.evidence_text||'未提供')));for(let [k,l] of Object.entries({amount_yuan:'金额（元）',threshold_yuan:'门槛（元）',quantity:'件数描述',gifts:'赠品',applicable_spec:'适用规格',conditions:'其他条件'})){let val=p[k];if(Array.isArray(val))val=val.map(x=>typeof x==='string'?x:JSON.stringify(x)).join('；');d.append(el('div',l+'：'+(val===null||val===undefined||val===''?'未知／未注明':val)))}box.append(d)});if(!(o.mechanisms||[]).length)box.append(el('div','未提取到机制','muted'));box.append(el('h3','模型拿不准的地方'),el('div',(o.uncertainties||[]).join('\n')||'模型未列出不确定项，仍需人工核对','text'));
let controls=el('div',undefined,'review-controls'),label=el('label','人工审核'),s=el('select');s.setAttribute('aria-label',m+'审核结论');for(let [value,text] of [['pending','待核对'],['correct','正确'],['wrong','有错误'],['uncertain','仍不确定']]){let op=el('option',text);op.value=value;s.append(op)}s.value=state(c,m);let t=el('textarea');t.placeholder='例如：赠品数量识别错误；金额小字看不清';t.setAttribute('aria-label',m+'审核备注');t.value=(review[id(c,m)]||{}).note||'';s.onchange=()=>save(c,m,s.value,t.value);t.oninput=()=>save(c,m,s.value,t.value);label.append(s);controls.append(label,t);box.append(controls);$('models').append(box)})}
$('prev').onclick=()=>{let v=visible(),n=v.findIndex(x=>x.i===idx);if(n>0){idx=v[n-1].i;render()}};$('next').onclick=()=>{let v=visible(),n=v.findIndex(x=>x.i===idx);if(n>=0&&n<v.length-1){idx=v[n+1].i;render()}};$('filter').onchange=render;
$('export').onclick=()=>{let payload={scope:'historical_images_smoke_test_not_new_50_image_sample',exported_at:new Date().toISOString(),reviews:Object.values(review)};let url=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)],{type:'application/json'})),a=el('a');a.href=url;a.download='商品图模型审核.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);$('saveStatus').textContent='审核记录已导出'};
$('source').onclick=()=>{if(!$('source').src)return;$('zoomImage').src=cards[idx].src;$('zoom').showModal()};$('closeZoom').onclick=()=>$('zoom').close();render();
</script></html>'''
    Path(output).parent.mkdir(parents=True,exist_ok=True)
    Path(output).write_text(template.replace('__DATA__',payload))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('manifest','image-root','results','output'):p.add_argument('--'+name,required=True)
    a=p.parse_args();build(a.manifest,a.image_root,a.results,a.output)
