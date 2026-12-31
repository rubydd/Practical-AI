const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const nodes={};
for(const id of ['metrics','dataWork','dataWorkCount','dataWorkList','workStatus'])nodes[id]={};
const ctx=vm.createContext({document:{getElementById:id=>nodes[id]},localStorage:{getItem:()=>null},URLSearchParams});
vm.runInContext(fs.readFileSync('static/script.js','utf8').split("$('refreshEmailTasks').onclick")[0],ctx);
vm.runInContext(`
function recordedSentCount(){return 0}
dataWork=[{kind:'transfer_wait',semester:'2026-27 Fall-1 (MSBA)',course:'ISOM5510',section:'L2',session:1,student_id:'100',name:'Synthetic Student',label:'Waiting for Target Export'},
 {kind:'section_export',semester:'2026-27 Fall-1 (MSBA)',course:'ISOM5510',section:'L2',session:1,label:'Section export not uploaded'}];
renderEmailMetrics();renderDataWork();
`,ctx);
assert.match(nodes.metrics.innerHTML,/Open work items<\/span><strong>2/);
assert.match(nodes.dataWorkList.innerHTML,/Open Student Case/);
assert.match(nodes.dataWorkList.innerHTML,/student_id=100/);
assert.match(nodes.dataWorkList.innerHTML,/Check Session Records/);
assert.match(nodes.workStatus.textContent,/2 known open work items/);
vm.runInContext("queueFilters.search='Synthetic';renderDataWork()",ctx);
assert.equal(nodes.dataWorkCount.textContent,'1 of 2');
vm.runInContext("dataWork=[];batchAttention=1;renderDataWork()",ctx);
assert.match(nodes.workStatus.textContent,/Last batch: 1 failed, skipped or unprocessed/);
console.log('Work Queue: waiting data distinct from mail, scoped links, filters, interrupted batch status passed');
