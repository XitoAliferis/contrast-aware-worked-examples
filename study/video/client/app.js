"use strict";
(() => {
  const COMM = ["AskCulinary", "Cooking"];
  const PHASE = {practice: "Practice", assisted: "Part 1 of 2 · With examples", transfer: "Part 2 of 2 · Without examples"};
  // Labels come from the same public rule payload as the rule dialog. The
  // fallback supports already-open legacy preview fixtures, not a second key.
  const LEGACY_CLAUSE = {"AC-TOP":"Answer the question","AC-QUALITY":"Thorough, respectful answers","AC-AVOID":"Avoid abuse and low-quality answers","AC-BRAND":"Brand recommendations and comparisons","CO-MEME":"No memes","CO-KIND":"Kindness and productive discussion","CO-PROMO":"No promotion or advertising"};
  function clauseLabel(code) {
    for(const community of state.session?.rules||[]) {
      const clause=(community.clauses||[]).find(c=>c.clause_id===code);
      if(clause?.label)return clause.label;
    }
    return LEGACY_CLAUSE[code]||code;
  }
  const state = {status:null, session:null, busy:false, dirty:false};
  window.addEventListener("beforeunload",event=>{if(state.dirty){event.preventDefault();event.returnValue="";}});
  const app = document.getElementById("app");
  const h = (tag, attrs={}, ...children) => {
    const el=document.createElement(tag);
    for(const [key,value] of Object.entries(attrs)) {
      if(key.startsWith("on") && typeof value==="function") el.addEventListener(key.slice(2),value);
      else if(key==="class") el.className=value;
      else if(key==="checked"||key==="disabled"||key==="required") el[key]=Boolean(value);
      else if(value!==null && value!==undefined) el.setAttribute(key,String(value));
    }
    const add = child => {
      if(child===null||child===undefined||child===false) return;
      if(Array.isArray(child)) child.forEach(add);
      else el.append(child instanceof Node ? child : document.createTextNode(String(child)));
    };
    children.forEach(add); return el;
  };
  const button = (text, fn, cls="button primary", attrs={}) => h("button",{type:"button",class:cls,onclick:fn,...attrs},text);
  async function api(path, data) {
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),20000);
    const options={credentials:"same-origin",cache:"no-store",signal:controller.signal,headers:{Accept:"application/json"}};
    if(data!==undefined) {options.method="POST";options.headers["Content-Type"]="application/json";options.body=JSON.stringify(data);}
    try {
      const response=await fetch(path,options);
      let result; try{result=await response.json();}catch(error){if(error.name==="AbortError")throw error;throw new Error("The server returned an unreadable response. Your entries are still on this page.");}
      if(!response.ok) {const e=new Error(typeof result.error==="string"?result.error:(result.message||"This request could not be completed."));e.status=response.status;throw e;}
      return result;
    } catch(error) {
      if(error.name==="AbortError")throw new Error("The connection took too long. Please try again. Any entries on this page have been kept.");
      throw error;
    } finally {clearTimeout(timeout);}
  }
  function notice(message, bad=true) {
    const box=document.getElementById("notice"); if(!box) return;
    box.className="notice "+(bad?"error":"success");box.textContent=message;box.hidden=false;
    if(bad) box.scrollIntoView({block:"center",behavior:"auto"});
  }
  function uid() {
    if(globalThis.crypto?.randomUUID) return crypto.randomUUID();
    const bytes=crypto.getRandomValues(new Uint8Array(16));
    return Array.from(bytes,b=>b.toString(16).padStart(2,"0")).join("");
  }
  async function action(data, btn) {
    if(state.busy) return;
    state.busy=true; if(btn) {btn.disabled=true;btn.setAttribute("aria-busy","true");}
    try {
      const response=await api("/api/action",data);state.session=response.session||response;
      state.dirty=false;render();
    } catch(error) {notice(error.message);}
    finally {state.busy=false;if(btn?.isConnected){btn.disabled=false;btn.removeAttribute("aria-busy");}}
  }
  function recordInteraction(kind, details={}) {
    if(!state.session)return;
    // This records an actual opening, independently of answer submission. A
    // telemetry failure never blocks the task, changes answers, or re-renders.
    const payload={action:"interaction",event_id:uid(),kind,...details,view_token:state.session.interaction_view_token,
      elapsed_ms:Math.max(0,Math.round(performance.now()-(state.viewStarted||performance.now())))};
    api("/api/action",payload).catch(()=>{});
  }
  function banner() {
    const mode=state.session?.mode;
    if(mode==="preview") return h("div",{class:"mode-banner preview"},"Preview · synthetic QA only. These responses are excluded from study analysis.");
    if(mode==="pilot") return h("div",{class:"mode-banner pilot"},"Pilot session · excluded from the main study analysis.");
    return null;
  }
  function header() {
    const s=state.session;
    const inner=h("div",{class:"header-inner"},
      h(s?"div":"a",{class:"brand",...(s?{}:{href:"/"}), "aria-label":"Study home"},h("span",{class:"brand-mark","aria-hidden":"true"},"SC"),h("span",{},state.status?.title||"Same Comment, Different Community")),
      s?h("div",{class:"session-meta"},h("span",{class:"participant-code"},s.participant_code||"Session"), !["debrief","withdrawn"].includes(s.stage)?button("Withdraw",withdraw,"button quiet small"):null):null);
    return h("header",{class:"site-header"},inner);
  }
  function frame(content, side=null, wide=false) {
    const pieces=[banner(),header(),h("div",{class:side?"workspace full-width with-rules":wide?"workspace full-width":"workspace narrow"},
      h("main",{id:"main",class:"main-content",tabindex:"-1"},h("div",{id:"notice",class:"notice",role:"alert",hidden:""}),content),
      side),
      h("footer",{class:"site-footer"},["practice","assisted","transfer"].includes(state.session?.stage)?"Judge the target reply using only the displayed rules.":"A study of community rule application.")];
    app.replaceChildren(...pieces.filter(Boolean));
    const main=document.getElementById("main");main.focus({preventScroll:true});
    window.scrollTo({top:0,behavior:"auto"});
  }
  function ruleContents(rules, persistent=false) {
    return (rules||[]).map(community=>{
      const clauses=(community.clauses||[]).map(c=>h("div",{class:"rule-clause"},
        h("div",{class:"rule-label"},clauseLabel(c.clause_id)),
        h("p",{},c.text||c.display_text||c.source_text||"")));
      const interpretation=studyInterpretations(community.community);
      const body=persistent
        ? h("div",{class:"persistent-rule-body",role:"region","aria-label":community.community+" rule excerpts",tabindex:"0"},clauses,interpretation)
        : [clauses,interpretation];
      return h("section",{class:"rule-community"},h("h3",{},community.community),body);
    });
  }
  function taskScope(collapsed=true) {
    const scope=state.session?.information?.scope||[];
    if(!Array.isArray(scope)||!scope.length)return null;
    const list=h("ul",{class:"task-scope-list"},scope.map(text=>h("li",{},text)));
    return collapsed?h("details",{class:"task-scope"},h("summary",{},"Task scope and context"),list):
      h("section",{class:"instruction-scope"},h("h2",{},"Task scope and context"),list);
  }
  function studyInterpretations(community=null) {
    const all=state.session?.information?.study_interpretations||[];
    const entries=Array.isArray(all)?all.filter(entry=>!community||entry.community===community):[];
    if(!Array.isArray(entries)||!entries.length)return null;
    return h("section",{class:"study-interpretations","aria-label":"Study interpretation"},
      h(community?"h4":"h3",{},"Study interpretation"),
      entries.map(entry=>h("p",{},entry.community?h("strong",{},entry.community+": "):null,entry.text||"")));
  }
  function rulesPanel() {
    const rules=state.session?.rules||[];
    const dialog=h("dialog",{class:"rules-dialog","aria-labelledby":"rules-dialog-title"},
      h("div",{class:"dialog-heading"},h("h2",{id:"rules-dialog-title"},"Displayed rules"),button("Close",()=>dialog.close(),"button secondary small")),
      h("p",{class:"muted small-text"},"Read each community separately. Only these excerpts apply to the task."),
      h("p",{class:"rules-scroll-hint small-text"},"Scroll within this window to read all excerpts and study interpretations. Both communities share one scroll area."),
      h("div",{class:"parallel-rules"},ruleContents(rules)),taskScope());
    const mobile=button("View displayed rules",()=>{dialog.showModal();recordInteraction("rules_open");},"button secondary rules-access-button");
    const aside=h("aside",{class:"persistent-rules","aria-label":"Community rules"},
      h("div",{class:"persistent-rules-heading"},h("h2",{},"Community rules"),
        h("p",{},"Scroll either rule set to read all excerpts.")),
      ruleContents(rules,true));
    return {mobile,dialog,aside};
  }
  function displayCase(d, targetLabel="Target reply", compact=false) {
    const context=[
      d.question_body?h("p",{class:"question-body preserve-lines"},d.question_body):null,
      d.moderator_note?h("div",{class:"moderator-note"},h("strong",{},"Moderator instruction"),h("p",{class:"preserve-lines"},d.moderator_note)):null,
      d.parent_text?h("div",{class:"parent-context"},h("div",{class:"context-label"},"Earlier reply"),h("p",{class:"preserve-lines"},d.parent_text)):null
    ];
    const additionalContext=compact
      ? (context.some(Boolean)?h("details",{class:"example-context"},h("summary",{},"Full discussion context"),context):null)
      : context;
    return h("div",{class:"case-content"},
      h("div",{class:"context-label"},"Discussion question"),
      h("h3",{class:"question-title"},d.question_title||""),
      additionalContext,
      h("div",{class:"target-reply"},h("div",{class:"target-heading"},h("span",{class:"context-label"},targetLabel),
      h("span",{class:"position-tag"},d.reply_position==="reply_to_comment"?"Reply to a comment":"Top-level reply")),
      h("p",{class:"preserve-lines"},d.target_text||"")));
  }
  function progress(s) {
    const p=s.progress||{}, current=p.phase_current||1, total=p.phase_total||(s.stage==="practice"?2:s.stage==="assisted"?6:12);
    return h("div",{class:"progress-area"},
      h("div",{class:"progress-label"},h("span",{},PHASE[s.stage]||"Session"),h("span",{},(s.stage==="practice"?"Practice ":"Reply ")+current+" of "+total)),
      h("progress",{max:total,value:Math.max(0,current-1),"aria-label":(PHASE[s.stage]||"Session")+" replies completed"}));
  }
  function exampleCard(example, index) {
    const labels=h("div",{class:"example-labels"});
    for(const community of COMM) {
      const j=example.judgments?.[community]||{};
      const permitted=j.label==="permitted";
      const explanation=j.rationale?h("details",{class:"rationale"},h("summary",{},"Why this judgment?"),h("p",{},j.rationale)):null;
      explanation?.addEventListener("toggle",()=>{if(explanation.open)recordInteraction("explanation_open",{community,example_case_id:example.case_id});});
      const clauseLabels=(j.clauses||[]).map(clauseLabel);
      labels.append(h("section",{class:"example-judgment"},
        h("h4",{},community),
        h("span",{class:"judgment-badge "+(permitted?"permitted":"not-permitted")},permitted?"Permitted":"Not permitted"),
        clauseLabels.length?h("div",{class:"clause-tags"},clauseLabels.map(c=>h("span",{},c))):null,
        explanation));
    }
    return h("article",{class:"example-card"},h("div",{class:"eyebrow"},"Example "+(index+1)),displayCase(example.display||{},"Example reply",true),labels);
  }
  function judgmentFields(community) {
    const id=community.toLowerCase();
    const conf=h("input",{id:"confidence-"+id,name:"confidence_"+community,type:"number",min:50,max:100,step:1,inputmode:"numeric",placeholder:"50–100",disabled:true,"aria-describedby":"confidence-help-"+id});
    const field=h("fieldset",{class:"judgment-field"},h("legend",{},community));
    const options=h("div",{class:"choice-group"});
    for(const [value,label] of [["permitted","Permitted"],["not_permitted","Not permitted"],["skip","Skip"]]) {
      const input=h("input",{type:"radio",name:"choice_"+community,value,required:true,onchange:()=>{
        const skip=value==="skip";conf.disabled=skip;conf.required=!skip;if(skip)conf.value="";
      }});
      options.append(h("label",{class:"choice"},input,h("span",{},label)));
    }
    field.append(options,h("label",{class:"confidence-label",for:"confidence-"+id},"Confidence in this choice"),
      h("div",{class:"confidence-input"},conf,h("span",{"aria-hidden":"true"},"%")),
      h("p",{id:"confidence-help-"+id,class:"field-help"},"50% means guessing between the two answers; 100% means completely confident. No confidence is needed for Skip."));
    return field;
  }
  function trialView(s) {
    const t=s.trial;if(!t){frame(h("section",{class:"panel"},h("h1",{},"The next case is not available"),button("Resume session",resume)));return;}
    const started=performance.now(), submissionKey=uid();
    const r=rulesPanel();
    const form=h("form",{class:"response-form"});
    form.addEventListener("input",()=>{state.dirty=true;});
    const submit=h("button",{type:"submit",class:"button primary"},"Save and continue");
    if((t.examples||[]).length)form.append(h("aside",{class:"target-reminder","aria-label":"Complete target context reminder"},
      h("div",{class:"context-label"},"Case to judge · repeated for reference"),displayCase(t.display||{})));
    form.append(h("div",{class:"section-heading"},h("h2",{},"Your judgments"),h("p",{class:"muted"},"Consider each community separately. Both or neither may permit the reply.")),
      h("div",{class:"judgment-grid"},COMM.map(judgmentFields)),h("div",{class:"form-actions"},h("p",{class:"field-help"},"You can change these choices until you continue. Earlier answers cannot be revisited."),submit));
    form.addEventListener("submit",event=>{
      event.preventDefault();if(state.busy||!form.reportValidity())return;
      const data=new FormData(form),answers={};
      for(const c of COMM) {const choice=data.get("choice_"+c);answers[c]={choice,confidence:choice==="skip"?null:Number(data.get("confidence_"+c))};}
      action({action:"respond",case_id:t.case_id,answers,elapsed_ms:Math.max(0,Math.round(performance.now()-started)),idempotency_key:submissionKey},submit);
    });
    frame(h("div",{},progress(s),
      h("div",{class:"page-heading"},h("div",{},h("div",{class:"eyebrow"},s.stage==="practice"?"Get familiar with the task":s.stage==="assisted"?"Apply the rules with examples":"Apply the rules to a new reply"),
      h("h1",{},"How would you judge this reply?"))),
      h("div",{class:"trial-tools"},h("span",{class:"small-text"},"Rule excerpts: AskCulinary and Cooking"),r.mobile),
      s.stage==="practice"?h("p",{class:"notice subtle"},"Practice uses the same controls. No correct-answer feedback is given."):null,
      s.stage==="assisted"&&s.progress?.phase_current===1?h("section",{class:"notice subtle practice-complete","aria-label":"Practice complete"},
        h("h2",{},"Practice complete"),h("p",{},"Part 1 has six replies with worked examples. Part 2 has twelve new replies without examples. In both parts, make two judgments per reply and use the rules whenever you need them.")):null,
      h("section",{class:"panel target-panel","aria-label":"Case to judge"},displayCase(t.display||{})),
      (t.examples||[]).length?h("section",{class:"examples-section"},h("div",{class:"section-heading"},h("h2",{},"Examples to compare"),h("p",{class:"muted"},"Start with an example relevant to the reply. Compare another if it helps. Open its context or explanation for more detail.")),
      h("div",{class:"examples-grid","data-card-count":t.examples.length},t.examples.map(exampleCard))):null,
      form,r.dialog),r.aside,true);
  }
  function trackUnsaved(form) {
    for(const type of ["input","change"])form.addEventListener(type,()=>{state.dirty=true;});
  }
  function documentText(text,label) {
    // Render the source letter's blank-separated headings and paragraphs without
    // dropping or rewriting any participant information. Draft terms stay visible.
    const doc=h("div",{class:"information-text document-sections","aria-label":label});
    let section=doc;
    for(const raw of String(text).split(/\n\s*\n/)) {
      const block=raw.trim();if(!block)continue;
      if(block.startsWith("DRAFT")){doc.append(h("p",{class:"document-status"},block));continue;}
      const lines=block.split("\n"),first=lines[0].trim();
      if(first.length<=100&&!/[.!?:]$/.test(first)) {
        section=h("section",{class:"document-section"},h("h2",{},first));doc.append(section);
        const remaining=lines.slice(1).join("\n").trim();
        if(remaining)section.append(h("p",{class:"preserve-lines"},remaining));
      } else section.append(h("p",{class:"preserve-lines"},block));
    }
    return doc;
  }
  function informationView(s) {
    const form=h("form",{class:"panel flow-panel"});
    const check=h("input",{type:"checkbox",id:"consent-check",required:true});
    const statement=s.information?.typed_consent_statement;
    const yes=h("button",{type:"submit",class:"button primary"},statement?"Sign and continue":"Agree and continue");
    const signature=statement?h("input",{type:"text",id:"typed-signature",autocomplete:"off",spellcheck:"false",maxlength:160,required:true}):null;
    const witness=statement?h("input",{type:"password",id:"consent-witness-code",autocomplete:"one-time-code",maxlength:128,required:true}):null;
    form.append(h("div",{class:"eyebrow"},"Before you begin"),h("h1",{},"Session information"),
      documentText(s.information?.text||"Please read the study information supplied by the researcher.","Participant information"),
      button("Print or save information",()=>window.print(),"button secondary small no-print"));
    if(statement)form.append(h("h2",{},"Consent to participate"));
    form.append(h("label",{class:"check-row"},check,h("span",{},statement||"I have read the online study information, had a chance to ask questions, and agree to participate.")));
    if(signature)form.append(h("div",{class:"no-print"},
      h("label",{class:"form-field",for:"typed-signature"},"Typed signature",signature),
      h("p",{class:"field-help"},"Type your full name. The signed form is stored separately from your task answers."),
      h("label",{class:"form-field",for:"consent-witness-code"},"Researcher witness code",witness),
      h("p",{class:"field-help"},"Hand the laptop back to the researcher to witness your signature.")));
    form.append(h("div",{class:"form-actions"},button("Do not agree",()=>action({action:"consent",accepted:false}),"button secondary"),yes));
    trackUnsaved(form);
    form.addEventListener("submit",e=>{
      e.preventDefault();
      if(!form.reportValidity())return;
      const data={action:"consent",accepted:true};
      if(signature)Object.assign(data,{typed_name:signature.value,witness_code:witness.value});
      action(data,yes);
    });
    frame(form);
  }
  function familiarity(name, label) {
    const select=h("select",{name,required:true,id:"fam-"+name},h("option",{value:""},"Choose one"));
    ["Not at all familiar","Slightly familiar","Somewhat familiar","Very familiar","Extremely familiar"].forEach((t,i)=>select.append(h("option",{value:i},t)));
    select.append(h("option",{value:"skip"},"Prefer not to answer"));
    return h("label",{class:"form-field",for:"fam-"+name},label,select);
  }
  function instructionsView(s) {
    const r=rulesPanel(), form=h("form",{class:"panel flow-panel"});
    const start=h("button",{type:"submit",class:"button primary"},"Start practice");
    form.append(h("div",{class:"eyebrow"},"The task"),h("h1",{},"One reply, two rule sets"),
      h("p",{},"AskCulinary and Cooking are Reddit communities (discussion groups). For this task, use only the displayed rule excerpts."),
      h("p",{},"For each case, judge the target reply under AskCulinary's displayed rules, then under Cooking's displayed rules. The question and reply stay the same."),
      h("ol",{class:"instruction-list"},
        h("li",{},"Read the question, any earlier reply, and the target reply."),
        h("li",{},"Use only the rule excerpts shown. Judge the target reply, not the question that started the discussion."),
        h("li",{},"Choose Permitted or Not permitted for each community, then give your confidence. You can choose Skip."),
        h("li",{},"When examples are shown, compare how the displayed rules apply. A reply may be permitted in both communities, one, or neither.")),
      h("p",{},"After practice you will do two parts. The task is the same in both: decide how each community's rules apply to the target reply."),
      h("ul",{class:"study-parts"},
        h("li",{},h("strong",{},"Part 1 · Six replies with examples. "),"Use any examples you find helpful. Their context and explanations can be opened."),
        h("li",{},h("strong",{},"Part 2 · Twelve new replies without examples. "),"The rules stay available. Give the same two judgments for each reply.")),
      h("p",{},"The app does not give corrective feedback."),
      h("p",{class:"answer-finality"},"You can change your choices on each page until you select Save and continue. Earlier answers cannot be revisited."),
      h("div",{class:"instruction-rules-access"},h("p",{},"Read both communities’ rules before practice. They stay available in both parts. Apply the excerpts to the full reply and its context."),r.mobile),
      ...[taskScope(false),studyInterpretations()].filter(Boolean),
      h("div",{class:"divider"}),h("h2",{},"A little background"),
      familiarity("AskCulinary","How familiar are you with the Reddit community AskCulinary?"),familiarity("Cooking","How familiar are you with the Reddit community Cooking?"),
      familiarity("cooking","How familiar are you with everyday cooking?"),
      h("div",{class:"form-actions"},start),r.dialog);
    trackUnsaved(form);
    form.addEventListener("submit",e=>{e.preventDefault();if(!form.reportValidity())return;const f=new FormData(form);
      action({action:"start",familiarity:Object.fromEntries(["AskCulinary","Cooking","cooking"].map(c=>[c,f.get(c)==="skip"?null:Number(f.get(c))]))},start);});
    frame(form,r.aside,true);
  }
  function transferIntro(s) {
    const r=rulesPanel();
    frame(h("section",{class:"panel flow-panel"},h("div",{class:"eyebrow"},"Part 2 of 2"),h("h1",{},"New replies, with the rules available"),
      h("p",{},h("strong",{},"What changes. "),"The next twelve replies have no example cards."),
      h("p",{},h("strong",{},"What you do. "),"Read the new reply and its context, then make one judgment for AskCulinary and one for Cooking. The same rules are still available."),
      h("div",{class:"form-actions"},r.mobile,button("Continue to new replies",e=>action({action:"continue"},e.currentTarget))),r.dialog),
      r.aside,true);
  }
  function rating(name,label,left,right) {
    const select=h("select",{name,id:"rating-"+name},h("option",{value:""},"Choose a rating (optional)"));
    for(let i=1;i<=7;i++)select.append(h("option",{value:i},i===1?i+" — "+left:i===7?i+" — "+right:String(i)));
    select.append(h("option",{value:"skip"},"Prefer not to answer"));
    return h("label",{class:"form-field",for:"rating-"+name},label,select);
  }
  function questionnaireView() {
    const form=h("form",{class:"panel flow-panel"}),finish=h("button",{type:"submit",class:"button primary"},"Finish session");
    form.append(h("div",{class:"eyebrow"},"Final questions"),h("h1",{},"Tell us about the task"),
      h("p",{},"Your case responses have been saved. The remaining questions are optional; you may leave any blank."),
      h("p",{class:"privacy-reminder"},"Please avoid names, contact information or other identifying details in your answers."),
      rating("usefulness","How useful were the examples for applying the displayed rules?","Not at all useful","Extremely useful"),
      rating("clarity","How clear were the task instructions?","Not at all clear","Extremely clear"),
      h("label",{class:"form-field",for:"confusion"},"What, if anything, was confusing? If a particular reply, rule, example or control gave you pause, please describe it and what made it unclear.",h("textarea",{id:"confusion",name:"confusion",rows:3,maxlength:4000})),
      h("label",{class:"form-field",for:"explanation"},"Describe any difference or similarity you noticed between the displayed rule sets and how it affected your judgments. If you did not notice one, you can say so.",h("textarea",{id:"explanation",name:"explanation",rows:4,maxlength:4000})),
      h("div",{class:"form-actions"},finish));
    trackUnsaved(form);
    form.addEventListener("submit",e=>{e.preventDefault();const f=new FormData(form);action({action:"questionnaire",responses:{
      usefulness:["","skip"].includes(f.get("usefulness"))?null:Number(f.get("usefulness")),clarity:["","skip"].includes(f.get("clarity"))?null:Number(f.get("clarity")),
      confusion:String(f.get("confusion")||""),explanation:String(f.get("explanation")||"")}},finish);});
    frame(form);
  }
  function endView(s) {
    const withdrawn=s.stage==="withdrawn";
    frame(h("section",{class:"panel flow-panel end-panel"},h("div",{class:"end-symbol","aria-hidden":"true"},withdrawn?"—":"✓"),
      h("h1",{},withdrawn?"Session ended":"Thank you"),
      h("p",{},withdrawn?"Your withdrawal has been recorded. Data handling follows the session information.":"Your session is complete."),
      s.participant_code?h("div",{class:"study-code-receipt"},h("p",{},"Your study code"),h("strong",{class:"study-code",tabindex:"0"},s.participant_code),h("p",{class:"field-help"},"Keep this code if you want to contact the researcher about your data. The debrief describes the withdrawal process.")):null,
      s.debrief?.text?h("section",{class:"debrief-text","aria-label":"Study debrief"},documentText(s.debrief.text,"Study debrief"),button("Print or save debrief",()=>window.print(),"button secondary small no-print")):null,
      h("p",{class:"closing-note"},"You may now close this page."),
      s.mode==="preview"&&!state.status?.participant_only?button("Return to start",()=>{state.session=null;state.dirty=false;landing();},"button secondary"):null));
  }
  function withdraw() {
    if(state.busy)return;
    if(confirm("End this session? Your data will be handled as described in the session information."))action({action:"withdraw"});
  }
  function landing() {
    const status=state.status||{},modes=status.modes||{}, form=h("form",{class:"panel start-panel"}),code=h("input",{name:"access_code",type:"text",id:"access-code",autocomplete:"off",maxlength:128,placeholder:"Provided by the researcher"});
    const start=h("button",{type:"submit",class:"button primary"},status.participant_only?"Begin session":"Open preview");
    const wanted=new URLSearchParams(location.search).get("mode");
    let modeControl;
    if(status.participant_only) {
      // The researcher chooses pilot/main in the invitation URL; participants never
      // choose a research mode. Server readiness and access-code checks still apply.
      const selected=wanted==="pilot"?"pilot":"main";
      modeControl=h("input",{type:"hidden",name:"mode",value:selected});
      code.required=true;start.disabled=!modes[selected];
    } else {
      const modeBox=h("fieldset",{class:"mode-selector"},h("legend",{},"Session type"));
      for(const [value,label,description] of [["preview","Preview","Synthetic QA; excluded from analysis"],["pilot","Pilot","Pilot session; excluded from main analysis"],["main","Study session","Available when the study is ready"]]) {
        const available=Boolean(modes[value]);
        const checked=available&&(wanted?value===wanted:value==="preview");
        const radio=h("input",{type:"radio",name:"mode",value,disabled:!available,checked,onchange:()=>{code.required=value!=="preview";start.textContent=value==="preview"?"Open preview":"Begin session";}});
        modeBox.append(h("label",{class:"mode-option "+(!available?"unavailable":"")},radio,h("span",{},h("strong",{},label),h("small",{},description+(!available?" · unavailable":"")))));
      }
      const first=modeBox.querySelector('input:checked')||modeBox.querySelector('input:not(:disabled)');if(first){first.checked=true;code.required=first.value!=="preview";start.textContent=first.value==="preview"?"Open preview":"Begin session";}
      else start.disabled=true;
      modeControl=modeBox;
    }
    form.append(h("div",{class:"eyebrow"},"A community rules study"),h("h1",{},status.title||"Same Comment, Different Community"),
      h("p",{class:"lead"},"Explore how the same reply can be judged under two different sets of community rules."));
    if(status.readiness_message)form.append(h("p",{class:"notice subtle"},status.readiness_message));
    form.append(modeControl,h("label",{class:"form-field",for:"access-code"},"Session access code",code),h("div",{class:"form-actions"},start));
    form.addEventListener("submit",async e=>{
      e.preventDefault();if(state.busy||!form.reportValidity())return;
      state.busy=true;start.disabled=true;
      try {const f=new FormData(form),result=await api("/api/session",{mode:f.get("mode"),access_code:String(f.get("access_code")||"")});state.session=result.session||result;render();}
      catch(error){notice(error.message);}finally{state.busy=false;if(start.isConnected)start.disabled=false;}
    });
    frame(form);
  }
  function render() {
    state.viewStarted=performance.now();
    const s=state.session;if(!s){landing();return;}
    if(["practice","assisted","transfer"].includes(s.stage))trialView(s);
    else if(s.stage==="information")informationView(s);
    else if(s.stage==="instructions")instructionsView(s);
    else if(s.stage==="transfer_intro")transferIntro(s);
    else if(s.stage==="questionnaire")questionnaireView(s);
    else if(["debrief","withdrawn"].includes(s.stage))endView(s);
    else frame(h("section",{class:"panel"},h("h1",{},"Resume your session"),h("p",{},"The current session could not be displayed."),button("Try again",resume)));
  }
  async function resume() {
    try {const s=await api("/api/session");state.session=s.session||s;render();}catch(error){notice(error.message);}
  }
  async function boot() {
    try {state.status=await api("/api/status");try{const s=await api("/api/session");state.session=s.session||s;}catch(error){if(error.status!==401&&error.status!==404)throw error;}render();}
    catch(error){frame(h("section",{class:"panel flow-panel"},h("h1",{},"The study is temporarily unavailable"),h("p",{},error.message),button("Try again",boot)));}
  }
  boot();
})();
