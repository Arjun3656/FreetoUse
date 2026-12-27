(() => {
  "use strict";
  const API_BASE = (() => {
    const localHost = ["localhost", "127.0.0.1", "::1"].includes(window.location.hostname);
    if (window.location.protocol === "file:" || (localHost && window.location.port !== "8000")) {
      return "http://127.0.0.1:8000/api";
    }
    return "/api";
  })();
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const api = async (path, options = {}) => {
    let response;
    try {
      response = await fetch(`${API_BASE}${path}`, options);
    } catch (error) {
      throw new Error("Cannot reach Examify's local API. Start it with `python -m uvicorn backend.app:app --reload --host 127.0.0.1 --port 8000`, then refresh.");
    }
    if (!response.ok) {
      let detail = `Request failed (${response.status})`;
      try { detail = (await response.json()).detail || detail; } catch (_) { /* use HTTP status */ }
      if (response.status === 405) {
        detail = "The selected server rejected this API method. Start Examify's FastAPI backend and open http://127.0.0.1:8000 (or keep your local preview open while the backend runs).";
      }
      throw new Error(detail);
    }
    return response.status === 204 ? null : response.json();
  };
  const json = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const today = () => new Date().toISOString().slice(0, 10);
  const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const dateText = (date, time) => {
    const parsed = new Date(`${date}T${time || "12:00"}`);
    return Number.isNaN(parsed.getTime()) ? date : parsed.toLocaleString(undefined, { dateStyle: "medium", ...(time ? { timeStyle: "short" } : {}) });
  };
  const setStatus = (element, text, error = false) => { element.textContent = text; element.classList.toggle("error", error); };
  let state = { records: [], tests: [], files: [], reminders: [], focus: [] };
  const status = $("#globalStatus");
  function checkDueReminders() {
    if (!("Notification" in window) || Notification.permission !== "granted") return;
    const now = Date.now(), seen = JSON.parse(sessionStorage.getItem("examify-notified-reminders") || "[]");
    const due = state.reminders.filter(item => !item.completed && new Date(item.due_at).getTime() <= now && now - new Date(item.due_at).getTime() < 60000 && !seen.includes(item.id));
    due.forEach(item => { new Notification("Examify reminder", { body: item.title }); seen.push(item.id); });
    sessionStorage.setItem("examify-notified-reminders", JSON.stringify(seen));
  }

  function actionButton(label, action, id, danger = false) {
    return `<button type="button" class="${danger ? "danger-btn" : "small-btn"}" data-action="${action}" data-id="${id}">${label}</button>`;
  }
  function renderRecords() {
    const renderList = (kind, selector) => {
      const entries = state.records.filter((row) => row.kind === kind);
      $(selector).innerHTML = entries.length ? entries.map((row) => `<article class="data-item">
        <div><h4>${escapeHtml(row.name)}</h4><p>${escapeHtml(dateText(row.date,row.time))} ${row.timezone ? `· ${escapeHtml(row.timezone)}` : ""}</p>
        <p>${row.source_url ? `<a href="${escapeHtml(row.source_url)}" target="_blank" rel="noopener noreferrer">Source ↗</a>` : "No source URL saved"} · ${row.entered_by === "ai" ? "AI suggestion (reviewed)" : "Entered manually"}${row.verified_at ? ` · Verified ${escapeHtml(row.verified_at)}` : ""}</p>
        ${row.notes ? `<p>${escapeHtml(row.notes)}</p>` : ""}</div><div class="item-actions">${actionButton("Edit","edit-record",row.id)}${actionButton("Delete","delete-record",row.id,true)}</div></article>`).join("") : `<p class="empty-state">No saved ${kind === "exam" ? "exams" : "scholarships"} yet. Add one above; no sample dates are included.</p>`;
    };
    renderList("exam", "#examList"); renderList("scholarship", "#scholarshipList");
  }
  function renderTests() {
    $("#testList").innerHTML = state.tests.length ? state.tests.map((test) => `<article class="data-item">
      <div><h4>${escapeHtml(test.name)} <span class="tag-chip">${escapeHtml(test.subject || "Practice")}</span></h4>
      <p>${escapeHtml(test.date)} · ${test.attempted}/${test.total_questions} attempted · ${test.correct} correct · ${test.incorrect} incorrect · ${test.skipped} skipped</p>
      <p>${test.score === null ? "Score not entered" : `Score ${test.score}%`} · ${test.duration_minutes} min${test.notes ? ` · ${escapeHtml(test.notes)}` : ""}</p></div>
      <div class="item-actions">${actionButton("Edit","edit-test",test.id)}${actionButton("Delete","delete-test",test.id,true)}</div></article>`).join("") : '<p class="empty-state">No mock-test attempts saved yet.</p>';
    const select = $('select[name="mock_test_id"]');
    select.innerHTML = '<option value="">None</option>' + state.tests.map((t) => `<option value="${t.id}">${escapeHtml(t.name)}</option>`).join("");
  }
  function renderFiles() {
    $("#fileList").innerHTML = state.files.length ? state.files.map((file) => `<article class="data-item"><div><h4>${escapeHtml(file.name)}</h4><p>${file.kind === "url" ? "External link" : `${(file.size_bytes/1024/1024).toFixed(2)} MB`} · ${escapeHtml(file.mock_test_id ? (state.tests.find(t => t.id === file.mock_test_id)?.name || "Mock test") : "No linked test")}</p></div><div class="item-actions"><button type="button" class="small-btn" data-action="open-file" data-id="${file.id}">${file.kind === "url" ? "Open link" : "Download"}</button>${actionButton("Remove","delete-file",file.id,true)}</div></article>`).join("") : '<p class="empty-state">No attachments saved.</p>';
  }
  function renderReminders() {
    $("#reminderList").innerHTML = state.reminders.length ? state.reminders.map((item) => `<article class="data-item ${item.completed ? "completed" : ""}"><div><h4>${escapeHtml(item.title)} ${item.completed ? '<span class="tag-chip">Completed</span>' : ""}</h4><p>Due ${escapeHtml(dateText(item.due_at.slice(0,10), item.due_at.slice(11,16)))}${item.related_exam_name ? ` · ${escapeHtml(item.related_exam_name)}` : ""}</p></div><div class="item-actions">${item.completed ? "" : actionButton("Complete","complete-reminder",item.id)}${actionButton("Edit","edit-reminder",item.id)}${actionButton("Delete","delete-reminder",item.id,true)}</div></article>`).join("") : '<p class="empty-state">No reminders yet. Add one above.</p>';
    const select = $('select[name="related_exam_id"]');
    select.innerHTML = '<option value="">None</option>' + state.records.filter(r => r.kind === "exam").map((r) => `<option value="${r.id}">${escapeHtml(r.name)}</option>`).join("");
  }
  function renderDashboard(data) {
    $("#statExams").textContent = data.counts.upcoming_exams;
    $("#statScholarships").textContent = data.counts.open_scholarships;
    $("#statTests").textContent = data.counts.mock_tests;
    $("#statStreak").textContent = data.counts.study_streak_days;
    $("#statQuestions").textContent = data.counts.questions_attempted;
    $("#statFocus").textContent = data.counts.focus_minutes;
    $("#upcomingList").innerHTML = data.upcoming.length ? data.upcoming.map((r) => `<article class="data-item"><div><h4>${escapeHtml(r.name)} <span class="tag-chip">${r.kind === "exam" ? "Exam" : "Scholarship"}</span></h4><p>${escapeHtml(dateText(r.date,r.time))} · ${r.entered_by === "ai" ? "AI suggestion" : "Manual entry"}${r.source_url ? ` · <a href="${escapeHtml(r.source_url)}" target="_blank" rel="noopener noreferrer">Source ↗</a>` : ""}</p></div></article>`).join("") : '<p class="empty-state">No upcoming dates saved. Add verified dates in Exams &amp; scholarships.</p>';
    const items = [...data.activity.map(a => ({...a, category:"Study activity"})), ...data.reminders.map(r => ({date:r.due_at.slice(0,10),title:r.title,detail:r.related_exam_name || "Reminder",category:"Reminder"}))].sort((a,b) => b.date.localeCompare(a.date)).slice(0,8);
    $("#activityList").innerHTML = items.length ? items.map((item) => `<article class="data-item"><div><h4>${escapeHtml(item.title)} <span class="tag-chip">${escapeHtml(item.category || item.type.replace("_"," "))}</span></h4><p>${escapeHtml(item.date)} · ${escapeHtml(item.detail)}</p></div></article>`).join("") : '<p class="empty-state">No saved study activity or reminders yet.</p>';
    setStatus(status, "Dashboard loaded from your local database. No example figures are included.");
  }
  async function refresh() {
    setStatus(status, "Loading saved data…");
    try {
      const [dashboard, records, tests, files, reminders, focus] = await Promise.all([
        api("/dashboard"), api("/records"), api("/tests"), api("/files"), api("/reminders"), api("/focus")
      ]);
      state = { records, tests, files, reminders, focus };
      renderDashboard(dashboard); renderRecords(); renderTests(); renderFiles(); renderReminders(); checkDueReminders();
    } catch (error) {
      setStatus(status, `Could not load local data: ${error.message} Start the backend and refresh this page.`, true);
      ["#upcomingList","#activityList","#examList","#scholarshipList","#testList","#fileList","#reminderList"].forEach((selector) => $(selector).innerHTML = `<p class="empty-state">Could not load data: ${escapeHtml(error.message)}</p>`);
    }
  }

  const dateForm = $("#dateForm"), dateStatus = $("#dateFormStatus");
  dateForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(dateForm));
    const id = values.id; delete values.id;
    values.time ||= null; values.timezone ||= null; values.source_url ||= null; values.verified_at ||= null; values.notes ||= "";
    if (!values.entered_by) values.entered_by = "manual";
    try {
      await api(`/records${id ? `/${id}` : ""}`, json(id ? "PUT" : "POST", values));
      setStatus(dateStatus, "Date saved locally."); dateForm.reset(); delete dateForm.dataset.suggested; dateForm.elements.id.value = ""; dateForm.elements.kind.value = "exam"; $("#dateFormHeading").textContent = "Add a date"; $("#dateSuggestion").hidden = true; await refresh();
    } catch (error) { setStatus(dateStatus, error.message, true); }
  });
  $("#resetDateForm").addEventListener("click", () => { dateForm.reset(); dateForm.elements.id.value=""; $("#dateFormHeading").textContent="Add a date"; $("#dateSuggestion").hidden=true; setStatus(dateStatus,""); });

  $("#suggestDate").addEventListener("click", async () => {
    const name = dateForm.elements.name.value.trim();
    if (!name) { setStatus(dateStatus,"Enter an exam or scholarship name first.",true); dateForm.elements.name.focus(); return; }
    const button = $("#suggestDate"); button.disabled = true; setStatus(dateStatus,"Searching for current information…");
    try {
      const result = await api("/ai/suggest-date", json("POST",{message:`${dateForm.elements.kind.value}: ${name}`,mode:"ai"}));
      const box = $("#dateSuggestion"); const dateMatch = result.text.match(/(?:^|\n)\s*DATE\s*:\s*(20\d{2})-(0?[1-9]|1[0-2])-(0?[1-9]|[12]\d|3[01])\b/i);
      box.innerHTML = `<strong>Review this suggestion; it will not be saved automatically.</strong><p>${escapeHtml(result.text)}</p>${result.citations.map(c => `<p><a href="${escapeHtml(c.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(c.title)} ↗</a></p>`).join("")}${dateMatch ? '<button type="button" class="primary-btn small-btn" id="applySuggestion">Use suggested date</button>' : ""}`;
      box.hidden = false;
      if (dateMatch) $("#applySuggestion").addEventListener("click", () => {
        dateForm.elements.date.value = `${dateMatch[1]}-${dateMatch[2].padStart(2,"0")}-${dateMatch[3].padStart(2,"0")}`;
        dateForm.elements.entered_by.value = "ai";
        const source = result.citations.find(c => /^https?:/.test(c.url));
        if (source) dateForm.elements.source_url.value = source.url;
        dateForm.dataset.suggested = "true";
        setStatus(dateStatus,"Suggestion copied for review. Check the source, then choose Save date explicitly.");
      });
      setStatus(dateStatus, result.grounded ? "Suggestion returned with web citations; verify the official source." : "No citations returned. Treat this suggestion as unverified.", !result.grounded);
    } catch (error) { setStatus(dateStatus,error.message,true); }
    finally { button.disabled = false; }
  });
  dateForm.addEventListener("input", (event) => {
    if (event.target.name === "date" || event.target.name === "source_url") {
      if (dateForm.dataset.suggested === "true") { dateForm.elements.entered_by.value = "manual"; delete dateForm.dataset.suggested; }
    }
  });

  const testForm = $("#testForm");
  testForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(testForm)); const id = values.id; delete values.id;
    ["total_questions","attempted","correct","incorrect","skipped","duration_minutes"].forEach((key) => values[key] = Number(values[key]));
    values.score = values.score === "" ? null : Number(values.score);
    try {
      await api(`/tests${id ? `/${id}` : ""}`, json(id ? "PUT" : "POST", values));
      setStatus($("#testFormStatus"),"Mock-test attempt saved."); testForm.reset(); testForm.elements.id.value=""; $("#testFormHeading").textContent="Log a mock test"; await refresh();
    } catch (error) { setStatus($("#testFormStatus"),error.message,true); }
  });
  $("#resetTestForm").addEventListener("click", () => { testForm.reset(); testForm.elements.id.value=""; $("#testFormHeading").textContent="Log a mock test"; setStatus($("#testFormStatus"),""); });

  $("#fileForm").addEventListener("submit", async (event) => {
    event.preventDefault(); const form = event.currentTarget, file = form.elements.file.files[0], url = form.elements.url.value.trim();
    if (Boolean(file) === Boolean(url)) { setStatus($("#fileFormStatus"),"Choose exactly one file or external URL.",true); return; }
    const button = $('button[type="submit"]', form); button.disabled = true;
    try {
      let saved;
      if (file) {
        const body = new FormData(); body.append("file",file);
        if (form.elements.mock_test_id.value) body.append("mock_test_id",form.elements.mock_test_id.value);
        saved = await api("/files/upload",{method:"POST",body});
      } else {
        saved = await api("/files/url",json("POST",{url,mock_test_id:form.elements.mock_test_id.value ? Number(form.elements.mock_test_id.value) : null}));
      }
      setStatus($("#fileFormStatus"),"Attachment saved locally."); form.reset(); await refresh();
    } catch(error) { setStatus($("#fileFormStatus"),error.message,true); }
    finally { button.disabled=false; }
  });

  const reminderForm = $("#reminderForm");
  reminderForm.addEventListener("submit", async (event) => {
    event.preventDefault(); const values = Object.fromEntries(new FormData(reminderForm)); const id = values.id; delete values.id;
    values.related_exam_id = values.related_exam_id ? Number(values.related_exam_id) : null;
    values.due_at = new Date(values.due_at).toISOString();
    values.completed = state.reminders.find(r => String(r.id) === id)?.completed || false;
    try {
      await api(`/reminders${id ? `/${id}` : ""}`,json(id ? "PUT":"POST",values));
      setStatus($("#reminderFormStatus"),"Reminder saved."); reminderForm.reset(); reminderForm.elements.id.value=""; $("#reminderFormHeading").textContent="Create reminder"; await refresh();
    } catch(error) { setStatus($("#reminderFormStatus"),error.message,true); }
  });
  $("#resetReminderForm").addEventListener("click", () => { reminderForm.reset(); reminderForm.elements.id.value=""; $("#reminderFormHeading").textContent="Create reminder"; setStatus($("#reminderFormStatus"),""); });

  document.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-action]"); if (!button) return;
    const id = Number(button.dataset.id), action = button.dataset.action;
    try {
      if (action.startsWith("delete-") && !confirm("Delete this saved record? This cannot be undone.")) return;
      if (action === "edit-record") {
        const row = state.records.find(item => item.id === id); if (!row) return;
        Object.entries(row).forEach(([key,value]) => { if (dateForm.elements[key]) dateForm.elements[key].value = value ?? ""; });
        $("#dateFormHeading").textContent="Edit saved date"; $("#exams").scrollIntoView({behavior:"smooth"});
      } else if (action === "delete-record") await api(`/records/${id}`,{method:"DELETE"});
      else if (action === "edit-test") {
        const row=state.tests.find(item=>item.id===id); if(!row)return;
        Object.entries(row).forEach(([key,value])=>{if(testForm.elements[key])testForm.elements[key].value=value??"";});
        $("#testFormHeading").textContent="Edit mock-test attempt"; $("#progress").scrollIntoView({behavior:"smooth"});
      } else if (action === "delete-test") await api(`/tests/${id}`,{method:"DELETE"});
      else if (action === "delete-file") await api(`/files/${id}`,{method:"DELETE"});
      else if (action === "open-file") {
        window.open(`/api/files/${id}/open`,"_blank","noopener,noreferrer");
        return;
      } else if (action === "edit-reminder") {
        const row=state.reminders.find(item=>item.id===id); if(!row)return;
        reminderForm.elements.id.value=row.id; reminderForm.elements.title.value=row.title;
        reminderForm.elements.due_at.value=row.due_at.slice(0,16); reminderForm.elements.related_exam_id.value=row.related_exam_id||"";
        $("#reminderFormHeading").textContent="Edit reminder"; $("#reminders").scrollIntoView({behavior:"smooth"}); return;
      } else if (action === "complete-reminder") {
        const row=state.reminders.find(item=>item.id===id); if(!row)return;
        await api(`/reminders/${id}`,json("PUT",{title:row.title,due_at:row.due_at,related_exam_id:row.related_exam_id,completed:true}));
      }
      await refresh();
    } catch(error) { alert(`Action failed: ${error.message}`); }
  });

  $("#exportData").addEventListener("click", async () => {
    try {
      const data = await api("/backup"), blob = new Blob([JSON.stringify(data,null,2)],{type:"application/json"});
      const link=document.createElement("a"); link.href=URL.createObjectURL(blob); link.download=`examify-backup-${today()}.json`; link.click(); URL.revokeObjectURL(link.href);
      setStatus($("#dataStatus"),"Backup downloaded, including attached file contents.");
    } catch(error) { setStatus($("#dataStatus"),error.message,true); }
  });
  $("#importData").addEventListener("change", async (event) => {
    const file=event.target.files[0]; if(!file)return;
    if(!confirm("Importing replaces all current records and files. Continue?")){event.target.value="";return;}
    try { const result=await api("/backup",{method:"POST",headers:{"Content-Type":"application/json"},body:await file.text()}); setStatus($("#dataStatus"),`Backup imported: ${Object.values(result.imported).reduce((a,b)=>a+b,0)} records.`); await refresh(); }
    catch(error) { setStatus($("#dataStatus"),error.message,true); } finally { event.target.value=""; }
  });
  $("#deleteAllData").addEventListener("click", async () => {
    if(!confirm("Permanently delete all local records and uploaded files? This cannot be undone."))return;
    try { await api("/backup",{method:"DELETE"}); setStatus($("#dataStatus"),"All local records and files deleted."); await refresh(); }
    catch(error) { setStatus($("#dataStatus"),error.message,true); }
  });
  $("#enableNotifications").addEventListener("click", async () => {
    const target=$("#notificationStatus");
    if (!("Notification" in window)) { setStatus(target,"Notifications are not supported in this browser.",true); return; }
    try {
      const permission=await Notification.requestPermission();
      setStatus(target,permission==="granted"?"Notifications enabled while the dashboard is open. They are not delivered reliably when the app is closed.":`Notification permission: ${permission}.`);
      checkDueReminders();
    } catch(error) { setStatus(target,`Could not request notification permission: ${error.message}`,true); }
  });
  window.setInterval(checkDueReminders,30000);

  const timer = { running:false, finished:false, start:0, end:0, pausedMs:0, lastPause:0, interval:0, clientId:"", subject:"", notes:"" };
  const storageKey="examify-focus-timer-v1";
  function displayTimer(seconds) { $("#timerDisplay").textContent=`${String(Math.floor(seconds/60)).padStart(2,"0")}:${String(seconds%60).padStart(2,"0")}`; }
  function saveTimer() { sessionStorage.setItem(storageKey,JSON.stringify({...timer,interval:0})); }
  function tick() {
    const remaining=Math.max(0,Math.ceil((timer.end-Date.now())/1000)); displayTimer(remaining);
    if(remaining===0){clearInterval(timer.interval);timer.running=false;timer.finished=true;$("#focusPause").disabled=true;$("#focusResume").disabled=true;$("#focusFinish").disabled=false;setStatus($("#focusStatus"),"Timer finished. Choose Finish & save to record this session.");saveTimer();}
  }
  function updateTimerButtons(active, paused) { $("#focusStart").disabled=active;$("#focusPause").disabled=!active||paused||timer.finished;$("#focusResume").disabled=!active||!paused||timer.finished;$("#focusFinish").disabled=!active; }
  try {
    const stored=JSON.parse(sessionStorage.getItem(storageKey)||"null");
    if(stored?.clientId){Object.assign(timer,stored);$("#focusSubject").value=timer.subject||"";$("#focusNotes").value=timer.notes||"";if(timer.running){timer.end=Date.now()+Math.max(0,timer.end-Date.now());timer.interval=setInterval(tick,250);tick();}else displayTimer(Math.max(0,Math.ceil((timer.end-timer.lastPause)/1000)));if(timer.end<=Date.now()&&!timer.lastPause)timer.finished=true;updateTimerButtons(true,!timer.running);}
  } catch(_) { sessionStorage.removeItem(storageKey); }
  $("#focusStart").addEventListener("click", () => {
    const minutes=Number($("#focusMinutes").value);
    if(!Number.isInteger(minutes)||minutes<1||minutes>180){setStatus($("#focusStatus"),"Choose a duration between 1 and 180 minutes.",true);return;}
    timer.clientId=crypto.randomUUID();timer.start=Date.now();timer.end=timer.start+minutes*60000;timer.running=true;timer.finished=false;timer.pausedMs=0;timer.lastPause=0;timer.subject=$("#focusSubject").value.trim();timer.notes=$("#focusNotes").value.trim();
    updateTimerButtons(true,false);timer.interval=setInterval(tick,250);saveTimer();tick();setStatus($("#focusStatus"),"Focus session running. Finish & save records it.");
  });
  $("#focusPause").addEventListener("click", () => {timer.running=false;timer.lastPause=Date.now();clearInterval(timer.interval);updateTimerButtons(true,true);saveTimer();setStatus($("#focusStatus"),"Paused.");});
  $("#focusResume").addEventListener("click", () => {if(timer.finished)return;const paused=Date.now()-timer.lastPause;timer.end+=paused;timer.pausedMs+=paused;timer.lastPause=0;timer.running=true;updateTimerButtons(true,false);timer.interval=setInterval(tick,250);saveTimer();});
  $("#focusFinish").addEventListener("click", async () => {
    const now=Date.now(), elapsed=Math.max(1,Math.round((now-timer.start-timer.pausedMs-(timer.lastPause?now-timer.lastPause:0))/60000));
    const data={client_id:timer.clientId,started_at:new Date(timer.start).toISOString(),ended_at:new Date(now).toISOString(),duration_minutes:elapsed,activity_date:today(),subject:timer.subject,notes:timer.notes};
    try { await api("/focus",json("POST",data));clearInterval(timer.interval);sessionStorage.removeItem(storageKey);Object.assign(timer,{running:false,finished:false,start:0,end:0,pausedMs:0,lastPause:0,clientId:""});updateTimerButtons(false,false);displayTimer(Number($("#focusMinutes").value)*60);setStatus($("#focusStatus"),"Completed focus session saved.");await refresh(); }
    catch(error){setStatus($("#focusStatus"),error.message,true);}
  });
  $("#focusMinutes").addEventListener("change",()=>{if(!timer.clientId)displayTimer(Math.max(1,Number($("#focusMinutes").value))*60);});

  function appendMessage(text, role, citations=[]) {
    const windowEl=$("#chatMessages"); if(windowEl.querySelector(".empty-state"))windowEl.innerHTML="";
    const item=document.createElement("div");item.className=`chat-message ${role}`;item.textContent=text;windowEl.append(item);
    citations.forEach((citation)=>{const a=document.createElement("a");a.href=citation.url;a.target="_blank";a.rel="noopener noreferrer";a.textContent=`${citation.title} ↗`;const cite=document.createElement("div");cite.className="chat-message";cite.append(a);windowEl.append(cite);});
    windowEl.scrollTop=windowEl.scrollHeight;
  }
  $("#chatForm").addEventListener("submit", async (event) => {
    event.preventDefault();const input=$("#chatInput"),message=input.value.trim();if(!message)return;
    const mode=$("#chatMode").value;appendMessage(message,"user");input.value="";const send=$('button[type="submit"]',event.currentTarget);send.disabled=true;setStatus($("#chatStatus"),"Thinking…");
    try {
      const response=await api("/ai/chat",json("POST",{message,mode}));appendMessage(response.text,"assistant",response.citations);
      if(mode==="friendify"&&$("#voiceEnabled").checked){if("speechSynthesis" in window){speechSynthesis.cancel();speechSynthesis.speak(new SpeechSynthesisUtterance(response.text));}else setStatus($("#chatStatus"),"Voice output is not supported in this browser; the text answer is available above.",true);}
      setStatus($("#chatStatus"),response.grounded?"Answer includes web citations; check official sources for exam facts.":"Answer has no web citations and may be unverified.");
    } catch(error){appendMessage(error.message,"assistant");setStatus($("#chatStatus"),error.message,true);}
    finally{send.disabled=false;input.focus();}
  });

  const menuBtn=$("#menuBtn"),sidebar=$("#sidebar");
  menuBtn.addEventListener("click",()=>sidebar.classList.toggle("active"));
  $$(".menu a").forEach((link)=>link.addEventListener("click",()=>{ $$(".menu a").forEach(a=>a.classList.remove("active"));link.classList.add("active");sidebar.classList.remove("active");}));
  refresh();
})();
