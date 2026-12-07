const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/script.js','utf8').split("$('refreshEmailTasks').onclick")[0];
const ctx=vm.createContext({localStorage:{getItem:()=>null},console});
vm.runInContext(source+`
const example={id:'a',name:'Student',studentId:'1',email:'',course:'ISOM5510',section:'L2',session:1,date:'2026-11-02',count:1,policy:{action:'generate_email',subject:'Subject',body:'Body'}};
const missing=taskCard(example);
const valid=taskCard({...example,email:'student@example.com'});
const exception=taskCard({...example,policy:{action:'manual_review',review_reason:'Policy requires authorization'}});
tasks=[example,{...example,id:'b',policy:{action:'manual_review'}},{...example,id:'c',sent:'2026-11-02'}];
`,ctx);
for(const [expression,expected] of [['sendable(example)',true],['missing.includes("Ready to Send")',true],['missing.includes("Copy Subject")',true],['missing.includes("Copy Email Body")',true],['missing.includes("Mark as Sent")',true],['missing.includes("Copy Recipient")',false],['valid.includes("Copy Recipient")',true],['exception.includes("Policy Exception")',true],['exception.includes("Mark as Sent")',false],['pending().length',1]])assert.equal(vm.runInContext(expression,ctx),expected,expression);
console.log('10 manual queue checks passed');
