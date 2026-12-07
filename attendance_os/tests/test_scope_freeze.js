const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const threads = fs.readFileSync('static/email_threads.js','utf8');
const flag = {continuousLearning:'0'};
const sandbox = vm.createContext({localStorage:{getItem:()=>null},document:{querySelector:()=>({dataset:flag})}});
vm.runInContext(threads,sandbox);
assert.equal(vm.runInContext('continuousLearningEnabled()',sandbox),false);
// The paused action must return before touching the UI or calling extraction.
vm.runInContext('promptKnowledgeUpdate(null,{querySelector(){throw Error("paused prompt rendered")}},"edited reply")',sandbox);
flag.continuousLearning='1';
assert.equal(vm.runInContext('continuousLearningEnabled()',sandbox),true);
const nodes={policyStatus:{},officialPolicies:{},operationalPolicies:{}};
const sample={documents:[{level:1,id:'a',title:'Official',approval_status:'Approved'},{level:2,id:'b',title:'Operational',approval_status:'Proposed'}],official:[],operational:[],cases:[],semesters:[],categories:{}};
const policySandbox=vm.createContext({$:id=>nodes[id]||null,escape:String,fetch:async()=>({ok:true,json:async()=>sample})});
(async()=>{
 vm.runInContext(fs.readFileSync('static/policy_center.js','utf8'),policySandbox);
 await vm.runInContext('loadPolicyCenter()',policySandbox);
 assert.equal(nodes.policyStatus.textContent,'');
 assert.match(nodes.officialPolicies.innerHTML,/Official/);
 assert.match(nodes.operationalPolicies.innerHTML,/Operational/);
 console.log('6 scope-freeze JavaScript checks passed');
})().catch(error=>{console.error(error);process.exitCode=1});
