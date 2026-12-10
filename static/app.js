'use strict';
const $=s=>document.querySelector(s),  esc=v=>String(v??'').replace(/[&<>"']/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
const opt=(values,selected='')=>values.map(v=>`<option${v===selected?' selected':''}>${esc(v)}</option>`).join('');
const badge=(v,cls='')=>`<span class="badge ${cls}">${esc(v)}</span>`;
const date=v=>v?new Date(v).toLocaleDateString(undefined,{day:'numeric',month:'short',year:'numeric'}):'Unknown date';
const eid=v=>`EVT-${String(v).padStart(6,'0')}`, sid=v=>`SRC-${String(v).padStart(6,'0')}`;
const levelLabel=v=>({L3:'Full text',L2:'Partial',L1:'Snippet',L0:'Metadata'}[v]||'Metadata'), levelBadge=v=>badge(levelLabel(v),v==='L3'?'ok':'');
const CONTENT_LABELS={snippet:'Snippet',summary:'Summary',full_text:'Full text',pdf:'PDF text'};
const CONTENT_TYPE_RANK={pdf:4,full_text:3,summary:2,snippet:1};
const CONTENT_LEVEL_RANK={L3:3,L2:2,L1:1,L0:0};
let detailSeenContent=new Map();
function contentLabel(record){return record.content_type==='snippet'?(record.content_format==='feed'?'Feed excerpt':'Derived excerpt'):(CONTENT_LABELS[record.content_type]||record.content_type);}
function contentRank(record){return (CONTENT_LEVEL_RANK[record.content_level]||0)*10+(CONTENT_TYPE_RANK[record.content_type]||0);}
function bestContent(records){return (records||[]).filter(record=>record.status==='completed'&&(record.text_content||'').trim()).sort((a,b)=>contentRank(b)-contentRank(a))[0]||null;}
function contentKey(record){return record.content_hash||('text:'+(record.text_content||''));}
function contentBody(text,label){text=text||'';return `<p>${esc(text.slice(0,2000))}${text.length>2000?'…':''}</p>${text.length>2000?`<details><summary>Read full ${esc(label)}</summary><p>${esc(text.slice(0,20000))}${text.length>20000?'…':''}</p></details>`:''}`;}
function renderAcquisition(article,best,onlyIssues){
 const records=(article.contents||[]).filter(record=>!onlyIssues||record.status!=='completed'||record.is_truncated);
 if(!records.length)return '';
 const notable=records.some(record=>record.status!=='completed'||record.is_truncated);
 if(!onlyIssues&&records.length<=1&&!notable)return '';
 const seen=new Set(best?[contentKey(best)]:[]);
 const rows=records.map(record=>{
  const text=(record.text_content||'').trim(),shown=!!best&&record.id===best.id,key=contentKey(record);
  const duplicate=!shown&&seen.has(key);
  if(text&&!shown)seen.add(key);
  const hint=shown?'<p class="hint">Shown above as the primary content.</p>':duplicate?'<p class="hint">Identical to another representation in this publication; the text is not repeated.</p>':'';
  return `<div class="content-record"><div class="rowline"><div class="badges">${badge(contentLabel(record))}${levelBadge(record.content_level)}${badge(record.status,record.status==='completed'?'ok':'warn')}${record.error_reason?badge(record.error_reason,'warn'):''}${record.is_truncated?badge('Truncated','warn'):''}</div><span class="secondary">${esc(record.word_count)} words</span></div>${text&&!shown&&!duplicate?`<details><summary>View ${esc(contentLabel(record).toLowerCase())}</summary>${contentBody(text,contentLabel(record).toLowerCase())}</details>`:hint}<p class="hint">${esc(record.origin_url)} · ${esc(record.extractor_version)} · ${esc(record.content_hash||'No text hash')}</p></div>`;
 });
 return `<details class="acquisition-trail"><summary>${onlyIssues?'Acquisition issues':'Acquisition records'} (${records.length})</summary>${rows.join('')}</details>`;
}
function renderPublicationContent(article,seen){
 const best=bestContent(article.contents),fallback=(article.body||'').trim(),text=(best?best.text_content:fallback)||'';
 if(!text.trim())return `<p class="hint">No stored content.</p>${renderAcquisition(article,best,false)}`;
 const key=best?contentKey(best):('body:'+text);
 if(seen.has(key)){const first=seen.get(key);return `<p class="hint">Collected content identical to PUB-${String(first).padStart(6,'0')} (shown above); the text is not repeated.</p>${renderAcquisition(article,best,true)}`;}
 seen.set(key,article.id);
 const label=best?contentLabel(best):'Feed excerpt',level=best?best.content_level:'L1';
 const meta=best?`${esc(best.word_count)} words · ${esc(best.origin_url)} · ${esc(best.extractor_version)} · ${esc(best.content_hash||'No text hash')}`:'Collected feed text.';
 return `<div class="content-viewer"><div class="badges">${badge(label)}${levelBadge(level)}${best&&best.is_truncated?badge('Truncated','warn'):''}</div>${contentBody(text,label.toLowerCase())}<p class="hint">${meta}</p></div>${renderAcquisition(article,best,false)}`;
}
let view='feed', query='', category='', status='', data=[], info={}, searchTimer, polling=false, detailId=null, offset=0, total=0, selected=new Map(), bulkForce=false, bulkPdf=true, bulkJob=null, bulkTimer=null, exportMode='best_available', exportNotes=true, exportEvidence=true, exportDocuments=true, exportSources=true, exportOpen=true, exportTitle='';
async function api(path,obj){const r=await fetch(path,obj===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(obj)});const v=await r.json();if(!r.ok)throw new Error(v.error||r.statusText);return v;}
async function apiPage(path){const r=await fetch(path);const v=await r.json();if(!r.ok)throw new Error(v.error||r.statusText);return {items:v,total:Number(r.headers.get('X-Total-Count')||v.length)};}
function notify(msg){$('#notice').textContent=msg;}
function failure(e){notify(e.message||String(e));}
function setView(v){view=v; document.querySelectorAll('.nav').forEach(b=>b.classList.toggle('active',b.dataset.view===v));$('#page-title').textContent={feed:'Intelligence overview',saved:'Research queue',watches:'Watchlists & PIRs',sources:'Source register'}[v];draw().catch(failure);}
async function loadStatus(){info=await api('/api/status');const m=info.metrics;$('#metrics').innerHTML=[['Intelligence events',m.events],['Publications',m.publications],['Unreviewed',m.unreviewed],['Active feeds',m.sources]].map(([l,v])=>`<div class="metric"><div class="value">${v}</div><div class="label">${l}</div></div>`).join('');$('#refresh').disabled=info.refresh.running;$('#refresh').textContent=info.refresh.running?'Collecting…':'↻ Collect feeds';if(info.refresh.running)notify(info.refresh.message);}
async function draw(){const v=view;await loadStatus();if(view!==v)return;if(v==='feed'||v==='saved'){renderFilters();await reloadStories();}else if(v==='sources')await sources();else await watches();}
function renderFilters(){$('#workspace').innerHTML=`<div class="filterbar"><input id="search" aria-label="Search intelligence" placeholder="Search CVE, actor, campaign, sector…" value="${esc(query)}"><select id="category" aria-label="Category"><option value="">All categories</option>${opt(info.categories,category)}</select><select id="status" aria-label="Review status"><option value="">All statuses</option>${opt(['new','reading','reviewed','archived'],status)}</select></div><div class="listhead"><h2>${view==='saved'?'Pinned intelligence events':'Intelligence events'}</h2><span class="secondary" id="count"></span></div><div id="bulk-bar" class="bulk-bar"></div><div id="job-panel"></div><div id="story-list" class="feed"></div>`;$('#search').addEventListener('input',e=>{query=e.target.value;clearTimeout(searchTimer);searchTimer=setTimeout(()=>reloadStories().catch(failure),250)});$('#category').onchange=e=>{category=e.target.value;reloadStories().catch(failure)};$('#status').onchange=e=>{status=e.target.value;reloadStories().catch(failure)};updateSelectionUI();renderJobPanel();}
async function reloadStories(more=false){
 if(!['feed','saved'].includes(view)||!$('#story-list'))return;
 if(!more){offset=0;data=[];}
 const p=new URLSearchParams({q:query,category,status,pinned:view==='saved'?'1':'0',limit:50,offset});
 const page=await apiPage('/api/stories?'+p);
 if(!$('#story-list'))return;
 total=page.total;data=data.concat(page.items);offset=data.length;
 $('#count').textContent=`${data.length} of ${total} displayed · ${info.metrics.demo} demo events in workspace`;
 const filtered=query||category||status||view==='saved';
 const empty=`<div class="empty"><h3>${filtered?'No matching events':'Your intelligence desk is empty'}</h3><p>${filtered?'Adjust your filters or pin an event.':'Collect the configured feeds, or load clearly labelled fictional records to explore the workflow.'}</p>${!filtered&&view==='feed'?'<button id="demo">Load demo records</button>':''}</div>`;
 $('#story-list').innerHTML=(data.map(s=>`<div class="story-card"><label class="story-select" title="Select event"><input type="checkbox" data-select="${s.id}" ${selected.has(s.id)?'checked':''} aria-label="Select ${esc(s.title)}"></label><button class="story" data-id="${s.id}"><div class="rowline"><div class="badges">${s.demo?badge('DEMO','demo'):''}${s.pinned?badge('Pinned','ok'):''}${levelBadge(s.content_level)}${s.tags.slice(0,4).map(t=>badge(t)).join('')}${badge(s.status)}</div><span class="secondary">${esc(date(s.latest_publication||s.updated))}</span></div><h3>${esc(s.title)}</h3>${s.match?`<div class="hint">Match: ${esc(s.match.label)}${s.match.page?' · Page '+esc(s.match.page):''}${s.match.publication?' · '+esc(s.match.publication):''}</div>`:''}<div class="rowline"><span class="secondary">${s.article_count} publication${s.article_count===1?'':'s'} · ${s.publisher_count} source records</span><span class="secondary">${esc(s.indicators.slice(0,4).join(' · '))}</span></div></button></div>`).join('')||empty)+(data.length<total?'<div class="rowline full-row"><button id="more" class="ghost">Load more</button></div>':'');
 document.querySelectorAll('.story').forEach(b=>b.onclick=()=>openDetail(Number(b.dataset.id)).catch(failure));
 document.querySelectorAll('[data-select]').forEach(box=>{
  box.addEventListener('click',e=>e.stopPropagation());
  box.onchange=()=>{
   const id=Number(box.dataset.select),item=data.find(row=>row.id===id);
   if(box.checked&&item)selected.set(id,{id,title:item.title,article_count:Number(item.article_count||0)});
   else if(!box.checked)selected.delete(id);
   updateSelectionUI();
  };
 });
 if($('#more'))$('#more').onclick=()=>reloadStories(true).catch(failure);
 if($('#demo'))$('#demo').onclick=async()=>{try{await api('/api/demo',{});await draw();notify('Fictional demonstration records loaded.');}catch(e){failure(e)}};
 updateSelectionUI();
}
function selectedPublications(){return [...selected.values()].reduce((sum,item)=>sum+Number(item.article_count||0),0);}
function selectionLabel(){const events=selected.size,publications=selectedPublications();return `${events} event${events===1?'':'s'} · ${publications} publication${publications===1?'':'s'} selected`;}
function syncStoryChecks(){document.querySelectorAll('[data-select]').forEach(box=>{box.checked=selected.has(Number(box.dataset.select));});}
function addSelection(items){items.forEach(item=>selected.set(Number(item.id),{id:Number(item.id),title:item.title,article_count:Number(item.article_count||0)}));syncStoryChecks();updateSelectionUI();}
function updateSelectionUI(){
 const bar=$('#bulk-bar');if(!bar)return;
 const actions=`<div class="bulk-actions"><button id="select-displayed" class="ghost" ${data.length?'':'disabled'}>Select displayed (${data.length})</button><button id="select-matching" class="ghost" ${total?'':'disabled'}>Select all ${total} matching</button>${selected.size?'<button id="clear-selection" class="ghost">Clear</button>':''}</div>`;
 if(!selected.size){
  bar.innerHTML=`<div class="rowline"><span class="secondary">Select events with the checkboxes to extract them in one job.</span>${actions}</div>`;
 }else{
  const overEvents=selected.size>200,overPublications=selectedPublications()>500;
  const busy=bulkJob&&!['completed','failed','cancelled'].includes(bulkJob.state);
  bar.innerHTML=`<div class="rowline"><strong>${selectionLabel()}</strong>${actions}</div><div class="selection-chips">${[...selected.values()].map(item=>`<span class="selection-chip">${esc(item.title.length>52?item.title.slice(0,52)+'…':item.title)}<button type="button" data-remove="${item.id}" aria-label="Remove ${esc(item.title)} from selection">×</button></span>`).join('')}</div><div class="bulk-options"><label class="check"><input id="bulk-force" type="checkbox" ${bulkForce?'checked':''}> Force refresh</label><label class="check"><input id="bulk-pdf" type="checkbox" ${bulkPdf?'checked':''}> Include PDFs</label><button id="bulk-extract" class="primary" ${busy||overEvents||overPublications?'disabled':''}>${busy?'Extraction running…':'Extract selected'}</button></div><details class="export-panel" ${exportOpen?'open':''}><summary>Export collection</summary><div class="export-options"><label>Collection title<input id="export-title" value="${esc(exportTitle)}" placeholder="Intelligence Collection"></label><label>Content<select id="export-mode"><option value="best_available" ${exportMode==='best_available'?'selected':''}>Best available content</option><option value="executive_summaries" ${exportMode==='executive_summaries'?'selected':''}>Executive summaries and snippets</option><option value="snippets_only" ${exportMode==='snippets_only'?'selected':''}>Snippets only</option><option value="metadata_only" ${exportMode==='metadata_only'?'selected':''}>Metadata only</option></select></label><label class="check"><input id="export-documents" type="checkbox" ${exportDocuments?'checked':''}> Documents</label><label class="check"><input id="export-notes" type="checkbox" ${exportNotes?'checked':''}> Notes</label><label class="check"><input id="export-evidence" type="checkbox" ${exportEvidence?'checked':''}> Evidence</label><label class="check"><input id="export-sources" type="checkbox" ${exportSources?'checked':''}> Source register</label><button id="export-collection" class="primary" ${overEvents||overPublications?'disabled':''}>Export ${selected.size} event${selected.size===1?'':'s'} (.md)</button></div><p class="hint">Best available writes one representation per publication. The file also includes provenance and any recorded extraction failures; it is generated locally.</p></details>${overEvents?'<p class="error">Bulk actions can contain at most 200 events.</p>':''}${overPublications?'<p class="error">Bulk actions can contain at most 500 publications. Remove events before continuing.</p>':''}`;
  $('#bulk-force').onchange=e=>{bulkForce=e.target.checked;};
  $('#bulk-pdf').onchange=e=>{bulkPdf=e.target.checked;};
  $('#bulk-extract').onclick=startBulkJob;
  const exportPanel=bar.querySelector('.export-panel');
  if(exportPanel)exportPanel.ontoggle=()=>{exportOpen=exportPanel.open;};
  $('#export-title').oninput=e=>{exportTitle=e.target.value;};
  $('#export-mode').onchange=e=>{exportMode=e.target.value;};
  $('#export-documents').onchange=e=>{exportDocuments=e.target.checked;};
  $('#export-notes').onchange=e=>{exportNotes=e.target.checked;};
  $('#export-evidence').onchange=e=>{exportEvidence=e.target.checked;};
  $('#export-sources').onchange=e=>{exportSources=e.target.checked;};
  $('#export-collection').onclick=exportCollection;
  document.querySelectorAll('[data-remove]').forEach(button=>{button.onclick=()=>{selected.delete(Number(button.dataset.remove));syncStoryChecks();updateSelectionUI();};});
 }
 $('#select-displayed').onclick=()=>addSelection(data);
 $('#select-matching').onclick=selectMatching;
 if($('#clear-selection'))$('#clear-selection').onclick=()=>{selected.clear();syncStoryChecks();updateSelectionUI();};
}
async function selectMatching(){
 const button=$('#select-matching');if(button)button.disabled=true;
 const p=new URLSearchParams({q:query,category,status,pinned:view==='saved'?'1':'0',limit:200});
 try{
  const selection=await api('/api/stories/selection?'+p);
  addSelection(selection.items||[]);
  notify(selection.truncated?`Selection limited to the first ${selection.limit} matching events.`:`${selection.events} matching event${selection.events===1?'':'s'} selected.`);
 }catch(e){failure(e);}finally{if($('#select-matching'))$('#select-matching').disabled=false;}
}
async function exportCollection(){
 const ids=[...selected.keys()];if(!ids.length)return;
 const button=$('#export-collection');if(button){button.disabled=true;button.textContent='Generating…';}
 try{
  const response=await fetch('/api/export/collection',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:exportTitle.trim()||'Intelligence Collection',story_ids:ids,format:'markdown',content_mode:exportMode,include_snippets:true,include_summaries:true,include_documents:exportDocuments,include_notes:exportNotes,include_evidence:exportEvidence,include_source_register:exportSources,query,categories:category})});
  if(!response.ok){let message=response.statusText;try{const value=await response.json();message=value.error||message;}catch(_){}throw new Error(message);}
  const blob=await response.blob(),disposition=response.headers.get('Content-Disposition')||'',match=disposition.match(/filename="([^"]+)"/);
  const url=URL.createObjectURL(blob),link=document.createElement('a');
  link.href=url;link.download=match?match[1]:'signaldesk-collection.md';document.body.appendChild(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
  const events=response.headers.get('X-Collection-Events')||String(ids.length),publications=response.headers.get('X-Collection-Publications')||'?';
  notify(`Collection exported: ${events} event${Number(events)===1?'':'s'}, ${publications} publication${Number(publications)===1?'':'s'}.`);
 }catch(e){failure(e);}finally{const current=$('#export-collection');if(current){current.disabled=false;current.textContent=`Export ${selected.size} event${selected.size===1?'':'s'} (.md)`;}}
}
async function startBulkJob(){
 const ids=[...selected.keys()];if(!ids.length)return;
 if(ids.length>200){notify('A job can contain at most 200 events.');return;}
 if(selectedPublications()>500){notify('A job can contain at most 500 publications.');return;}
 const button=$('#bulk-extract');if(button)button.disabled=true;
 try{
  const job=await api('/api/extraction/jobs',{story_ids:ids,force_refresh:bulkForce,include_pdf:bulkPdf});
  bulkJob=job;renderJobPanel();notify(`Extraction ${job.job_id} started for ${ids.length} event${ids.length===1?'':'s'}.`);watchBulkJob(job.job_id);
 }catch(e){failure(e);updateSelectionUI();}
}
function watchBulkJob(jobId){
 if(bulkTimer)clearInterval(bulkTimer);
 const poll=async()=>{
  try{
   const job=await api('/api/extraction/jobs/'+jobId);
   bulkJob=job;renderJobPanel();
   const progress=job.progress||{},inFlight=(progress.pending||0)+(progress.extracting||0);
   if(['completed','failed','cancelled'].includes(job.state)&&!inFlight){
    if(bulkTimer){clearInterval(bulkTimer);bulkTimer=null;}
    notify(`Extraction ${job.state}: ${progress.completed||0} completed, ${progress.restricted||0} restricted, ${progress.failed||0} failed.`);
    if(['feed','saved'].includes(view))await reloadStories();
    await loadStatus();updateSelectionUI();
   }
  }catch(e){if(bulkTimer){clearInterval(bulkTimer);bulkTimer=null;}failure(e);}
 };
 poll();bulkTimer=setInterval(poll,1200);
}
function renderJobPanel(){
 const panel=$('#job-panel');if(!panel)return;
 if(!bulkJob){panel.innerHTML='';return;}
 const progress=bulkJob.progress||{};
 const terminal=['completed','failed','cancelled'].includes(bulkJob.state);
 const issues=(bulkJob.items||[]).filter(item=>['failed','restricted','unsupported'].includes(item.status));
 panel.innerHTML=`<div class="card section job-panel"><div class="rowline"><h3>${esc(bulkJob.job_id)} · ${esc(bulkJob.state)}</h3><div class="bulk-actions">${terminal?'<button id="dismiss-job" class="ghost">Dismiss</button>':'<button id="cancel-job" class="ghost danger">Cancel job</button>'}</div></div><div class="badges job-progress">${badge('Total '+(progress.total||0))}${badge('Completed '+(progress.completed||0),'ok')}${badge('Restricted '+(progress.restricted||0),(progress.restricted?'warn':''))}${badge('Failed '+(progress.failed||0),(progress.failed?'warn':''))}${badge('Unsupported '+(progress.unsupported||0),(progress.unsupported?'warn':''))}${badge('Pending '+((progress.pending||0)+(progress.extracting||0)))}${badge('Cancelled '+(progress.cancelled||0))}</div><p class="hint">Completed content is retained. Cancellation stops pending publications; it does not undo completed retrieval.</p>${issues.length?`<details ${terminal?'open':''}><summary>Failures and restrictions (${issues.length})</summary>${issues.slice(0,50).map(item=>`<div class="job-item"><div class="badges">${badge(item.status,'warn')}${badge('PUB-'+String(item.article_id).padStart(6,'0'))}</div><div><strong>${esc(item.title)}</strong><div class="secondary">${esc(item.publisher||'')}${item.reason?' · '+esc(item.reason):''}</div></div></div>`).join('')}${issues.length>50?`<p class="hint">Showing the first 50 of ${issues.length} issues.</p>`:''}</details>`:''}</div>`;
 if($('#cancel-job'))$('#cancel-job').onclick=async()=>{try{bulkJob=await api('/api/extraction/jobs/'+bulkJob.job_id+'/cancel',{});renderJobPanel();notify('Cancellation requested. Completed content is retained.');}catch(e){failure(e);}};
 if($('#dismiss-job'))$('#dismiss-job').onclick=()=>{if(bulkTimer){clearInterval(bulkTimer);bulkTimer=null;}bulkJob=null;renderJobPanel();updateSelectionUI();};
}
async function openDetail(id){detailId=id;const s=await api('/api/story/'+id);detailSeenContent=new Map();$('#event-id').textContent=eid(id)+(s.demo?' / FICTIONAL DEMO':'');$('#event-title').textContent=s.title;$('#detail-body').innerHTML=`<div class="card section"><div class="rowline"><h3>Analyst workspace</h3><a href="/api/story/${id}/export">Export Markdown</a></div><form id="story-form"><div class="fields"><label>Review status<select id="detail-status">${opt(['new','reading','reviewed','archived'],s.status)}</select></label><label class="check"><input type="checkbox" id="pinned" ${s.pinned?'checked':''}> Pin to research queue</label><label class="field-wide">Research notes & hypotheses<textarea id="notes" placeholder="Record questions, competing hypotheses and uncertainties…">${esc(s.notes)}</textarea></label></div><div class="form-actions"><button class="primary">Save notes</button></div></form></div><h3>Publication timeline · ${s.articles.length}</h3><p class="hint">Grouping is provisional. Publication counts are not independent corroboration. Each record retains its publisher, original URL and collection time.</p>${s.articles.map(a=>`<article class="publication"><div class="rowline"><span class="secondary">${sid(a.source_id)} · PUB-${String(a.id).padStart(6,'0')} · ${esc(a.publisher)}</span>${levelBadge(a.content_level)}${badge('Source rating '+a.reliability)}</div><h3>${esc(a.title)}</h3><div class="secondary">Published ${esc(date(a.published))} · collected ${esc(date(a.collected))}</div>${renderPublicationContent(a,detailSeenContent)}${a.documents&&a.documents.length?`<details><summary>Associated documents (${a.documents.length})</summary>${a.documents.map(d=>`<div class="content-record"><div class="badges">${badge('PDF')}${badge(d.extraction_status,d.extraction_status==='completed'?'ok':'warn')}${d.error_reason?badge(d.error_reason,'warn'):''}</div><p><a href="${esc(d.url)}" target="_blank" rel="noopener noreferrer">${esc(d.title||d.url)}</a></p><p class="hint">${d.page_count?esc(d.page_count)+' pages · ':''}${d.file_size!=null?esc(d.file_size)+' bytes · ':''}SHA-256 ${esc(d.file_hash||'not recorded')}</p></div>`).join('')}</details>`:''}<div class="badges">${a.entities.map(x=>badge(x)).join('')}${a.categories.map(x=>badge(x)).join('')}</div><p class="hint">Association: ${esc(a.reason)}</p><div class="rowline"><a href="${esc(a.url)}" target="_blank" rel="noopener noreferrer">Original publication ↗</a><button data-extract="${a.id}" class="ghost">Enrich</button>${s.articles.length>1?`<button data-split="${a.id}" class="ghost">Separate event</button>`:''}</div></article>`).join('')}<div class="card section"><h3>Evidence register</h3><p class="hint">Record a specific claim and assess its credibility separately from source reliability.</p>${s.evidence.map(e=>`<div class="evidence"><div class="badges">${badge(e.assessment,e.assessment==='Corroborated'?'ok':'warn')}<span class="secondary">EVD-${String(e.id).padStart(6,'0')} ${e.article_id?'· PUB-'+String(e.article_id).padStart(6,'0'):''}</span></div><p>${esc(e.claim)}</p><span class="muted">${esc(e.notes)}</span></div>`).join('')}<form id="evidence-form" class="fields"><label class="field-wide">Claim<input id="claim" required placeholder="Specific observation or assertion"></label><label>Publication<select id="article"><option value="">Not linked</option>${s.articles.map(a=>`<option value="${a.id}">${esc(a.publisher+' — '+a.title.slice(0,70))}</option>`).join('')}</select></label><label>Assessment<select id="assessment">${opt(['Unverified','Corroborated','Contradicted','Inconclusive'])}</select></label><label class="field-wide">Assessment rationale<textarea id="rationale" placeholder="Independent corroboration, contradictions, limitations…"></textarea></label><button class="primary field-wide">Add evidence</button></form></div><p id="detail-error" class="error" role="status"></p>`;
const d=$('#detail');if(!d.open)d.showModal();$('#story-form').onsubmit=async e=>{e.preventDefault();try{await api('/api/story/'+id,{status:$('#detail-status').value,notes:$('#notes').value,pinned:$('#pinned').checked});await reloadStories();await loadStatus();$('#detail-error').textContent='Notes saved.'; }catch(e){$('#detail-error').textContent=e.message;}};$('#evidence-form').onsubmit=async e=>{e.preventDefault();try{await api('/api/story/'+id+'/evidence',{claim:$('#claim').value,article_id:$('#article').value?Number($('#article').value):null,assessment:$('#assessment').value,notes:$('#rationale').value});await openDetail(id);}catch(e){$('#detail-error').textContent=e.message;}};document.querySelectorAll('[data-split]').forEach(b=>b.onclick=async()=>{if(!confirm('Separate this publication into its own candidate event?'))return;try{await api('/api/story/'+id+'/split',{article_id:Number(b.dataset.split)});await openDetail(id);await reloadStories();await loadStatus();}catch(e){$('#detail-error').textContent=e.message;}});document.querySelectorAll('[data-extract]').forEach(b=>b.onclick=async()=>{try{const j=await api('/api/article/'+b.dataset.extract+'/extract',{force_refresh:true});notify('Extraction job '+j.job_id+' started');watchJob(j.job_id,id);}catch(e){$('#detail-error').textContent=e.message;}});}
function watchJob(jobId,storyId){const timer=setInterval(async()=>{try{const j=await api('/api/extraction/jobs/'+jobId);if(['completed','failed','cancelled'].includes(j.state)){clearInterval(timer);notify(`Extraction ${j.state}: ${j.progress.completed} completed, ${j.progress.restricted} restricted, ${j.progress.failed} failed.`);if(detailId===storyId)await openDetail(storyId);await reloadStories();await loadStatus();}}catch(e){clearInterval(timer);failure(e);}},1200);}
async function sources(){const items=await api('/api/sources');if(view!=='sources')return;$('#workspace').innerHTML=`<div class="card section"><div class="rowline"><h3>Add a source</h3><a href="/api/export/sources">Export source register CSV</a></div><form id="source-form" class="fields"><label>Publisher<input name="name" required placeholder="Organisation or publication"></label><label>Feed URL<input name="url" type="url" required placeholder="https://…"></label><label>Source type<select name="kind">${opt(['Government / CERT','Vendor','Independent research','Media','Academic','Industry','Other'])}</select></label><label>Reliability<select name="reliability">${opt(['A','B','C','D','E','F'],'F')}</select></label><label class="field-wide">Notes<input name="notes" placeholder="Provenance, limitations, scope"></label><button class="primary field-wide">Add source</button></form></div><p class="hint">Admiralty source reliability: A completely reliable; B usually reliable; C fairly reliable; D usually unreliable; E unreliable; F cannot be assessed. New sources default to F.</p><div class="source-list">${items.map(s=>`<form class="card source-card" data-source="${s.id}"><div><div class="badges">${badge(s.enabled?'Enabled':'Disabled',s.enabled?'ok':'')}${badge(s.kind)}<span class="secondary">${sid(s.id)}</span></div><h3>${esc(s.name)}</h3><a class="secondary" href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.url)}</a><p class="secondary">${s.articles} publications · Last success: ${esc(s.last_success?date(s.last_success):'Not collected')}</p>${s.error?`<p class="error">${esc(s.error)}</p>`:''}<label>Notes<input name="notes" value="${esc(s.notes)}"></label></div><div class="actions"><label>Reliability<select name="reliability">${opt(['A','B','C','D','E','F'],s.reliability)}</select></label><label class="check"><input name="enabled" type="checkbox" ${s.enabled?'checked':''}> Enabled</label><button>Save changes</button></div></form>`).join('')}</div>`;$('#source-form').onsubmit=async e=>{e.preventDefault();try{await api('/api/sources',Object.fromEntries(new FormData(e.target)));notify('Source added. Collect feeds to retrieve publications.');await draw();}catch(e){failure(e)}};document.querySelectorAll('[data-source]').forEach(f=>f.onsubmit=async e=>{e.preventDefault();try{await api('/api/source/'+f.dataset.source,{reliability:f.elements.reliability.value,notes:f.elements.notes.value,enabled:f.elements.enabled.checked});notify('Source updated.');await draw();}catch(e){failure(e)}});}
async function watches(){const items=await api('/api/watches');if(view!=='watches')return;$('#workspace').innerHTML=`<div class="card section"><h3>New watchlist / PIR</h3><p class="hint">Translate an intelligence requirement into a searchable keyword query. All words must match within a publication.</p><form id="watch-form" class="fields"><label>Requirement / watch name<input name="name" required placeholder="Energy sector threats"></label><label>Search query<input name="query" required placeholder="energy ransomware"></label><label>Priority<select name="priority">${opt(['High','Medium','Low'],'Medium')}</select></label><button class="primary">Save watch</button></form></div><div class="feed">${items.map(w=>`<div class="card watch"><div><div class="badges">${badge(w.priority)}<span class="secondary">${w.matches} matching events</span></div><h3>${esc(w.name)}</h3><span class="secondary">${esc(w.query)}</span></div><div class="actions"><button data-run="${w.id}">Open matches</button><button class="ghost danger" data-delete="${w.id}">Remove</button></div></div>`).join('')||'<div class="empty">No saved watches yet.</div>'}</div>`;$('#watch-form').onsubmit=async e=>{e.preventDefault();try{await api('/api/watches',Object.fromEntries(new FormData(e.target)));await watches();}catch(e){failure(e)}};document.querySelectorAll('[data-run]').forEach(b=>b.onclick=()=>{query=items.find(w=>w.id===Number(b.dataset.run)).query;category='';status='';setView('feed')});document.querySelectorAll('[data-delete]').forEach(b=>b.onclick=async()=>{if(confirm('Remove this saved watch?'))try{await api('/api/watch/'+b.dataset.delete,{});await watches();}catch(e){failure(e)}});}
document.querySelectorAll('.nav').forEach(b=>b.onclick=()=>setView(b.dataset.view));$('#close-detail').onclick=()=>{$('#detail').close();detailId=null;};$('#refresh').onclick=async()=>{try{await api('/api/refresh',{});await loadStatus();notify(info.refresh.message);startPolling();}catch(e){failure(e)}};
function startPolling(){if(polling)return;polling=true;const timer=setInterval(async()=>{try{await loadStatus();if(!info.refresh.running){clearInterval(timer);polling=false;notify(info.refresh.message);await draw();}}catch(e){clearInterval(timer);polling=false;failure(e)}},1500);}
draw().then(()=>{if(info.refresh.running)startPolling()}).catch(failure);setInterval(async()=>{if(!polling)try{await loadStatus();if(info.refresh.running)startPolling()}catch(e){failure(e)}},15000);

// Presentation only: save the reader's choice without changing research data.
(function initTheme(){
 const button=document.getElementById('theme-toggle');
 let dim=false;try{dim=localStorage.getItem('signaldesk-theme')==='dim';}catch(_){}
 function apply(){document.documentElement.dataset.theme=dim?'dim':'light';button.setAttribute('aria-pressed',String(dim));button.setAttribute('aria-label',dim?'Switch to light theme':'Switch to dim theme');button.textContent=dim?'Light theme':'Dim theme';}
 button.addEventListener('click',()=>{dim=!dim;apply();try{localStorage.setItem('signaldesk-theme',dim?'dim':'light');}catch(_){}});apply();
})();
