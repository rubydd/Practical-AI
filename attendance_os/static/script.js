'use strict';
const $=id=>document.getElementById(id);
const storageKey='hkust-attendance-os-email-status-v1';
const today=()=>new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Hong_Kong',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
const dateLabel=day=>new Intl.DateTimeFormat('en-US',{dateStyle:'long',timeZone:'UTC'}).format(new Date(day+'T12:00:00Z'));
const escape=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const emailType=count=>['','First Reminder','Second Reminder','Third Absence Warning','Fourth Absence Warning'][count]||'Further Warning';
let tasks=[], sent={}, storageAvailable=true;
try{const saved=localStorage.getItem(storageKey);if(saved)sent=JSON.parse(saved)}
catch{storageAvailable=false}
let busy=false,feedbackTimer;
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
 if(!entries.length)return;
 if(!window.confirm('Clear '+entries.length+' completed email record(s) for '+semester+'? These reminders will stay marked as sent.'))return;
 for(const record of entries)sent[record.id]={sent:record.sent,cleared:true};
 persistSent();
 renderHome();
 if(storageAvailable)feedback('Completed email history cleared for '+semester+'.');
}
function showTasks(records){
 preserveSentHistory(records);
 tasks=records.map(task=>({...task,sent:sent[task.id]?.sent||null}));
 renderHome();
}
function pending(){
 return tasks.filter(t=>!t.sent).sort((a,b)=>Number(b.total>=4)-Number(a.total>=4)||a.date.localeCompare(b.date));
}
function warnings(){
 const flagged=new Map();
 for(const task of tasks){
   const key=JSON.stringify([task.semester,task.course,task.studentId]);
   const prior=flagged.get(key);
   if(task.total>=4&&(!prior||prior.date<task.date||(prior.date===task.date&&prior.session<task.session))){
     flagged.set(key,task);
   }
 }
 return [...flagged.values()].sort((a,b)=>b.total-a.total);
}
const validRecipient=email=>/^[a-z0-9.!#$%&'*+\/=?^_`{|}~-]+@[a-z0-9.-]+\.[a-z]{2,}$/i.test(email);
function taskEmail(t){
 const greeting=t.name?'Dear '+t.name+',':'Dear Student,';
 return {to:t.email,subject:t.course+' · '+emailType(t.count)+' · Session '+t.session,
 body:greeting+'\n\nOur attendance records show an absence for '+t.course+' Session '+t.session+' ('+t.section+') on '+dateLabel(t.date)+'. Your recorded absence count through this session is '+t.count+'.\n\nPlease contact the Program Office if you believe this record needs correction.\n\nBest regards,\nMSBA Program Office'};
}
function taskCard(t){
 const flagged=t.total>=4, contact=validRecipient(t.email);
 const button=(label,action)=>'<button data-action="'+action+'" data-id="'+escape(t.id)+'">'+label+'</button>';
 const actions=button('View Email','view')+(t.sent?(t.archived?'':button('Undo','undo')):
   (contact?button('Copy Recipient','to'):'')+button('Copy Subject','subject')+button('Copy Email Body','body')+
   (contact?button('Mark as Sent','sent'):''));
 return '<article class="card task'+(flagged?' flag':'')+'"><div class="row"><h3>'+escape(t.name||'Student')+' <small>· '+escape(t.studentId)+'</small></h3><span class="tag '+(t.sent?'success':flagged?'warning':'')+'">'+(t.sent?(t.archived?'Completed · Previous upload':'Completed'):'Not Sent')+'</span></div><small>'+ (contact?escape(t.email):'Verify recipient email in the master roster')+'</small><div class="facts"><span>'+escape(t.course)+(t.semester?' · '+escape(t.semester):'')+' · '+escape(t.section)+' · Session '+t.session+'</span><span>'+dateLabel(t.date)+'</span><strong class="'+(flagged?'warning':'')+'">'+t.count+' cumulative absence'+(t.count===1?'':'s')+'</strong><span>'+emailType(t.count)+'</span></div><div class="actions">'+actions+'</div></article>';
}
function renderHome(){
 const queue=pending(), done=completed(), completedToday=Object.values(sent).filter(t=>t?.sent===today()).length, warned=warnings().length;
 $('metrics').innerHTML=[['Total to Send',queue.length+completedToday],['Not Sent',queue.length],['Completed',completedToday],['Warning',warned]].map(([label,n])=>{
   const content='<span>'+label+'</span><strong>'+n+'</strong>';
   return label==='Warning'?'<button id="warningMetric" class="card metric'+(n?' alert':'')+'">'+content+'</button>':'<div class="card metric">'+content+'</div>';
 }).join('');
 $('ready').innerHTML=queue.length?queue.map(taskCard).join(''):'<p class="card empty">All email tasks completed.</p>';
 $('completedLabel').textContent='Completed Emails ('+done.length+')';
 renderHistoryActions(done);
 $('completedList').innerHTML=done.length?'<div class="list">'+done.map(taskCard).join('')+'</div>':'<p class="muted">No completed emails yet.</p>';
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
 if(!r)return '<div class="file"><strong>'+escape(section.name)+'</strong> <span class="muted">Not recorded</span></div>';
 const download=r.original_available?'<a class="download" href="/api/download/original/'+encodeURIComponent(r.id)+scope+'">Download Original File</a>':'<span class="muted">Original file unavailable</span>';
 return '<div class="row file"><div><strong>'+escape(section.name)+' · '+dateLabel(r.date)+'</strong><div class="facts"><span>'+r.total+' total students</span><span>'+r.present+' present</span><span>'+r.absent+' absent</span></div><span>'+escape(r.name)+'</span></div>'+download+'</div>';
}
function renderMasterSection(name,roster,sessions){
 const students=roster.filter(student=>student.sections.includes(name)).map(student=>{
   const marks=student.section_marks[name];
   return {...student,sections:[name],marks,absences:Object.values(marks).filter(mark=>mark==='Absent').length};
 });
 const content=students.length?attendanceTable(students,sessions):'<p class="empty">No students are listed for this section in the master.</p>';
 return '<details class="session"><summary>'+escape(name)+' <span class="muted">· '+students.length+' students</span></summary><div class="content">'+content+'</div></details>';
}
function renderSession(session,scope){
 const count=session.recorded_sections;
 const download=count?'<div class="actions"><a class="download" href="/api/download/session/'+session.number+scope+'">Download Session Records</a></div>':'';
 return '<details class="session"><summary>Session '+session.number+' <span class="muted">· '+count+' of '+session.sections.length+' sections recorded</span></summary><div class="content">'+session.sections.map(section=>renderSection(section,scope)).join('')+download+'</div></details>';
}
function renderCourse(course,semester){
 const roster=course.students;
 const scope=escape('?'+new URLSearchParams({semester,course:course.code}));
 const sectionNames=course.sessions[0]?.sections.map(section=>section.name)||[];
 const master='<details class="session"><summary>Master File</summary><div class="content"><div class="actions"><a class="download" href="/api/download/master'+scope+'">Download Master File</a><a class="download" href="/api/download/course'+scope+'">Download Course Attendance Records</a></div>'+sectionNames.map(name=>renderMasterSection(name,roster,course.sessions)).join('')+'</div></details>';
 const records='<details class="session"><summary>Session Records</summary><div class="content">'+course.sessions.map(session=>renderSession(session,scope)).join('')+'</div></details>';
 return '<details class="session"><summary>'+escape(course.code)+'</summary><div class="content">'+master+records+'</div></details>';
}
async function renderDatabase(){
 $('records').textContent='Loading attendance records…';
 try{
   const response=await fetch('/api/files');
   const payload=await response.json();
   if(!response.ok)throw Error(payload.error||'Could not load the attendance records.');
   $('records').innerHTML=payload.semesters.length?payload.semesters.map(semester=>
     '<details class="session"><summary>'+escape(semester.name)+'</summary><div class="content">'+semester.courses.map(course=>renderCourse(course,semester.name)).join('')+'</div></details>'
   ).join(''):'<p class="card empty">Upload an export on Home to add a semester.</p>';
 }catch(error){$('records').textContent=error.message}
}
function openDialog(title,body){$('dialogTitle').textContent=title;$('dialogBody').innerHTML=body;$('preview').showModal()}
function showWarnings(){
 const flagged=warnings();
 openDialog('Students with Four or More Absences',flagged.length?'<div class="table"><table><thead><tr><th>Student</th><th>Course</th><th>Absences</th><th>Latest Absence</th><th>Email Status</th></tr></thead><tbody>'+flagged.map(s=>{
   return '<tr><td>'+escape(s.name)+'</td><td>'+escape(s.course)+'</td><td>'+s.total+'</td><td>'+dateLabel(s.date)+'</td><td>'+(s.sent?'Completed':'Not Sent')+'</td></tr>';
 }).join('')+'</tbody></table></div>':'<p class="empty">No students have four or more absences.</p>');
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
let pendingMaster, masterBusy=false;
async function addMaster(file,semester=''){
 if(masterBusy||!file)return;
 masterBusy=true;$('masterBrowse').disabled=true;
 $('masterStatus').textContent='Reading '+file.name+'…';
 $('semesterForm').hidden=true;
 try{
   const form=new FormData();form.append('file',file);
   if(semester)form.append('semester',semester);
   const response=await fetch('/api/masters',{method:'POST',body:form});
   const payload=await response.json();
   if(payload.semester_required){
     pendingMaster=file;
     $('masterStatus').textContent=payload.error;
     $('semesterForm').hidden=false;$('masterSemester').focus();
     return;
   }
   if(!response.ok)throw Error(payload.error||'The master could not be added.');
   const item=payload.result;
   $('masterStatus').textContent='Added '+item.course+' for '+item.semester+' · '+item.students+' students · '+item.sections.join(', ');
   pendingMaster=null;$('masterSemester').value='';
   await renderDatabase();
 }catch(error){
   $('masterStatus').textContent=error.message;
   if(semester&&pendingMaster)$('semesterForm').hidden=false;
 }finally{masterBusy=false;$('masterBrowse').disabled=false;$('masterFile').value=''}
}
function setupMasterUpload(){
 $('masterBrowse').onclick=()=>$('masterFile').click();
 $('masterFile').onchange=()=>{pendingMaster=null;addMaster($('masterFile').files[0])};
 $('semesterForm').onsubmit=event=>{event.preventDefault();addMaster(pendingMaster,$('masterSemester').value.trim())};
 for(const type of ['dragover','dragleave','drop'])$('masterDrop').addEventListener(type,event=>{
   event.preventDefault();$('masterDrop').classList.toggle('active',type==='dragover');
   if(type!=='drop')return;
   if(event.dataTransfer.files.length!==1){$('masterStatus').textContent='Drop one Master Excel workbook at a time.';return}
   pendingMaster=null;addMaster(event.dataTransfer.files[0]);
 });
}
async function upload(file){
 if(busy||!file)return;
 $('result').hidden=true;
 if(!/\.xlsx$/i.test(file.name)||!file.size){$('processing').textContent='Choose a non-empty .xlsx export.';return}
 if(file.size>10*1024*1024){$('processing').textContent='Choose an export no larger than 10 MB.';return}
 busy=true;$('browse').disabled=true;$('processing').textContent='Processing '+file.name+'…';
 try{
   const form=new FormData();form.append('file',file);
   let response=await fetch('/api/upload',{method:'POST',body:form});
   let payload=await response.json();
   while(response.status===409&&payload.replacement_required){
     const prior=payload.existing;
     const message=prior.name+' is already recorded for '+prior.course+' Session '+prior.session+' ('+prior.section+'). Replace the original file and the attendance data for this session and section? Emails marked as sent will be kept.';
     if(!window.confirm(message)){
       preserveSentHistory(payload.previous_tasks);
       $('processing').textContent='Replacement cancelled. The existing file and attendance are unchanged.';
       $('emailQueue').hidden=false;
       const history=await fetch('/api/email-tasks');
       if(history.ok)showTasks((await history.json()).tasks);
       return;
     }
     preserveSentHistory(payload.previous_tasks);
     form.set('replace_id',prior.id);
     response=await fetch('/api/upload',{method:'POST',body:form});
     payload=await response.json();
   }
   if(!response.ok)throw Error(payload.error||'The upload could not be processed.');
   showResult(payload.result,payload.duplicate);
   if(payload.duplicate){
     $('result').querySelector('h2').textContent='Already Processed';
   }
   if(payload.replaced)$('result').querySelector('h2').textContent='Attendance Replaced';
   showValidation(payload.result);$('processing').textContent='';
   $('emailQueue').hidden=false;
   if(Array.isArray(payload.tasks))showTasks(payload.tasks);
   else $('ready').textContent='The server is running an older version. Restart Flask from the updated project.';
 }catch(error){$('processing').textContent=error.message||'Could not reach the local attendance server.'}
 finally{busy=false;$('browse').disabled=false;$('file').value=''}
}
$('browse').onclick=()=>$('file').click();
$('file').onchange=()=>upload($('file').files[0]);
for(const type of ['dragover','dragleave','drop'])$('drop').addEventListener(type,event=>{
 event.preventDefault();$('drop').classList.toggle('active',type==='dragover');
 if(type==='drop'){
   if(event.dataTransfer.files.length!==1){$('processing').textContent='Drop one card reader file at a time.';return}
   upload(event.dataTransfer.files[0]);
 }
});
document.addEventListener('click',event=>{
 const button=event.target.closest('button');
 if(!button)return;
 if(button.id==='clearCompletedHistory'){clearCompletedHistory();return}
 if(button.id==='warningMetric'){showWarnings();return}
 const action=button.dataset.action;
 const active=tasks.find(t=>t.id===button.dataset.id);
 const task=(action==='view'&&sent[button.dataset.id])||active;
 if(!task)return;
 const email=taskEmail(task);
 if(action==='view'){
   const ready=validRecipient(email.to);
   const mail='mailto:'+encodeURIComponent(email.to).replace('%40','@')+'?subject='+encodeURIComponent(email.subject)+'&body='+encodeURIComponent(email.body);
   openDialog('Email Preview','<p><strong>To</strong> '+(ready?escape(email.to):'Verify recipient email in the master roster')+'</p><p><strong>Subject</strong> '+escape(email.subject)+'</p><pre>'+escape(email.body)+'</pre>'+(ready&&!task.sent?'<div class="actions"><a class="download" href="'+escape(mail)+'">Open in Mail App</a></div>':''));
   return;
 }
 if(['to','subject','body'].includes(action)){copy(email[action]);return}
 if(action==='sent'||action==='undo'){
   saveStatus(task,action==='sent'?today():null);
   renderHome();if(storageAvailable)feedback(action==='sent'?'Marked as sent.':'Moved back to Ready-to-Send Emails.');
 }
});
if(document.querySelector("main").dataset.page==="database"){setupMasterUpload();renderDatabase()}
