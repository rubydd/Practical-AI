const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/script.js', 'utf8').split("$('refreshEmailTasks').onclick")[0];

(async () => {
  const nodes = {refreshEmailTasks: {}, emailTaskStatus: {}, emailQueue: {hidden: false}};
  let shouldFail = true;
  const context = vm.createContext({
    document: {getElementById: id => nodes[id]},
    localStorage: {getItem: () => 'null'},
    fetch: async () => ({ok: !shouldFail, json: async () => ({tasks: []})}),
  });
  vm.runInContext(source, context);
  assert.equal(vm.runInContext('Object.keys(sent).length', context), 0);
  vm.runInContext('showTasks = records => { tasks = records; };', context);
  await vm.runInContext('refreshEmailTasks()', context);
  assert.equal(nodes.emailQueue.hidden, true);
  assert.match(nodes.emailTaskStatus.textContent, /hidden until a successful refresh/);
  shouldFail = false;
  await vm.runInContext('refreshEmailTasks()', context);
  assert.equal(nodes.emailQueue.hidden, false);
  assert.equal(nodes.emailTaskStatus.textContent, '');
  console.log('5 queue refresh checks passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
