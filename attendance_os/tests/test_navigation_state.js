const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/script.js', 'utf8').split("$('refreshEmailTasks').onclick")[0];
const saved = new Map();

function page(fetch) {
  const nodes = {refreshEmailTasks: {}, emailTaskStatus: {}, emailQueue: {hidden: true}, result: {hidden: true}, processing: {}};
  const context = vm.createContext({
    document: {getElementById: id => nodes[id]},
    localStorage: {getItem: () => null},
    sessionStorage: {getItem: key => saved.get(key), setItem: (key, value) => saved.set(key, value)},
    initEmailHistory: () => {},
    fetch,
  });
  vm.runInContext(source, context);
  vm.runInContext('showTasks = records => { tasks = records; };', context);
  return {context, nodes};
}

(async () => {
  const first = page(async () => {throw Error('Unexpected request')});
  vm.runInContext(`saveBatchResults([{name:'demo.xlsx',status:'Imported',record:{
    course:'ISOM5510',section:'L2',session:1,date:'2026-11-02',total:2,present:1,absent:1
  }}],1,true)`, first.context);
  const fresh = page(async url => {
    assert.equal(url, '/api/email-tasks');
    return {ok: true, json: async () => ({tasks: [{id:'saved-notice'}]})};
  });
  await vm.runInContext('initHome()', fresh.context);
  assert.match(fresh.nodes.result.innerHTML, /Last Batch Upload Results/);
  assert.match(fresh.nodes.result.innerHTML, /demo.xlsx/);
  assert.match(fresh.nodes.result.innerHTML, /1 present · 1 absent/);
  assert.equal(fresh.nodes.emailQueue.hidden, false);
  assert.equal(vm.runInContext('tasks[0].id',fresh.context),'saved-notice');
  vm.runInContext('saveBatchResults([],2,false)',fresh.context);
  const interrupted=page(async()=>({ok:true,json:async()=>({tasks:[]})}));
  await vm.runInContext('initHome()',interrupted.context);
  assert.match(interrupted.nodes.processing.textContent,/interrupted/);

  let resolveOld;
  const race=page(()=>new Promise(resolve=>{resolveOld=resolve}));
  const oldRequest=vm.runInContext('refreshEmailTasks()',race.context);
  vm.runInContext('++queueRequest',race.context); // upload invalidates older queue read
  resolveOld({ok:true,json:async()=>({tasks:[{id:'stale'}]})});
  await oldRequest;
  assert.equal(race.nodes.emailQueue.hidden,true);
  assert.equal(vm.runInContext('tasks.length',race.context),0);
  console.log('Navigation state, interrupted batch, and stale response checks passed');
})().catch(error=>{console.error(error);process.exitCode=1});
