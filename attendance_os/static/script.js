'use strict';
const $=id=>document.getElementById(id);
const storageKey='hkust-attendance-os-email-status-v1';
const batchStorageKey='hkust-attendance-os-last-upload-v1';
const filterStorageKey='hkust-attendance-os-queue-filters-v1';
const today=()=>new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Hong_Kong',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
const dateLabel=day=>new Intl.DateTimeFormat('en-US',{dateStyle:'long',timeZone:'UTC'}).format(new Date(day+'T12:00:00Z'));
const escape=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const notificationLabels={absence_reminder_1:'First Reminder',absence_reminder_2:'Second Reminder',formal_warning:'Formal Warning'};
const validRecipient=email=>/^[a-z0-9.!#$%&'*+\/=?^_`{|}~-]+@[a-z0-9.-]+\.[a-z]{2,}$/i.test(email);
const hasDraft=task=>task.policy?.action==='generate_email'&&task.policy.subject&&task.policy.body;
const sendable=task=>Boolean(hasDraft(task));
const flaggedByPolicy=task=>{
 const limit=task.policy?.policy_interpretation?.withdrawal_threshold?.more_than_absences;
 return Number.isInteger(limit)&&task.total>limit;
};
let tasks=[], sent={}, storageAvailable=true;
try{
 const saved=localStorage.getItem(storageKey);
 if(saved){
   const parsed=JSON.parse(saved);
   if(!parsed||typeof parsed!=='object'||Array.isArray(parsed))throw Error('Invalid saved status');
   sent=parsed;
 }
}
catch{storageAvailable=false}
let busy=false,feedbackTimer,queueRequest=0;
let queueFilters={semester:'',course:'',search:''};
let reviewHistory=[], reviewOutcomes={}, dataWork=[], workCourses=[], batchAttention=0;
function feedback(message){
 $('feedback').textContent=message;
 clearTimeout(feedbackTimer);
 feedbackTimer=setTimeout(()=>$('feedback').textContent='',5000);
}
function persistSent(){
 try{localStorage.setItem(storageKey,JSON.stringify(sent));storageAvailable=true}
 catch{storageAvailable=false;feedback('Browser storage is unavailable. Changes are available until this page closes.')}
}
function saveStatus(task, value){
 task.sent=value;
 if(value)sent[task.id]={...task};
 else delete sent[task.id];
 persistSent();
}
function preserveSentHistory(records){
 let changed=false;
 for(const task of records){
   const legacy=sent[task.legacyId];
   if(typeof legacy!=='string')continue;
   if(!sent[task.id])sent[task.id]={...task,sent:legacy};
   delete sent[task.legacyId];
   changed=true;
 }
 if(changed)persistSent();
}
function completed(){
 const current=new Set(tasks.map(task=>task.id));
 return Object.values(sent).filter(record=>record?.sent&&!record.cleared).map(record=>({...record,archived:!current.has(record.id)}))
   .sort((a,b)=>b.sent.localeCompare(a.sent));
}
function historySemester(record){
 return record.semester||record.id.split(':',1)[0];
}
function renderHistoryActions(done){
 const selector=$('completedSemester'), selected=selector.value;
 const semesters=[...new Set(done.map(historySemester))].sort();
 selector.replaceChildren(...semesters.map(semester=>new Option(semester,semester)));
 if(semesters.includes(selected))selector.value=selected;
 $('completedHistoryActions').hidden=!semesters.length;
}
function clearCompletedHistory(){
 const semester=$('completedSemester').value;
 const entries=completed().filter(record=>historySemester(record)===semester);
 if(!semester)return;
 if(!window.confirm('Clear student email history for '+semester+' in this browser? Reminders will stay marked as sent.'))return;
 for(const record of entries)sent[record.id]={sent:record.sent,cleared:true};
 const threadSaved=clearThreadSemester(semester);
 persistSent();
 renderHome();
 if(storageAvailable&&threadSaved)feedback('Student email history cleared for '+semester+'.');
}
function showTasks(records){
 preserveSentHistory(records);
 tasks=records.map(task=>({...task,sent:sent[task.id]?.sent||null}));
 renderHome();
}
function pending(){
 return tasks.filter(t=>!t.sent&&sendable(t)).sort((a,b)=>Number(flaggedByPolicy(b))-Number(flaggedByPolicy(a))||Number(b.policy?.notification_type==='formal_warning')-Number(a.policy?.notification_type==='formal_warning')||a.date.localeCompare(b.date)||a.session-b.session);
}
function warnings(){
 const flagged=new Map();
 for(const task of tasks){
   const key=JSON.stringify([task.semester,task.course,task.studentId]);
   const prior=flagged.get(key);
   if(flaggedByPolicy(task)&&(!prior||prior.date<task.date||(prior.date===task.date&&prior.session<task.session))){
     flagged.set(key,task);
   }
 }
 return [...flagged.values()].sort((a,b)=>b.total-a.total);
}
function studentCaseUrl(task){
 return '/students?semester='+encodeURIComponent(task.semester)+'&course='+encodeURIComponent(task.course)+'&student_id='+encodeURIComponent(task.studentId||task.student_id);
}
function taskCard(t,showStudentLink=true){
 const flagged=flaggedByPolicy(t), contact=validRecipient(t.email);
 const review=t.policy?.action==='manual_review'||(!t.sent&&!sendable(t));
 const button=(label,action,primary=false)=>'<button type="button"'+(primary?' class="primary"':'')+' data-action="'+action+'" data-id="'+escape(t.id)+'">'+label+'</button>';
 let actions=button(hasDraft(t)?'View Email':review?'Review Case':'View Record',review?'review':'view',review||!t.sent)+(showStudentLink?'<a class="download" href="'+escape(studentCaseUrl(t))+'">Student Case</a>':'');
 if(t.sent&&!t.archived&&!review)actions+=button('Undo','undo');
 if(!t.sent&&sendable(t)){
   actions+=(contact?button('Copy Recipient','to'):'')+button('Copy Subject','subject')+button('Copy Email Body','body')+button('Mark as Sent','sent');
 }
 const badge=review?'Policy Exception':t.sent?(t.archived?'Completed · Previous upload':'Completed'):'Ready to Send';
 const reason=review?'<p class="muted">'+escape(t.policy?.review_reason||'Policy draft unavailable.')+'</p>'+(t.review?.changed?'<p class="warning">Case changed since the previous review. Review again.</p>':''):'';
 const label=notificationLabels[t.policy?.notification_type]||'';
 return '<article class="card task'+(flagged?' flag':'')+'"><div class="row"><h3>'+escape(t.name||'Student')+' <small>· '+escape(t.studentId)+'</small></h3><span class="tag '+(review?'warning':t.sent?'success':flagged?'warning':'')+'">'+badge+'</span></div><small>'+ (contact?escape(t.email):'Recipient not available — enter manually in Outlook')+'</small><div class="facts"><span>'+escape(t.course)+(t.semester?' · '+escape(t.semester):'')+' · '+escape(t.section)+(t.attendance_section&&t.attendance_section!==t.section?' → '+escape(t.attendance_section):'')+' · Session '+t.session+'</span><span>'+dateLabel(t.date)+'</span><strong class="'+(flagged?'warning':'')+'">'+t.count+' cumulative absence'+(t.count===1?'':'s')+'</strong>'+ (label?'<span>'+escape(label)+'</span>':'')+'</div>'+reason+'<div class="actions">'+actions+'</div></article>';
}
function renderEmailMetrics(queueCount=pending().length){
 const sentCount=recordedSentCount(), warned=warnings().length, reviewCount=reviewTasks().length;
 $('metrics').innerHTML=[['Open work items',queueCount+reviewCount+dataWork.length,''],['Waiting / gaps',dataWork.length,'dataWorkMetric'],['Needs Review',reviewCount,'reviewMetric'],['To Send',queueCount,''],['Recorded sent',sentCount,''],['Warning',warned,'warningMetric']].map(([label,n,id])=>{
   const content='<span>'+label+'</span><strong>'+n+'</strong>';
   return id?'<button id="'+id+'" class="card metric'+(n?' alert':'')+'">'+content+'</button>':'<div class="card metric">'+content+'</div>';
 }).join('');
}
function filteredDataWork(){
 return dataWork.filter(i=>(!queueFilters.semester||i.semester===queueFilters.semester)&&(!queueFilters.course||i.course===queueFilters.course)&&
   (!queueFilters.search.trim()||[i.name,i.student_id,i.section,i.label].join(' ').toLowerCase().includes(queueFilters.search.trim().toLowerCase())));
}
function renderDataWork(){
 const panel=$('dataWork');if(!panel)return;
 const matching=filteredDataWork();
 panel.hidden=!matching.length;
 $('dataWorkCount').textContent=matching.length===dataWork.length?String(matching.length):matching.length+' of '+dataWork.length;
 $('dataWorkList').innerHTML=matching.map(i=>{
   const href=i.kind==='transfer_wait'?studentCaseUrl(i):'/database?'+new URLSearchParams({semester:i.semester,course:i.course,session:i.session});
   return '<article class="card task row"><div><strong>'+escape(i.label)+'</strong><p class="muted">'+escape(i.semester)+' · '+escape(i.course)+' · '+escape(i.section)+' · Session '+escape(i.session)+(i.name?' · '+escape(i.name):'')+'</p></div><a class="download" href="'+escape(href)+'">'+(i.kind==='transfer_wait'?'Open Student Case':'Check Session Records')+'</a></article>';
 }).join('');
 const open=pending().length+reviewTasks().length+dataWork.length;
 $('workStatus').textContent=open?open+' known open work items across registered courses. Data gaps, reviews and drafts are separate items and may relate to the same student. Sent records are local to this browser.':
   'No known open items from imported records. Unstarted sessions are not evaluated; confirm the timetable before closing the day. Sent records are local to this browser.';
 if(batchAttention)$('workStatus').textContent+=' Last batch: '+batchAttention+' failed, skipped or unprocessed file(s). Check the batch results before closing the day.';
}
function restorableDrafts(){
 return tasks.filter(task=>task.sent&&sendable(task));
}
function restoreDrafts(drafts){
 for(const task of drafts){
   task.sent=null;
   delete sent[task.id];
 }
 persistSent();
 renderHome();
 if(storageAvailable)feedback(drafts.length+' draft'+(drafts.length===1?'':'s')+' restored to the queue.');
}
function restoreClearedDrafts(){
 const drafts=restorableDrafts().filter(task=>sent[task.id]?.cleared);
 if(drafts.length&&window.confirm('Restore '+drafts.length+' drafts marked as sent by mistake? This does not send any emails.')){
   restoreDrafts(drafts);
 }
}
function reviewSentStatus(){
 const drafts=restorableDrafts();
 if(!drafts.length)return;
 const rows=drafts.map((task,index)=>
   '<label class="row"><span><input type="checkbox" name="draft" value="'+index+'"> '+
   escape(task.name||'Student')+' · '+escape(task.studentId)+'</span><small>'+
   escape(task.course)+' · '+escape(task.section)+' · Session '+task.session+'</small></label>'
 ).join('');
 openDialog('Review Sent Status','<p>The app tracks manual sent marks. Select only messages you have not sent.</p>'+
   '<form id="restoreSentForm"><div class="list">'+rows+'</div>'+
   '<div class="actions"><button type="button" id="selectAllSentDrafts">Select All</button>'+
   '<button type="submit" class="primary">Restore Selected to Queue</button></div>'+
   '<p id="restoreSentStatus" role="status"></p></form>');
 const form=$('restoreSentForm');
 $('selectAllSentDrafts').onclick=()=>{
   for(const checkbox of form.querySelectorAll('input[type="checkbox"]'))checkbox.checked=true;
 };
 form.onsubmit=event=>{
   event.preventDefault();
   const selected=[...form.querySelectorAll('input:checked')];
   if(!selected.length){
     $('restoreSentStatus').textContent='Select at least one draft.';
     return;
   }
   restoreDrafts(selected.map(checkbox=>drafts[Number(checkbox.value)]));
   $('preview').close();
 };
}
function emptyQueueMessage(reviewCount){
 const processed=tasks.filter(task=>task.sent).length;
 const cleared=tasks.filter(task=>sent[task.id]?.cleared).length;
 const reasons=[];
 if(processed){
   reasons.push(processed+' attendance notice'+(processed===1?'s is':'s are')+' already marked as sent.');
 }
 if(cleared){
   reasons.push('Clearing the email history keeps the sent status, so those notices do not return to the queue.');
 }
 if(reviewCount){
   reasons.push(reviewCount+' case'+(reviewCount===1?' needs':'s need')+' staff review before sending.');
 }
 return reasons.join(' ')||'No attendance notices are ready to send.';
}
function reviewTasks(){
 return tasks.filter(t=>(t.policy?.action==='manual_review'||(!t.sent&&!sendable(t)&&t.policy?.action!=='no_email_required'))&&t.review?.status!=='resolved');
}
function filterQueue(records,filters=queueFilters){
 const words=filters.search.trim().toLowerCase().split(/\s+/).filter(Boolean);
 return records.filter(t=>(!filters.semester||t.semester===filters.semester)&&
   (!filters.course||t.course===filters.course)&&
   words.every(word=>[t.name,t.studentId,t.email].join(' ').toLowerCase().includes(word)));
}
function setFilterOptions(){
 const scopes=[...tasks,...reviewHistory.map(group=>group.case),...dataWork,...workCourses];
 const semesters=[...new Set(scopes.map(t=>t.semester).filter(Boolean))].sort().reverse();
 if(!semesters.includes(queueFilters.semester))queueFilters.semester='';
 const courses=[...new Set(scopes.filter(t=>!queueFilters.semester||t.semester===queueFilters.semester).map(t=>t.course).filter(Boolean))].sort();
 if(!courses.includes(queueFilters.course))queueFilters.course='';
 for(const [id,values,key,label] of [['queueSemester',semesters,'semester','All semesters'],['queueCourse',courses,'course','All courses']]){
   const select=$(id);
   select.replaceChildren(new Option(label,''),...values.map(value=>new Option(value,value)));
   select.value=queueFilters[key];
 }
 if($('queueSearch').value!==queueFilters.search)$('queueSearch').value=queueFilters.search;
 $('queueFilters').hidden=!scopes.length;
}
function persistQueueFilters(){
 try{sessionStorage.setItem(filterStorageKey,JSON.stringify(queueFilters))}catch{}
}
function resetQueueFilters(){
 queueFilters={semester:'',course:'',search:''};
 persistQueueFilters();renderHome();
}
function setupQueueFilters(){
 if(!$('queueSemester'))return;
 try{
   const saved=JSON.parse(sessionStorage.getItem(filterStorageKey)||'null');
   if(saved&&['semester','course','search'].every(k=>typeof saved[k]==='string'))queueFilters=saved;
 }catch{}
 for(const [id,key,event] of [['queueSemester','semester','change'],['queueCourse','course','change'],['queueSearch','search','input']]){
   $(id).addEventListener(event,()=>{
     queueFilters[key]=$(id).value;
     if(key==='semester')queueFilters.course='';
     persistQueueFilters();renderHome();
   });
 }
 $('resetQueueFilters').onclick=resetQueueFilters;
}
function renderHome(){
 const allReady=pending(), allReview=reviewTasks();
 renderEmailMetrics(allReady.length);
 setFilterOptions();
 const queue=filterQueue(allReady), review=filterQueue(allReview);
 const active=Boolean(queueFilters.semester||queueFilters.course||queueFilters.search.trim());
 $('readyCount').textContent=active?queue.length+' of '+allReady.length:String(queue.length);
 $('reviewCount').textContent=active?review.length+' of '+allReview.length:String(review.length);
 $('queueFilterStatus').textContent=active?'Showing '+(queue.length+review.length+filteredDataWork().length)+' of '+(allReady.length+allReview.length+dataWork.length)+' open work items. Dashboard totals cover all courses.':'';
 $('reviewSentStatus').hidden=!restorableDrafts().length;
 const cleared=restorableDrafts().filter(task=>sent[task.id]?.cleared).length;
 const restore=cleared?'<div class="actions"><button type="button" class="primary" id="restoreClearedDrafts">Restore '+cleared+' Draft'+(cleared===1?'':'s')+' to Queue</button></div>':'';
 $('ready').innerHTML=queue.length?queue.map(t=>taskCard(t)).join(''):'<div class="card empty"><p>'+escape(active&&allReady.length?'No ready emails match these filters.':emptyQueueMessage(allReview.length))+'</p>'+restore+'</div>';
 $('needsReview').hidden=!review.length;
 $('reviewList').innerHTML=review.map(t=>taskCard(t)).join('');
 renderReviewHistory();
 renderDataWork();
 renderEmailHistory();
}
function renderReviewHistory(){
 const section=$('reviewHistory');
 if(!section)return;
 const active=new Map(tasks.map(t=>[t.id,t]));
 const groups=reviewHistory.map(group=>({...group,case:{...group.case,name:active.get(group.task_id)?.name||''}}));
 const matching=groups.filter(group=>filterQueue([group.case]).length);
 section.hidden=!groups.length;
 $('reviewHistoryLabel').textContent='Exception Review History ('+matching.length+(matching.length!==groups.length?' of '+groups.length:'')+')';
 $('reviewHistoryList').innerHTML=matching.length?matching.map(group=>{
   const c=group.case;
   const state=group.status==='resolved'?'Resolved':group.status==='open'?'Open / changed':'No longer active';
   const label=c.name?escape(c.name)+' · '+escape(c.studentId):'Student '+escape(c.studentId);
   const history=group.events.map(event=>{
     const snapshot=event.case||c;
     const context=[snapshot.section,snapshot.date,snapshot.count!=null?snapshot.count+' cumulative absences':null,snapshot.reason].filter(Boolean).map(escape).join(' · ');
     return '<article class="block"><strong>'+escape(event.action==='resolve'?event.outcome_label:'Reopened')+'</strong><p class="muted">'+escape(new Date(event.recorded_at).toLocaleString('en-GB',{timeZone:'Asia/Hong_Kong'}))+' HKT</p><p class="muted">'+context+'</p><p class="review-note">'+escape(event.note)+'</p></article>';
   }).join('');
   return '<details class="card"><summary>'+label+' · '+escape(c.course)+' · Session '+escape(c.session)+' · '+state+'</summary><div class="content"><p class="muted">'+escape(c.semester)+' · '+escape(c.section)+' · '+dateLabel(c.date)+'</p>'+history+
     (group.status==='resolved'?'<div class="actions"><button type="button" data-action="review" data-id="'+escape(group.task_id)+'">View / Reopen Case</button></div>':'')+'</div></details>';
 }).join(''):'<p class="muted">No review history matches these filters.</p>';
}
function reviewControls(task){
 const review=task.review;
 if(!review)return '';
 const resolved=review.status==='resolved';
 const outcomes=Object.entries(reviewOutcomes).map(([id,label])=>'<option value="'+escape(id)+'">'+escape(label)+'</option>').join('');
 return '<section class="card panel block review-controls"><h3>'+ (resolved?'Review disposition':'Record Review Outcome')+'</h3>'+
   (resolved?'<p><strong>'+escape(review.event.outcome_label)+'</strong></p><p class="review-note">'+escape(review.event.note)+'</p>':
   (review.changed?'<p class="warning">The underlying case changed after an earlier review.</p>':''))+
   '<form data-review-form class="mail-thread">'+(resolved?'':'<label>Outcome<select name="outcome" required><option value="">Select outcome</option>'+outcomes+'</select></label>')+
   '<label>'+ (resolved?'Why reopen?':'Brief handling note')+'<textarea name="note" rows="3" maxlength="1000" required placeholder="Record the action or handoff, not sensitive personal details."></textarea></label>'+
   '<p class="muted">This records staff handling only. It does not change attendance, approve an exemption, clear a warning or send an email.</p>'+
   '<div class="actions"><button type="submit" class="primary">'+(resolved?'Reopen Case':'Resolve Case')+'</button></div><p data-review-status role="status"></p></form></section>';
}
function bindReviewControls(task){
 const form=$('dialogBody').querySelector('[data-review-form]');
 if(!form)return;
 form.onsubmit=async event=>{
   event.preventDefault();
   const button=form.querySelector('button'),status=form.querySelector('[data-review-status]');
   if(button.disabled)return;
   const action=task.review.status==='resolved'?'reopen':'resolve';
   const note=form.elements.note.value.trim();
   if(!note){status.textContent='Enter a brief handling note.';return}
   button.disabled=true;status.textContent='Saving review…';
   try{
     const response=await fetch('/api/reviews',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
       task_id:task.id,semester:task.semester,course:task.course,
       fingerprint:task.review.fingerprint,revision:task.review.revision,action,
       outcome:form.elements.outcome?.value||null,note
     })});
     const payload=await response.json();
     if(!response.ok)throw Error(payload.error||'Could not save review.');
     if($('preview').open&&$('dialogBody').contains(form))$('preview').close();
     await refreshActiveView();
     feedback(action==='resolve'?'Review resolved and recorded.':'Case reopened.');
   }catch(error){status.textContent=error.message}
   finally{button.disabled=false}
 };
}
function showResult(record, duplicate){
 $('result').hidden=false;
 $('result').innerHTML='<h2 class="success">Successfully Processed</h2><p>'+escape(record.name)+'</p><div class="facts"><strong>'+escape(record.course)+'</strong><span>'+escape(record.semester)+'</span><span>'+dateLabel(record.date)+'</span><span>Session '+record.session+'</span><span>'+escape(record.section)+'</span></div><div class="facts"><span>'+record.total+' total students</span><span>'+record.present+' present</span><span>'+record.absent+' absent</span></div>'+(duplicate?'':'<small>Original file saved · Master file updated · Cumulative absences calculated</small>');
}
function showValidation(record){
 if(!record.warnings?.length)return;
 const details=document.createElement('details');
 details.className='block';
 details.innerHTML='<summary class="warning">'+record.warnings.length+' attendance validation warning(s)</summary><ul>'+record.warnings.map(w=>'<li>'+escape(w)+'</li>').join('')+'</ul>';
 $('result').append(details);
}
function attendanceTable(roster,sessions){
 if(!roster.length)return '<p class="empty">Upload an export on Home to see attendance here.</p>';
 const headers=sessions.map(s=>'<th>Session '+s.number+'</th>').join('');
 const rows=roster.map(s=>'<tr class="'+(s.absences>=4?'flag':'')+'"><td>'+escape(s.id)+'</td><td>'+escape(s.name)+'</td><td>'+escape(s.sections.join(', '))+'</td>'+sessions.map(session=>'<td>'+escape(s.marks[session.number]||'Not Recorded')+'</td>').join('')+'<td><strong>'+s.absences+'</strong></td></tr>').join('');
 return '<div class="table"><table aria-label="Course attendance"><thead><tr><th>Student ID</th><th>Student Name</th><th>Section</th>'+headers+'<th>Total Absences</th></tr></thead><tbody>'+rows+'</tbody></table></div>';
}
function renderSection(section,scope){
 const r=section.upload;
 const coverage=section.registered_students!=null?'<p class="'+(section.unrecorded_students?'warning':'muted')+'">'+section.recorded_students+'/'+section.registered_students+' roster students marked'+(section.unrecorded_students?' · '+section.unrecorded_students+' unrecorded':'')+'</p>':'';
 if(!r)return '<div class="file"><strong>'+escape(section.name)+'</strong> <span class="muted">No session file uploaded</span>'+coverage+'</div>';
 const download=r.original_available?'<a class="download" href="/api/download/original/'+encodeURIComponent(r.id)+scope+'">Download Original File</a>':'<span class="muted">Original file unavailable</span>';
 return '<div class="row file"><div><strong>'+escape(section.name)+' · '+dateLabel(r.date)+'</strong><div class="facts"><span>'+r.total+' students in export</span><span>'+r.present+' present</span><span>'+r.absent+' absent</span></div><span>'+escape(r.name)+'</span>'+coverage+'</div>'+download+'</div>';
}
function renderMasterSection(name,roster,sessions,transfers=[]){
 const students=roster.filter(student=>student.sections.includes(name)).map(student=>{
   const marks={...student.section_marks[name]};
   for(const record of transfers.filter(t=>t.student_id===student.id&&t.home===name)){
     if(record.status==='Attended via Transfer'||record.status.startsWith('Waiting')||record.status.startsWith('Needs Review'))marks[record.session]=record.status;
   }
   return {...student,sections:[name],marks,absences:Object.values(marks).filter(mark=>mark==='Absent').length};
 });
 const content=students.length?attendanceTable(students,sessions):'<p class="empty">No students are listed for this section in the master.</p>';
 const incoming=transfers.filter(t=>t.target===name && t.home!==name);
 const visitors=incoming.length?'<h3>Temporary Transfers (not registered)</h3>'+transferTable(incoming):'';
 return '<details class="session"><summary>'+escape(name)+' <span class="muted">· '+students.length+' registered students</span></summary><div class="content">'+content+visitors+'</div></details>';
}
function renderSession(session,scope){
 const count=session.recorded_sections;
 const download=count?'<div class="actions"><a class="download" href="/api/download/session/'+session.number+scope+'">Download Session Records</a></div>':'';
 return '<details class="session" data-session="'+session.number+'"><summary>Session '+session.number+' <span class="muted">· '+count+' of '+session.sections.length+' sections uploaded</span></summary><div class="content">'+session.sections.map(section=>renderSection(section,scope)).join('')+download+'</div></details>';
}
function transferTable(rows){
 return rows.length?'<div class="table"><table><thead><tr><th>Student</th><th>From</th><th>To</th><th>Session</th><th>Status</th></tr></thead><tbody>'+rows.map(t=>'<tr><td>'+escape(t.name||t.student_id)+' · '+escape(t.student_id)+'</td><td>'+escape(t.home)+'</td><td>'+escape(t.target)+'</td><td>'+escape(t.session)+'</td><td>'+escape(t.status)+'</td></tr>').join('')+'</tbody></table></div>':'<p class="muted">No temporary transfers recorded.</p>';
}
function renderTransfers(course,scope,sectionNames){
 const roster=course.students.filter(s=>s.sections.length===1);
 const rows=course.transfers||[], history=course.transfer_history||[];
 const form=sectionNames.length>1&&roster.length?'<form data-transfer-form data-scope="'+scope+'" class="card panel block"><h3>Record a Temporary Section Transfer</h3><label>Student<select name="student_id" required><option value="">Choose student</option>'+roster.map(s=>'<option value="'+escape(s.id)+'">'+escape(s.name)+' · '+escape(s.id)+' · '+escape(s.sections[0])+'</option>').join('')+'</select></label><label>Target section<select name="target" required><option value="">Choose section</option>'+sectionNames.map(n=>'<option>'+escape(n)+'</option>').join('')+'</select></label><fieldset><legend>Sessions</legend>'+course.sessions.map(s=>'<label><input type="checkbox" name="sessions" value="'+s.number+'"> Session '+s.number+'</label>').join('')+'</fieldset><label>Action<select name="action"><option value="approve">Approve</option><option value="cancel">Cancel approval</option></select></label><label>Approval / cancellation reference<textarea name="note" required maxlength="1000" rows="2" placeholder="Email date or reference; no sensitive details."></textarea></label><button type="submit" class="primary">Save Transfer</button><p data-transfer-status role="status"></p></form>':'<p class="muted">Register at least two sections to approve temporary transfers.</p>';
 const log=history.length?'<details><summary>Approval history ('+history.length+')</summary>'+history.slice().reverse().map(t=>'<p>'+escape(t.student_id)+' · Session '+escape(t.session)+' · '+escape(t.home)+' → '+escape(t.target)+' · '+escape(t.action)+' · '+escape(t.recorded_at)+'<br><span class="muted">'+escape(t.note)+'</span></p>').join('')+'</details>':'';
 return '<details class="session" data-transfer-panel><summary>Temporary Section Transfers ('+rows.length+')</summary><div class="content">'+form+transferTable(rows)+log+'</div></details>';
}
function renderCourse(course,semester){
 const roster=course.students;
 const scope=escape('?'+new URLSearchParams({semester,course:course.code}));
 const sectionNames=course.sessions[0]?.sections.map(section=>section.name)||[];
 const master='<details class="session"><summary>Master File</summary><div class="content"><div class="actions"><a class="download" href="/api/download/master'+scope+'">Download Master File</a><a class="download" href="/api/download/course'+scope+'">Download Course Attendance Records</a><button type="button" data-master-action="replace" data-scope="'+scope+'">Replace Master File</button><button type="button" data-master-action="remove" data-scope="'+scope+'">Remove Master File</button></div>'+sectionNames.map(name=>renderMasterSection(name,roster,course.sessions,course.transfers||[])).join('')+'</div></details>';
 const records='<details class="session"><summary>Session Records</summary><div class="content">'+course.sessions.map(session=>renderSession(session,scope)).join('')+'</div></details>';
 return '<details class="session" data-course="'+escape(course.code)+'"><summary>'+escape(course.code)+'</summary><div class="content">'+renderTransfers(course,scope,sectionNames)+master+records+'</div></details>';
}
async function submitTransfer(form){
 const status=form.querySelector('[data-transfer-status]'), button=form.querySelector('button[type=submit]');
 const scope=new URLSearchParams(form.dataset.scope);
 const data=new FormData(form);
 const sessions=data.getAll('sessions').map(Number);
 if(!sessions.length){status.textContent='Choose at least one session.';return}
 button.disabled=true;status.textContent='Saving transfer…';
 try{
   const response=await fetch('/api/transfers',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({semester:scope.get('semester'),course:scope.get('course'),student_id:data.get('student_id'),target:data.get('target'),sessions,note:data.get('note'),action:data.get('action')})});
   const payload=await response.json();
   if(!response.ok)throw Error(payload.error||'Could not save transfer.');
   await renderDatabase();
   const latest=[...$('records').querySelectorAll('[data-transfer-form]')].find(f=>f.dataset.scope===form.dataset.scope);
   if(latest){
     let container=latest.parentElement;
     while(container&&container!==$('records')){if(container.tagName==='DETAILS')container.open=true;container=container.parentElement}
     latest.querySelector('[data-transfer-status]').textContent='Transfer saved.';
   }
 }catch(error){status.textContent=error.message}
 finally{button.disabled=false}
}
async function renderDatabase(){
 $('records').textContent='Loading attendance records…';
 try{
   const response=await fetch('/api/files');
   const payload=await response.json();
   if(!response.ok)throw Error(payload.error||'Could not load the attendance records.');
   $('records').innerHTML=payload.semesters.length?payload.semesters.map(semester=>
     '<details class="session" data-semester="'+escape(semester.name)+'"><summary>'+escape(semester.name)+'</summary><div class="content">'+semester.courses.map(course=>renderCourse(course,semester.name)).join('')+'</div></details>'
   ).join(''):'<p class="card empty">Add a course master to get started.</p>';
   const deepLink=new URLSearchParams(window.location.search);
   if(deepLink.has('semester')&&deepLink.has('course')){
     const semester=[...$('records').querySelectorAll('[data-semester]')].find(d=>d.dataset.semester===deepLink.get('semester'));
     const course=semester&&[...semester.querySelectorAll('[data-course]')].find(d=>d.dataset.course===deepLink.get('course'));
     if(course){semester.open=true;course.open=true;const session=[...course.querySelectorAll('[data-session]')].find(d=>d.dataset.session===deepLink.get('session'));
       if(session){session.parentElement.closest('details').open=true;session.open=true;session.scrollIntoView({block:'start'});}
     }
   }
 }catch(error){$('records').textContent=error.message}
}
function refreshActiveView(){
 return typeof refreshStudentProfile==='function'&&document.querySelector('main').dataset.page==='students'?refreshStudentProfile():refreshEmailTasks();
}
function renderActiveView(){
 if(typeof renderStudentProfile==='function'&&document.querySelector('main').dataset.page==='students')renderStudentProfile();
 else renderHome();
}
function openDialog(title,body){$('dialogTitle').textContent=title;$('dialogBody').innerHTML=body;$('preview').showModal()}
function showWarnings(){
 const flagged=warnings();
 openDialog('Students Flagged by Attendance Policy',flagged.length?'<div class="table"><table><thead><tr><th>Student</th><th>Course / Semester</th><th>Absences</th><th>Latest Absence</th><th>Action</th></tr></thead><tbody>'+flagged.map(s=>{
   return '<tr><td>'+escape(s.name)+'</td><td>'+escape(s.course)+'<br><small>'+escape(s.semester||'')+'</small></td><td>'+s.total+'</td><td>'+dateLabel(s.date)+'</td><td>'+(s.review?.status==='resolved'?'Review resolved — warning remains':!sendable(s)?'Staff review required':s.sent?'Completed':'Email pending')+'</td></tr>';
 }).join('')+'</tbody></table></div>':'<p class="empty">No students currently exceed the retrieved policy threshold.</p>');
}
async function copy(text){
 try{await navigator.clipboard.writeText(text)}
 catch{
   const input=document.createElement('textarea');
   input.value=text;($('preview').open?$('preview'):document.body).append(input);input.select();
   let copied=false;try{copied=document.execCommand('copy')}catch{}finally{input.remove()}
   if(!copied){feedback('Clipboard access unavailable. Select and copy from View Email.');return}
 }
 feedback('Copied to clipboard.');
}
let pendingMaster, replacementTarget, masterBusy=false;
async function addMaster(file,semester='',targetCourse){
 if(masterBusy||!file)return;
 masterBusy=true;$('masterBrowse').disabled=true;
 $('masterStatus').textContent='Reading '+file.name+'…';
 $('semesterForm').hidden=true;
 try{
   const form=new FormData();form.append('file',file);
   if(semester)form.append('semester',semester);
   if(targetCourse)form.append('target_course',targetCourse);
   const submit=()=>fetch('/api/masters',{method:'POST',body:form});
   let response=await submit(), payload=await response.json();
   while(payload.replacement){
     const {course,semester,revision}=payload.replacement;
     const message='Replace the master for '+course+' in '+semester+'? The previous workbook and its session uploads will move to a local backup. The new workbook becomes the active record.';
     if(!window.confirm(message)){
       $('masterStatus').textContent='Replacement cancelled.';
       pendingMaster=null;
       return;
     }
     form.set('replace_revision',revision);
     response=await submit();
     payload=await response.json();
   }
   if(payload.semester_required){
     pendingMaster=file;
     $('semesterForm').reset();
     updateCustomSemester();
     $('masterStatus').textContent=payload.error;
     $('semesterForm').hidden=false;$('masterSemester').focus();
     return;
   }
   if(!response.ok)throw Error(payload.error||'The master could not be added.');
   const item=payload.result;
   $('masterStatus').textContent=(item.replaced?'Replaced the master for ':'Added ')+item.course+' for '+item.semester+' · '+item.students+' students · '+item.sections.join(', ');
   pendingMaster=null;
   await renderDatabase();
 }catch(error){
   $('masterStatus').textContent=error.message;
   if(semester&&pendingMaster)$('semesterForm').hidden=false;
 }finally{masterBusy=false;$('masterBrowse').disabled=false;$('masterFile').value=''}
}
function updateCustomSemester(){
 const isOther=$('masterSemester').value==='other', input=$('masterOtherSemester');
 $('masterOtherSemesterField').hidden=!isOther;
 input.disabled=!isOther;
 input.required=isOther;
}
function setupMasterUpload(){
 $('records').addEventListener('submit',event=>{const form=event.target.closest('[data-transfer-form]');if(form){event.preventDefault();submitTransfer(form)}});
 $('masterBrowse').onclick=()=>{replacementTarget=null;$('masterFile').click()};
 $('masterFile').onchange=()=>{
   const target=replacementTarget;
   replacementTarget=null;
   pendingMaster=null;
   addMaster($('masterFile').files[0],target?.get('semester')||'',target?.get('course'));
 };
 $('records').addEventListener('click',async event=>{
   const button=event.target.closest('[data-master-action]');
   if(!button||masterBusy)return;
   const scope=button.dataset.scope, target=new URLSearchParams(scope);
   if(button.dataset.masterAction==='replace'){
     replacementTarget=target;
     $('masterFile').click();
     return;
   }
   const label=target.get('course')+' in '+target.get('semester');
   if(!window.confirm('Remove the master for '+label+'? The workbook and its session uploads will move to a local backup.'))return;
   masterBusy=true;
   button.disabled=true;
   try{
     const response=await fetch('/api/masters'+scope,{method:'DELETE'});
     if(!response.ok)throw Error('Could not remove the master. Refresh the Database and try again.');
     $('masterStatus').textContent='Removed the master for '+label+'.';
     pendingMaster=null;
     $('semesterForm').hidden=true;
     await renderDatabase();
   }catch(error){$('masterStatus').textContent=error.message}
   finally{masterBusy=false;button.disabled=false}
 });
 $('masterSemester').onchange=updateCustomSemester;
 $('semesterForm').onsubmit=event=>{
   event.preventDefault();
   const selected=$('masterSemester').value;
   const semester=selected==='other'?$('masterOtherSemester').value.trim():selected;
   if(semester)addMaster(pendingMaster,semester);
 };
 for(const type of ['dragover','dragleave','drop'])$('masterDrop').addEventListener(type,event=>{
   event.preventDefault();$('masterDrop').classList.toggle('active',type==='dragover');
   if(type!=='drop')return;
   if(event.dataTransfer.files.length!==1){$('masterStatus').textContent='Drop one Master Excel workbook at a time.';return}
   pendingMaster=null;addMaster(event.dataTransfer.files[0]);
 });
}
async function refreshEmailTasks(){
 const requestId=++queueRequest;
 const button=$('refreshEmailTasks');
 button.disabled=true;$('emailTaskStatus').textContent='Loading saved email tasks…';
 // Do not expose old drafts if attendance has changed or the refresh fails.
 $('emailQueue').hidden=true;
 try{
   const response=await fetch('/api/email-tasks');
   if(!response.ok)throw Error('Could not load email tasks. Try again.');
   const payload=await response.json();
   if(requestId!==queueRequest)return;
   reviewHistory=Array.isArray(payload.review_history)?payload.review_history:[];
   reviewOutcomes=payload.review_outcomes||{};
   dataWork=Array.isArray(payload.data_work)?payload.data_work:[];
   workCourses=Array.isArray(payload.courses)?payload.courses:[];
   showTasks(payload.tasks);
   if($('setupNotice'))$('setupNotice').hidden=!Array.isArray(payload.courses)||payload.courses.length>0;
   $('emailQueue').hidden=false;
   button.textContent='Refresh Work Queue';
   $('emailTaskStatus').textContent='';
 }catch(error){if(requestId===queueRequest)$('emailTaskStatus').textContent=error.message+' Email queue hidden until a successful refresh.'}
 finally{if(requestId===queueRequest)button.disabled=false}
}
async function uploadOne(file){
 if(!/\.xlsx$/i.test(file.name)||!file.size)throw Error('Choose a non-empty .xlsx export.');
 if(file.size>10*1024*1024)throw Error('Choose an export no larger than 10 MB.');
 const form=new FormData();form.append('file',file);form.append('defer_tasks','1');
 for(let attempt=0;attempt<5;attempt++){
   const response=await fetch('/api/upload',{method:'POST',body:form});
   const payload=await response.json();
   if(response.status===422&&payload.date_format_required){
     if(!window.confirm(file.name+'\n\n'+payload.error+'\n\nImport using MM/DD/YYYY?'))return {status:'Skipped',message:'Date confirmation declined.'};
     form.set('date_format','MDY');continue;
   }
   if(response.status===409&&payload.replacement_required){
     const prior=payload.existing;
     preserveSentHistory(payload.previous_tasks||[]);
     if(!window.confirm(file.name+'\n\n'+prior.name+' is already recorded for '+prior.course+' Session '+prior.session+' ('+prior.section+'). Replace its attendance? Emails marked as sent will be kept.'))return {status:'Skipped',message:'Replacement declined; existing attendance retained.'};
     form.set('replace_id',prior.id);continue;
   }
   if(!response.ok)throw Error(payload.error||'The upload could not be processed.');
   return {status:payload.duplicate?'Already Processed':payload.replaced?'Replaced':'Imported',record:payload.result,message:payload.tasks_error||''};
 }
 throw Error('Too many confirmation retries. Try this file again.');
}
function renderBatchResults(results,total,restored=false){
 const count=results.filter(r=>r.record).length;
 batchAttention=results.filter(r=>!r.record).length+Math.max(0,total-results.length);
 $('result').hidden=false;
 $('result').innerHTML='<h2>'+(restored?'Last Batch Upload Results':'Batch Upload Results')+'</h2>'+(restored?'<p class="muted">Previous upload summary. Current attendance records are in Database.</p>':'')+'<p>'+count+' successful · '+results.filter(r=>r.status==='Failed').length+' failed · '+results.filter(r=>r.status==='Skipped').length+' skipped · '+results.length+'/'+total+' processed</p>'+results.map(r=>{
   const x=r.record;
   return '<div class="block file"><strong>'+escape(r.name)+'</strong> <span class="tag '+(x?'success':'warning')+'">'+escape(r.status)+'</span>'+(x?'<div class="facts"><span>'+escape(x.course)+(x.semester?' · '+escape(x.semester):'')+' · '+escape(x.section)+' · Session '+escape(x.session)+'</span><span>'+dateLabel(x.date)+'</span><span>'+x.total+' students · '+x.present+' present · '+x.absent+' absent</span></div>':'')+(r.message?'<p>'+escape(r.message)+'</p>':'')+(x?.warnings?.length?'<details><summary>Attendance validation warnings ('+x.warnings.length+')</summary><ul>'+x.warnings.map(w=>'<li>'+escape(w)+'</li>').join('')+'</ul></details>':'')+'</div>';
 }).join('');
 if(restored&&!batchAttention){const content=$('result').innerHTML;$('result').innerHTML='<details><summary>Last Batch Upload Results · '+count+' successful</summary><div class="content">'+content+'</div></details>'; }
}
function saveBatchResults(results,total,complete){
 // Store only the rendered upload summary in this browser tab, not the
 // workbook, student roster, or email drafts. The master remains authoritative.
 try{sessionStorage.setItem(batchStorageKey,JSON.stringify({results,total,complete}))}
 catch{/* Storage may be disabled; the server still owns the attendance records. */}
}
function restoreBatchResults(){
 try{
   const saved=JSON.parse(sessionStorage.getItem(batchStorageKey)||'null');
   if(!saved||!Array.isArray(saved.results)||!Number.isInteger(saved.total)||saved.total<1||saved.results.length>saved.total)return;
   renderBatchResults(saved.results,saved.total,true);
   $('processing').textContent=saved.complete?'Last upload summary restored.':'Previous batch was interrupted. Check Database before retrying unfinished files.';
 }catch{/* Ignore unavailable or damaged tab storage. */}
}
function protectUploadNavigation(event){
 if(!busy)return;
 event.preventDefault();
 event.returnValue='';
}
function initHome(){
 initEmailHistory();
 setupQueueFilters();
 restoreBatchResults();
 return refreshEmailTasks();
}
async function uploadBatch(files){
 if(busy||!files.length)return;
 busy=true;++queueRequest;$('browse').disabled=true;$('refreshEmailTasks').disabled=true;$('result').hidden=true;$('emailQueue').hidden=true;
 window.addEventListener('beforeunload',protectUploadNavigation);
 const results=[];
 saveBatchResults(results,files.length,false);
 try{
   for(const file of files){
     $('processing').textContent='Processing '+(results.length+1)+' of '+files.length+': '+file.name+'…';
     try{results.push({name:file.name,...await uploadOne(file)})}
     catch(error){results.push({name:file.name,status:'Failed',message:error.message||'Could not reach the local attendance server.'})}
     saveBatchResults(results,files.length,results.length===files.length);
     renderBatchResults(results,files.length);
   }
   $('processing').textContent='Batch complete. Review individual file results below.';
   await refreshEmailTasks();
 }finally{busy=false;window.removeEventListener('beforeunload',protectUploadNavigation);$('browse').disabled=false;$('refreshEmailTasks').disabled=false;$('file').value=''}
}
$('refreshEmailTasks').onclick=refreshEmailTasks;
$('browse').onclick=()=>$('file').click();
$('file').onchange=()=>uploadBatch(Array.from($('file').files));
for(const type of ['dragover','dragleave','drop'])$('drop').addEventListener(type,event=>{
 event.preventDefault();$('drop').classList.toggle('active',type==='dragover');
 if(type==='drop')uploadBatch(Array.from(event.dataTransfer.files));
});
document.addEventListener('click',event=>{
 const button=event.target.closest('button');
 if(!button)return;
 if(button.id==='clearCompletedHistory'){clearCompletedHistory();return}
 if(button.id==='restoreClearedDrafts'){restoreClearedDrafts();return}
 if(button.id==='reviewSentStatus'){reviewSentStatus();return}
 if(button.id==='warningMetric'){showWarnings();return}
 if(button.id==='dataWorkMetric'){resetQueueFilters();if(dataWork.length)$('dataWork').scrollIntoView({block:'start'});return}
 if(button.id==='reviewMetric'){resetQueueFilters();if(reviewTasks().length)$('needsReview').scrollIntoView({block:'start'});return}
 const action=button.dataset.action;
 const active=tasks.find(t=>t.id===button.dataset.id);
 const task=(action==='view'&&sent[button.dataset.id])||active;
 if(!task)return;
 const email={to:task.email,subject:task.policy?.subject,body:task.policy?.body};
 if(action==='view'||action==='review'){
   openEmailPreview(task);
   return;
 }
 if(action!=='undo'&&!sendable(task))return;
 if(action==='to'&&!validRecipient(task.email)){feedback('Enter the recipient manually in Outlook.');return}
 if(['to','subject','body'].includes(action)){copy(email[action]);return}
 if(action==='sent'||action==='undo'){
   saveStatus(task,action==='sent'?today():null);
   if($('preview').open)$('preview').close();
   renderActiveView();if(storageAvailable)feedback(action==='sent'?'Marked as sent.':'Moved back to Ready-to-Send Emails.');
 }
});
if(document.querySelector("main").dataset.page==="database"){setupMasterUpload();renderDatabase()}

if(document.querySelector("main").dataset.page==="home"){
 initHome();
 // Back/forward cache may restore the old DOM without rerunning scripts.
 window.addEventListener('pageshow',event=>{if(event.persisted&&!busy){restoreBatchResults();refreshEmailTasks()}});
}
