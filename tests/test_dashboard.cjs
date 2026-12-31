const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const html = fs.readFileSync(__dirname + '/../demo/app_template.html', 'utf8');
const js = html.split('<script>')[1].split('</script>')[0];
const stub = {addEventListener(){}, getElementById(){return stub}};
const ctx = vm.createContext({location:{pathname:'/monitor/'}, document:stub, window:stub});
new vm.Script(js);
vm.runInContext(js.slice(0,js.lastIndexOf('\n(async () => {')),ctx);
test('缺价处断线，跨天显示日期', () => {
  const obs = [320,null,300].map((displayed,i)=>({displayed,time:new Date(Date.UTC(2026,11,i+1)).toISOString()}));
  const out = ctx.chart([{obs,name:'样品'}]);
  assert.match(out,/d="M[0-9.,]+M/);
  assert.match(out,/12-03 08:00/);
});
test('无图无价时商品详情可打开', () => {
  for (const tab of ['images','price']) {
    assert.match(vm.runInContext("PTAB."+tab+"({galleries:[],skus:[],extras:{}})",ctx),/暂无/);
  }
});
test('末轮缺价保留覆盖数，不把历史价填到末轮', () => {
  const row = {id:'1',rep:{name:'样品'},low:{price:100},now:null,used:[],image_mechs:[],
    last_time:'2026-12-02T00:00:00Z',priced_runs:1,total_runs:2};
  const out = ctx.recapTable([row],null);
  assert.match(out,/有价 1\/2 轮/);
  assert.match(out,/未采到/);
});
test('正式页不接收 Cookie，也不提供无效的排期编辑', () => {
  assert.doesNotMatch(vm.runInContext("pages['settings/account']()",ctx),/<textarea/);
  assert.doesNotMatch(vm.runInContext("pages['settings/collect']()",ctx),/<form/);
});
