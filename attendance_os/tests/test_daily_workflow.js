const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/script.js','utf8').split("$('refreshEmailTasks').onclick")[0];
const threads=fs.readFileSync('static/email_threads.js','utf8');
const nodes={};
for(const id of ['metrics','queueSemester','queueCourse','queueSearch','queueFilters','queueFilterStatus','readyCount','reviewCount','reviewSentStatus','ready','needsReview','reviewList','setupNotice'])
 nodes[id]={value:'',replaceChildren(...children){this.options=children},addEventListener(){}};
const context=vm.createContext({document:{getElementById:id=>nodes[id]},localStorage:{getItem:()=>null},sessionStorage:{setItem(){}},Option:class{constructor(text,value){this.text=text;this.value=value}}});
vm.runInContext(source,context);
vm.runInContext(`
const sample={id:'1',name:'Alex Mock',studentId:'100',email:'alex@example.test',course:'ISOM5510',semester:'2026-27 Fall-1 (MSBA)',section:'L2',session:1,date:'2026-11-02',count:1,total:1,policy:{action:'generate_email',subject:'Reminder',body:'Synthetic draft',notification_type:'absence_reminder_1'}};
tasks=[sample,
 {...sample,id:'2',name:'Jamie Mock',course:'ISOM5460',studentId:'200'},
 {...sample,id:'3',name:'Pat Mock',studentId:'300',count:3,session:3,policy:{...sample.policy,notification_type:'formal_warning'}},
 {...sample,id:'4',name:'Sam Mock',studentId:'400',policy:{action:'manual_review',review_reason:'Verify conflict'}},
 {...sample,id:'5',semester:'2025-26 Fall-1 (MSBA)',name:'Old Mock',studentId:'500',sent:'2026-11-02'}
];
function recordedSentCount(){return 1}
function renderEmailHistory(){}
renderHome();
`,context);
assert.equal(vm.runInContext('pending()[0].id',context),'3');
assert.match(nodes.metrics.innerHTML,/Needs Review/);
assert.equal(nodes.readyCount.textContent,'3');
assert.equal(nodes.reviewCount.textContent,'1');
vm.runInContext("queueFilters.course='ISOM5510';renderHome()",context);
assert.equal(nodes.readyCount.textContent,'2 of 3');
assert.equal(nodes.reviewCount.textContent,'1 of 1');
assert.doesNotMatch(nodes.ready.innerHTML,/Jamie Mock/);
vm.runInContext("queueFilters.search='400';renderHome()",context);
assert.match(nodes.reviewList.innerHTML,/Sam Mock/);
assert.equal(nodes.readyCount.textContent,'0 of 3');
vm.runInContext('resetQueueFilters()',context);
assert.equal(nodes.readyCount.textContent,'3');
assert.equal(nodes.reviewCount.textContent,'1');
assert.match(nodes.ready.innerHTML,/Jamie Mock/);

const previewContext=vm.createContext({localStorage:{getItem:()=>null},escape:String,hasDraft:()=>true,validRecipient:()=>true});
vm.runInContext(threads,previewContext);
const html=vm.runInContext("noticeEvidence({policy:{policy_references:[{section:'Official rule',document:'Policy',locator:'Paragraph 1',excerpt:'Evidence text'}]}})",previewContext);
assert.match(html,/Official rule/);
assert.match(html,/Evidence text/);
assert.match(threads,/data-action="sent".*Mark as Sent/);
console.log('Daily workflow: priority, all-course totals, filters, staff review, and policy evidence passed');
