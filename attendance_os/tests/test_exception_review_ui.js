const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const src=fs.readFileSync('static/script.js','utf8').split("$('refreshEmailTasks').onclick")[0];

(async()=>{
  const nodes={reviewHistory:{},reviewHistoryLabel:{},reviewHistoryList:{},preview:{open:true,close(){this.open=false}}};
  const button={disabled:false},status={};
  const form={elements:{note:{value:'Handled by office'},outcome:{value:'handled_externally'}},
    querySelector(selector){return selector==='button'?button:status}};
  nodes.dialogBody={querySelector:()=>form,contains:()=>true};
  let request, refreshed=0;
  const ctx=vm.createContext({document:{getElementById:id=>nodes[id]},
    localStorage:{getItem:()=>null},fetch:async(url,options)=>{
      request={url,...JSON.parse(options.body)};
      return {ok:true,json:async()=>({saved:true})};
    }});
  vm.runInContext(src,ctx);
  vm.runInContext(`
  const mock={id:'case',studentId:'100',name:'Mock Student',semester:'2026-27 Fall-1 (MSBA)',course:'ISOM5510',section:'L2',session:4,date:'2026-11-05',count:4,total:4,policy:{action:'manual_review',review_reason:'Manual decision required'},review:{status:'open',fingerprint:'a',revision:0}};
  tasks=[mock];
  reviewOutcomes={handled_externally:'Handled outside Attendance OS'};
  refreshEmailTasks=async()=>{};
  feedback=()=>{};
  `,ctx);
  assert.equal(vm.runInContext('reviewTasks().length',ctx),1);
  assert.match(vm.runInContext('reviewControls(mock)',ctx),/Resolve Case/);
  assert.match(vm.runInContext('reviewControls(mock)',ctx),/does not change attendance/);
  vm.runInContext('bindReviewControls(mock)',ctx);
  await form.onsubmit({preventDefault(){}});
  assert.equal(request.url,'/api/reviews');
  assert.equal(request.action,'resolve');
  assert.equal(request.note,'Handled by office');
  assert.equal(nodes.preview.open,false);
  vm.runInContext(`
  const event={action:'resolve',outcome_label:'Handled outside Attendance OS',note:'Handled by office',case:{section:'L2',date:'2026-11-04',count:3,reason:'Old <reason>'},recorded_at:'2026-12-29T02:00:00Z'};
  mock.review={status:'resolved',fingerprint:'a',revision:1,event};
  reviewHistory=[{task_id:'case',status:'resolved',case:mock,events:[event]}];
  renderReviewHistory();
  `,ctx);
  assert.equal(vm.runInContext('reviewTasks().length',ctx),0);
  assert.match(nodes.reviewHistoryList.innerHTML,/Handled by office/);
  assert.match(nodes.reviewHistoryList.innerHTML,/2026-11-04 · 3 cumulative absences · Old &lt;reason&gt;/);
  assert.match(vm.runInContext("renderSection({name:'L2',registered_students:2,recorded_students:1,unrecorded_students:1,upload:{date:'2026-11-05',total:1,present:0,absent:1,name:'partial.xlsx'}},'')",ctx),/1\/2 roster students marked · 1 unrecorded/);
  assert.match(nodes.reviewHistoryList.innerHTML,/View \/ Reopen Case/);
  assert.match(vm.runInContext('reviewControls(mock)',ctx),/Reopen Case/);
  vm.runInContext("mock.review={status:'open',fingerprint:'b',revision:1,changed:true};",ctx);
  assert.equal(vm.runInContext('reviewTasks().length',ctx),1);
  assert.match(vm.runInContext('reviewControls(mock)',ctx),/underlying case changed/);
  console.log('Review UI: record outcome, resolved history, reopen control, changed case passed');
})().catch(error=>{console.error(error);process.exitCode=1});
