"""Private, versioned study state. Target keys never enter participant payloads."""
from pathlib import Path
from contextlib import contextmanager
import copy, datetime, hashlib, hmac, json, os, random, re, secrets
ROOT = Path(__file__).resolve().parents[1]
COMMUNITIES = ("AskCulinary", "Cooking")
LABELS = ("permitted", "not_permitted")
FLAG_LABELS = {
    "core_completed":"CORE training completed",
    "course_procedures_confirmed":"Required course study procedures confirmed",
    "consent_materials_confirmed":"Participant information and consent materials approved",
    "rules_reviewed":"Displayed rules and interpretation conventions personally reviewed",
    "protocol_reviewed":"Protocol, allocation, scoring and missing-data choices reviewed",
    "data_use_reviewed":"Participant-visible source use and provenance reviewed",
    "apparatus_reviewed":"Actual selected cards and manipulation reviewed",
    "pilot_completed":"Human pilot completed and required changes resolved",
}
SIGNED_CONSENT_STATEMENT = (
    "I have read this information, had a chance to ask questions, and agree to participate voluntarily. "
    "I understand I can stop without penalty. Typing my name records my consent today."
)

def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()
def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
def apparatus_digest():
    """Identity of the executable study interface and scoring implementation."""
    names=("completion/engine.py","completion/server.py","completion/analysis.py","completion/brand_analysis.py","completion/deliverables.py",
           "completion/export_analysis.py","completion/allocation_audit.py","completion/descriptives.py","completion/pilot_diagnostics.py",
           "completion/static/index.html","completion/static/app.js",
           "completion/static/admin.html","completion/static/admin.js","completion/static/style.css",
           "completion/materials/participant_debrief.txt","completion/materials/project_documents/project_config.json")
    return digest({name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in names})

def utc_datetime(value,field="timestamp"):
    """Parse an aware instant and normalize it to UTC; naive dates are unsafe."""
    if not isinstance(value,str):
        raise ValueError(field+" must be a timezone-aware timestamp")
    try: parsed=datetime.datetime.fromisoformat(value.replace("Z","+00:00"))
    except ValueError as error:raise ValueError(field+" must be an ISO timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(field+" must include its timezone")
    return parsed.astimezone(datetime.timezone.utc)


CLAUSE_LABELS={"AC-TOP":"Answer the question","AC-QUALITY":"Thorough, respectful answers",
       "AC-AVOID":"Avoid abuse and low-quality answers","AC-BRAND":"Brand recommendations and comparisons",
       "CO-MEME":"No memes","CO-KIND":"Kindness and productive discussion",
       "CO-PROMO":"No promotion or advertising"}

def main_allocated_count(state):
    all_blocks=state.get("allocation_blocks",{})
    if not isinstance(all_blocks,dict):raise ValueError("Main allocation history requires review")
    blocks=all_blocks.get("main",[])
    if not isinstance(blocks,list):raise ValueError("Main allocation history requires review")
    total=0
    for block in blocks:
        if not isinstance(block,dict) or not isinstance(block.get("allocated"),list):
            raise ValueError("Main allocation history requires review")
        total+=len(block["allocated"])
    return total


def collection_window_proposal(bundle,apparatus_sha256,material_sha256,payload,at=None):
    """Validate a prospective proposal; accepting it requires a locked state write."""
    if not isinstance(payload,dict):raise ValueError("Collection window must be an object")
    reviewer=payload.get("reviewer")
    if not isinstance(reviewer,str) or not reviewer.strip() or len(reviewer.strip())>64:
        raise ValueError("Provide a researcher name or code")
    if payload.get("confirmed_before_main") is not True:
        raise ValueError("Confirm that these dates are specified prospectively before main allocation")
    notes=payload.get("notes","")
    if not isinstance(notes,str) or len(notes)>1000:raise ValueError("Collection notes must be at most 1000 characters")
    accepted=utc_datetime(at or now(),"accepted_utc")
    close=utc_datetime(payload.get("allocation_close_utc"),"allocation_close_utc")
    cutoff=utc_datetime(payload.get("measured_completion_cutoff_utc"),"measured_completion_cutoff_utc")
    if not accepted<close<cutoff:
        raise ValueError("Require acceptance now < allocation close < measured completion cutoff")
    return {"schema":"collection-window/1",
            "allocation_close_utc":close.isoformat(),
            "measured_completion_cutoff_utc":cutoff.isoformat(),
            "reviewer":reviewer.strip(),"accepted_utc":accepted.isoformat(),
            "confirmed_before_main":True,"notes":notes,
            "release_id":bundle["release_id"],
            "release_semantic_sha256":bundle["manifest"]["semantic_sha256"],
            "rules_sha256":digest(bundle["rules"]),
            "apparatus_sha256":apparatus_sha256,"material_sha256":material_sha256}


def semantic_case(c):
    return {k:v for k,v in c.items() if k!="history"}
def validate_bundle(bundle):
    content={"cases":[semantic_case(bundle["cases"][cid]) for cid in sorted(bundle["cases"])],
             "packet":bundle["rules"],"settings":bundle["settings"],
             "card_sets":bundle["card_sets"],"practice_ids":bundle["practice_ids"],
             "groups":bundle["groups"],"participant_case_ids":bundle["participant_case_ids"]}
    if digest(content)!=bundle["manifest"]["semantic_sha256"]:
        raise ValueError("Release content does not match its semantic hash")
    if bundle["release_id"]!="study-"+bundle["manifest"]["semantic_sha256"][:16]:
        raise ValueError("Release identifier mismatch")
    groups=bundle["groups"]; bank=set(groups["bank"])
    expected_groups={p:sorted(cid for cid,c in bundle["cases"].items() if c["partition"]==p)
                     for p in ("bank","assisted","transfer","dev","dev_reserve","reserve")}
    if groups!=expected_groups: raise ValueError("Group membership does not match the case partitions")
    if len(bundle["practice_ids"])!=2 or len(set(bundle["practice_ids"]))!=2 or not set(bundle["practice_ids"])<=set(groups["dev_reserve"]):
        raise ValueError("Invalid practice set")
    expected_visible=sorted(set(groups["bank"]+groups["assisted"]+groups["transfer"]+bundle["practice_ids"]))
    if bundle["participant_case_ids"]!=expected_visible: raise ValueError("Visible case list mismatch")
    if len(groups["assisted"])!=6 or len(groups["transfer"])!=12:
        raise ValueError("Unexpected target count")
    settings=bundle["settings"]
    if settings.get("transfer_ordering") not in (None,"no_three_same_reply_type_v1"):
        raise ValueError("Unrecognized transfer ordering policy")
    method=settings.get("selection_method")
    k=settings["k"]
    mixed=method in ("ask_label_mixed_v1","ask_label_mixed_ad_anchors_v1")
    if not ((method is None and k==4) or (mixed and k==3)):
        raise ValueError("Unrecognized selection method/card count")
    coverage=method=="ask_label_mixed_ad_anchors_v1"
    if coverage and (settings.get("min_ads_per_block")!=2 or settings["max_uses_per_block"]!=1):
        raise ValueError("Unrecognized advertising coverage settings")
    for condition in ("baseline","contrast_aware"):
        sets=bundle["card_sets"][condition]
        if set(sets)!=set(groups["assisted"]): raise ValueError("Missing target card sets")
        uses={}
        for target,cards in sets.items():
            if len(cards)!=k or len(set(cards))!=k or not set(cards)<=bank:
                raise ValueError(f"Invalid {k}-card set")
            if mixed and {bundle["cases"][cid]["judgments"]["AskCulinary"]["label"] for cid in cards} != set(LABELS):
                raise ValueError("Mixed-verdict set must contain both AskCulinary labels")
            target_case=bundle["cases"][target]
            for cid in cards:
                c=bundle["cases"][cid]; uses[cid]=uses.get(cid,0)+1
                if c["family_id"]==target_case["family_id"]:
                    raise ValueError("Card/target family overlap")
            if sum(bundle["cases"][cid]["contrast"] for cid in cards)>bundle["settings"]["max_contrast"]:
                raise ValueError("Contrast cap violated")
        if max(uses.values(),default=0)>settings["max_uses_per_block"]:
            raise ValueError("Reuse cap violated")
        if coverage and sum(bundle["cases"][cid].get("reply_type")=="branded_advertisement" for cid in uses)<settings["min_ads_per_block"]:
            raise ValueError("Branded ad coverage minimum violated")
    for cid in bundle["participant_case_ids"]:
        if bundle["cases"][cid]["provenance"].get("display_clearance")=="pending_data_use_decision":
            raise ValueError("Pending visible source clearance")
    return True

def trial_orders(bundle, seed):
    """Replay the shared assisted and transfer orders from a saved seed."""
    rng=random.Random(seed)
    orders={phase:list(bundle["groups"][phase]) for phase in ("assisted","transfer")}
    for sequence in orders.values():
        rng.shuffle(sequence)
    if bundle["settings"].get("transfer_ordering") == "no_three_same_reply_type_v1":
        transfer=orders["transfer"]
        for _ in range(128):
            types=[bundle["cases"][cid]["reply_type"] for cid in transfer]
            if not any(a == b == c for a,b,c in zip(types,types[1:],types[2:])):
                break
            rng.shuffle(transfer)
        else:
            raise ValueError("Could not generate a varied transfer order")
    return orders


def manipulation_check(bundle):
    gains=[]
    for target in bundle["groups"]["assisted"]:
        counts=[sum(bool(bundle["cases"][cid]["contrast"]) for cid in bundle["card_sets"][condition][target])
                for condition in ("baseline","contrast_aware")]
        gains.append(counts[1]-counts[0])
    return bool(gains) and any(g>0 for g in gains) and all(g>=0 for g in gains)

def carry_reviews(previous_state,bundle):
    """Carry only personally accepted judgments for byte-equivalent semantics.
    
    Readiness flags, assignment and participant records are never inherited.
    Missing legacy provenance requires a fresh review.
    """
    if not isinstance(previous_state,dict): return {}
    records=previous_state.get("reviews",{})
    if not isinstance(records,dict): return {}
    rules_sha=digest(bundle["rules"]); result={}
    for cid in bundle["participant_case_ids"]:
        r=records.get(cid)
        if not isinstance(r,dict) or r.get("status")!="accepted" or r.get("personally_reviewed") is not True:
            continue
        reviewer=r.get("reviewer")
        if not isinstance(reviewer,str) or not reviewer.strip() or not isinstance(r.get("utc"),str):
            continue
        c=bundle["cases"][cid]
        own=r.get("own_labels",{})
        if not isinstance(own,dict) or set(own)!=set(COMMUNITIES):
            continue
        if any(own.get(name)!=c["judgments"][name]["label"] for name in COMMUNITIES):
            continue
        if r.get("case_sha256")!=digest(semantic_case(c)) or r.get("rules_sha256")!=rules_sha:
            continue
        copied=copy.deepcopy(r)
        copied["carried_from_release"]=previous_state.get("release_id")
        result[cid]=copied
    return result

class StudyError(Exception):
    def __init__(self,message,status=400):
        super().__init__(message); self.status=status

class Study:
    current_apparatus = staticmethod(apparatus_digest)

    def __init__(self,bundle_path=None,state_dir=None):
        pointer=json.loads((ROOT/"completion/current_release.json").read_text()) if bundle_path is None else None
        self.bundle_path=Path(bundle_path or pointer["bundle_path"])
        self.bundle=json.loads(self.bundle_path.read_text())
        validate_bundle(self.bundle)
        self.release_id=self.bundle["release_id"]
        self.apparatus_sha256=self.current_apparatus()
        self.allow_review_carry=state_dir is None
        self.state_dir=Path(state_dir or ROOT/"private/completion_state"/self.release_id)
        store=self.state_dir.resolve()
        historical_store=(ROOT.parent.parent/"windows-control"/"app"/"private"/
                          "completion_state"/self.release_id).resolve()
        if not (store.is_relative_to((ROOT/"private").resolve()) or store==historical_store):
            raise ValueError("Use this deployment’s private directory or the existing Windows study store")
        self.state_dir.mkdir(parents=True,exist_ok=True); os.chmod(self.state_dir,0o700)
        self.state_path=self.state_dir/"state.json"; self.lock_path=self.state_dir/".lock"
        self.materials_path=ROOT/"completion/materials/participant_information.txt"
        self.admin_password_path=self.state_dir/"admin_password.txt"
        self.access_code_path=self.state_dir/"participant_access_code.txt"
        self.witness_code_path=self.state_dir/"witness_access_code.txt"
        paths=(self.admin_password_path,self.access_code_path)
        if self.in_person_signature_config():
            paths+= (self.witness_code_path,)
        for path in paths:
            try:
                fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            except FileExistsError:
                continue
            with os.fdopen(fd,"w") as f: f.write(secrets.token_urlsafe(24)+"\n")
        with self.transaction() as state:
            pass

    def in_person_signature_config(self):
        if self.materials_path.resolve() != (ROOT/"completion/materials/participant_information.txt").resolve():
            return None
        path=ROOT/"completion/materials/project_documents/project_config.json"
        try:
            config=json.loads(path.read_text())
        except (OSError, ValueError):
            return None
        if config.get("delivery_mode")=="in_person" and config.get("in_person_consent_method")=="typed_with_witness":
            return config
        return None

    def save_witnessed_consent(self, session, payload, config, material_sha, apparatus_sha):
        signature=payload.get("typed_name")
        if not isinstance(signature,str) or not signature.strip() or len(signature)>160 or not signature.strip().isprintable():
            raise StudyError("Type your full name to sign the consent form.")
        code=payload.get("witness_code")
        if not isinstance(code,str) or not hmac.compare_digest(code.strip().encode(),self.witness_code_path.read_bytes().strip()):
            raise StudyError("The researcher must enter the correct witness code before the task begins.",403)
        folder=(ROOT/"private/human_study/signed_consent"
                if self.allow_review_carry else self.state_dir/"signed_consent")
        folder.mkdir(mode=0o700,parents=True,exist_ok=True)
        if folder.is_symlink() or not folder.is_dir() or folder.stat().st_mode & 0o077:
            raise StudyError("The private consent folder is unavailable. Please ask the researcher.",503)
        session_id=session["session_id"]
        if not re.fullmatch(r"[0-9a-f]{32}",session_id):
            raise StudyError("Invalid consent record identifier.",409)
        path=folder/(session_id+".json")
        record={
            "schema":"witnessed-typed-consent/1",
            "participant_code":session["participant_code"],
            "participant_typed_signature":signature.strip(),
            "witness":config["researcher"],
            "witness_method":"private researcher witness code",
            "statement":SIGNED_CONSENT_STATEMENT,
            "information_text":self.information(),
            "information_sha256":material_sha,
            "apparatus_sha256":apparatus_sha,
            "release_id":self.release_id,
            "mode":session["mode"],
        }
        if path.exists():
            saved=json.loads(path.read_text())
            if any(saved.get(k)!=v for k,v in record.items()):
                raise StudyError("A signed record already exists for this session. Please ask the researcher.",409)
            return saved["signed_utc"]

        stamp=now()
        record["signed_utc"]=stamp
        # The state lock serializes submissions; a committed signature can be
        # reused if a later session-state write fails.
        tmp=path.with_suffix(".tmp")
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600)
        try:
            with os.fdopen(fd,"w") as file:
                json.dump(record,file,ensure_ascii=False,indent=2)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            os.replace(tmp,path)
        finally:
            tmp.unlink(missing_ok=True)
        return stamp

    def _inherited_reviews(self):
        if not self.allow_review_carry: return {}
        # Only production sibling states are considered, never QA directories.
        # A later hold supersedes an earlier acceptance for the same case.
        candidates=[]
        parent=ROOT/"private/completion_state"
        for path in parent.glob("study-*/state.json"):
            if path==self.state_path: continue
            try: previous=json.loads(path.read_text())
            except (OSError,ValueError): continue
            if not isinstance(previous,dict) or not isinstance(previous.get("reviews"),dict): continue
            for cid,record in previous["reviews"].items():
                if isinstance(record,dict):
                    candidates.append((str(record.get("utc","")),cid,record,previous.get("release_id")))
        inherited={}; seen=set()
        for _,cid,record,release in sorted(candidates,key=lambda x:(x[0],str(x[3])),reverse=True):
            if cid in seen: continue
            seen.add(cid)
            inherited.update(carry_reviews({"release_id":release,"reviews":{cid:record}},self.bundle))
        return inherited

    @contextmanager
    def transaction(self,write=True):
        import fcntl
        with self.lock_path.open("a+") as lock:
            os.chmod(self.lock_path,0o600); fcntl.flock(lock,fcntl.LOCK_EX)
            if self.state_path.exists(): state=json.loads(self.state_path.read_text())
            else:
                state={"schema":"study-state/1","release_id":self.release_id,
                       "created_utc":now(),"flags":{k:False for k in FLAG_LABELS},
                       "reviews":{},"sessions":{},"allocation_blocks":{},"audit":[]}
                state["reviews"]=self._inherited_reviews()
                if state["reviews"]:
                    state["audit"].append({"utc":now(),"event":"unchanged_reviews_carried","case_ids":sorted(state["reviews"])})
                state["flags"]["core_completed"]=True
                state["audit"].append({"utc":now(),"event":"user_status_confirmation",
                    "note":"User confirmed CORE completed; study procedures pending, 15 November 2026."})
            if state["release_id"]!=self.release_id: raise ValueError("State/release mismatch")
            try:
                yield state
            except Exception:
                raise
            else:
                if write:
                    tmp=self.state_path.with_suffix(".tmp")
                    with tmp.open("w") as f: json.dump(state,f,ensure_ascii=False,indent=2)
                    os.chmod(tmp,0o600); os.replace(tmp,self.state_path)
            finally:
                fcntl.flock(lock,fcntl.LOCK_UN)

    def information(self):
        return self.materials_path.read_text() if self.materials_path.exists() else "DRAFT participant information unavailable."
    def debrief_information(self):
        path=ROOT/"completion/materials/participant_debrief.txt"
        return path.read_text() if path.exists() else "Please contact xaliferi@uwaterloo.ca with any study questions."

    def unresolved_information_terms(self):
        # Isolated fixtures replace materials_path; live participant content always
        # requires the actual configuration, in addition to source-bound reviews.
        canonical=ROOT/"completion/materials/participant_information.txt"
        if self.materials_path.resolve()!=canonical.resolve(): return []
        try:
            config=json.loads((ROOT/"completion/materials/project_documents/project_config.json").read_text())
        except (OSError,ValueError): return ["project_configuration_unavailable"]
        fields=("course_procedure_reference","course_coverage_statement","retention_details",
                "withdrawal_deadline_and_process","compensation_details")
        missing=[field for field in fields if not isinstance(config.get(field),str) or not config[field].strip()]
        if config.get("information_confirmed") is not True: missing.append("information_confirmed")
        if config.get("delivery_mode")=="remote":
            missing.extend(field for field in ("meeting_platform","participant_task_url")
                           if not isinstance(config.get(field),str) or not config[field].strip())
        elif config.get("delivery_mode")!="in_person": missing.append("delivery_mode")
        return missing

    def collection_window_status(self,state,at=None,material_sha256=None):
        """Read-only effective window; never infers researcher acceptance."""
        stamp=utc_datetime(at or now())
        material_sha256=material_sha256 or hashlib.sha256(self.information().encode()).hexdigest()
        record=state.get("collection_window")
        result={"configured":False,"identities_current":False,"allocation_open":False,
                "measured_completion_open":False,"immutable":False,
                "allocation_close_utc":None,"measured_completion_cutoff_utc":None,
                "accepted_utc":None,"reviewer":None,"window_sha256":None,"reasons":[]}
        try:result["immutable"]=main_allocated_count(state)>0
        except (ValueError,AttributeError):
            result["reasons"].append("allocation_history_requires_review")
            return result
        if not isinstance(record,dict):
            result["reasons"].append("prospective_collection_window_missing")
            return result
        try:
            close=utc_datetime(record.get("allocation_close_utc"),"allocation_close_utc")
            cutoff=utc_datetime(record.get("measured_completion_cutoff_utc"),"measured_completion_cutoff_utc")
            accepted=utc_datetime(record.get("accepted_utc"),"accepted_utc")
            if (record.get("schema")!="collection-window/1"
                    or record.get("confirmed_before_main") is not True
                    or not isinstance(record.get("reviewer"),str) or not record["reviewer"].strip()
                    or not accepted<close<cutoff or accepted>stamp):
                raise ValueError("Invalid prospective collection record")
        except (ValueError,TypeError,KeyError):
            result["reasons"].append("collection_window_record_requires_review")
            return result
        result.update(configured=True,allocation_close_utc=close.isoformat(),
                      measured_completion_cutoff_utc=cutoff.isoformat(),
                      accepted_utc=accepted.isoformat(),reviewer=record["reviewer"],
                      window_sha256=digest(record))
        expected={"release_id":self.release_id,
                  "release_semantic_sha256":self.bundle["manifest"]["semantic_sha256"],
                  "rules_sha256":digest(self.bundle["rules"]),
                  "apparatus_sha256":self.apparatus_sha256,"material_sha256":material_sha256}
        result["identities_current"]=all(record.get(k)==v for k,v in expected.items())
        if not result["identities_current"]:
            transition=state.get("browser_delivery_transition")
            if isinstance(transition,dict):
                original=transition.get("from")
                updated=transition.get("to")
                result["identities_current"]=(
                    transition.get("schema")=="browser-delivery-transition/1"
                    and transition.get("original_window_sha256")==result["window_sha256"]
                    and all(record.get(key)==expected[key] for key in
                            ("release_id","release_semantic_sha256","rules_sha256"))
                    and original=={key:record.get(key) for key in
                                   ("apparatus_sha256","material_sha256")}
                    and updated=={key:expected[key] for key in
                                  ("apparatus_sha256","material_sha256")}
                )
        if not result["identities_current"]:
            result["reasons"].append("collection_window_source_identities_changed")
            return result
        result["allocation_open"]=stamp<close
        result["measured_completion_open"]=stamp<cutoff
        if not result["allocation_open"]:result["reasons"].append("allocation_deadline_reached")
        if not result["measured_completion_open"]:result["reasons"].append("measured_completion_cutoff_reached")
        return result

    def admin_collection_window(self,payload):
        """Record a real prospective decision; immutable after any main slot."""
        with self.transaction() as state:
            if main_allocated_count(state)>0:
                raise StudyError("Collection dates are immutable after a main allocation, including a withdrawn assignment.",409)
            if self.current_apparatus()!=self.apparatus_sha256:
                raise StudyError("Interface files changed. Restart before recording collection dates.",409)
            try:
                record=collection_window_proposal(self.bundle,self.apparatus_sha256,
                    hashlib.sha256(self.information().encode()).hexdigest(),payload,at=now())
            except ValueError as error:raise StudyError(str(error)) from error
            state["collection_window"]=record
            state["audit"].append({"event":"prospective_collection_window_recorded",
                                   "window":copy.deepcopy(record),"utc":record["accepted_utc"]})
            return {"collection_window":copy.deepcopy(record),"readiness":self.readiness(state)}

    def readiness(self,state,at=None):
        pending=[cid for cid in self.bundle["participant_case_ids"]
                 if state["reviews"].get(cid,{}).get("status")!="accepted"]
        flags=dict(state["flags"])
        text=self.information()
        material_sha=hashlib.sha256(text.encode()).hexdigest()
        current_build=self.current_apparatus()==self.apparatus_sha256
        if state.get("apparatus_review_sha256")!=self.apparatus_sha256:
            flags["apparatus_reviewed"]=False
        if state.get("consent_review_sha256")!=material_sha:
            flags["consent_materials_confirmed"]=False
        if state.get("pilot_apparatus_sha256")!=self.apparatus_sha256 or state.get("pilot_material_sha256")!=material_sha:
            flags["pilot_completed"]=False
        if state.get("synthetic_test_fixture") is not True:
            decision = state.get("pilot_decision") or {}
            if (decision.get("release_id"), decision.get("apparatus_sha256"), decision.get("material_sha256")) != (
                    self.release_id, self.apparatus_sha256, material_sha):
                flags["pilot_completed"] = False
        placeholders=bool(re.search(r"\{\{[^}]+\}\}|\bDRAFT\b",text))
        pilot_required=("core_completed","course_procedures_confirmed","consent_materials_confirmed",
                        "rules_reviewed","protocol_reviewed","data_use_reviewed","apparatus_reviewed")
        unresolved_terms=self.unresolved_information_terms()
        pilot=all(flags.get(k,False) for k in pilot_required) and not placeholders and not unresolved_terms and current_build and not pending
        manipulation_supported=manipulation_check(self.bundle)
        window=self.collection_window_status(state,at=at,material_sha256=material_sha)
        main_governance=(pilot and flags.get("pilot_completed",False) and not pending
                         and manipulation_supported and window["configured"] and window["identities_current"])
        main=main_governance and window["allocation_open"]
        return {"checks":dict(flags),"pending_cases":len(pending),"pending_case_ids":pending,
                "main_ready":bool(main),"main_governance_ready":bool(main_governance),"pilot_ready":bool(pilot),
                "consent_has_placeholders":placeholders,"unresolved_information_terms":unresolved_terms,"manipulation_check_supported":manipulation_supported,
                "release_integrity_verified":True,"running_build_current":current_build,
                "apparatus_sha256":self.apparatus_sha256,"material_sha256":material_sha,
                "collection_window":window,
                "medium_or_high_cases":len(self.bundle["manifest"].get("medium_or_high_ids",[]))}
    def status(self):
        with self.transaction(False) as state:
            ready=self.readiness(state)
            return {"title":self.bundle["title"],"release":{"id":self.release_id,"version":self.bundle["version"]},
                    "modes":{"preview":True,"pilot":ready["pilot_ready"],"main":ready["main_ready"]},
                    "readiness_message":"Development preview is available. Human study sessions open only after the required researcher checks."}
    def admin_authenticate(self,password):
        return isinstance(password,str) and hmac.compare_digest(password.strip(),self.admin_password_path.read_text().strip())

    def create_session(self,mode="preview",access_code=""):
        if mode not in ("preview","pilot","main"): raise StudyError("Unknown session mode")
        with self.transaction() as state:
            ready=self.readiness(state)
            if mode!="preview":
                if not hmac.compare_digest(str(access_code).strip(),self.access_code_path.read_text().strip()):
                    raise StudyError("Please use the access code supplied by the researcher.",403)
                if not ready[mode+"_ready"]:
                    raise StudyError("This study mode is not open. Please ask the researcher.",403)
            sid=secrets.token_hex(16); token=secrets.token_urlsafe(32)
            prefix={"preview":"PREVIEW","pilot":"PILOT","main":"P"}[mode]
            code=prefix+"-"+secrets.token_hex(3).upper()
            ordering_seed=secrets.randbits(64)
            orders=trial_orders(self.bundle,ordering_seed)
            s={"session_id":sid,"participant_code":code,"mode":mode,"status":"active","stage":"information",
               "release_id":self.release_id,"release_version":self.bundle["version"],
               "apparatus_sha256":self.apparatus_sha256,
               "material_sha256":hashlib.sha256(self.information().encode()).hexdigest(),
               "condition":None,"assignment":None,"created_utc":now(),"responses":[],
               "questionnaire":{},"familiarity":{},"orders":orders,"ordering_seed":ordering_seed,
               "practice_ids":list(self.bundle["practice_ids"]),
               "phase_index":0,"seen_submissions":{},"auth_hash":hashlib.sha256(token.encode()).hexdigest(),
               "is_research_data":mode=="main"}
            state["sessions"][sid]=s
            return sid,token,self.public_session(s)

    def get_session_record(self,state,sid,token):
        s=state["sessions"].get(sid)
        if not s or not isinstance(token,str) or not hmac.compare_digest(s["auth_hash"],hashlib.sha256(token.encode()).hexdigest()):
            raise StudyError("Session not found. Start a new preview or ask the researcher to help.",401)
        return s
    def get_session(self,sid,token):
        with self.transaction(False) as state:
            return self.public_session(self.get_session_record(state,sid,token))

    def _allocate(self,state,s):
        mode=s["mode"]
        assigned_at=now()
        if mode=="main" and not self.readiness(state,at=assigned_at)["main_ready"]:
            raise StudyError("New main assignments are closed or require current researcher checks. No assignment was consumed.",409)
        blocks=state["allocation_blocks"].setdefault(mode,[])
        used=sum(len(b["allocated"]) for b in blocks)
        if mode=="main" and used>=16:
            raise StudyError("The planned recruitment slots are filled. Please ask the researcher.",409)
        if not blocks or len(blocks[-1]["allocated"])==8:
            seed=secrets.randbits(64)
            conditions=["baseline"]*4+["contrast_aware"]*4
            random.Random(seed).shuffle(conditions)
            blocks.append({"block_id":len(blocks)+1,"block_size":8,"seed":seed,"conditions":conditions,"allocated":[]})
        block=blocks[-1]; slot=len(block["allocated"])
        assignment={"block_id":block["block_id"],"slot":slot,"block_size":8,"condition":block["conditions"][slot]}
        block["allocated"].append({"session_id":s["session_id"],"participant_code":s["participant_code"],"slot":slot})
        s["assignment"]=assignment; s["condition"]=assignment["condition"]; s["assigned_utc"]=assigned_at
        if mode=="main":s["collection_window_sha256"]=digest(state["collection_window"])
    def participant_judgment(self,case,community):
        judgment=copy.deepcopy(case["judgments"][community])
        text=judgment["rationale"]
        # The complete reply is shown directly above; remove draft quotation
        # fragments without truncating the actual substantive explanation.
        text=re.sub(r'The wording [“"][^”"]*[”"] ', 'This reply ',text)
        prose={"AC-TOP":"the top-level answer requirement",
               "AC-QUALITY":"the requirement for thorough, respectful answers",
               "AC-AVOID":"the rule against abuse and low-quality answers",
               "AC-BRAND":"the rule against brand recommendations and comparisons",
               "CO-MEME":"the rule against memes",
               "CO-KIND":"the kindness and productive-discussion rule",
               "CO-PROMO":"the rule against promotion and advertising"}
        for code in sorted(prose,key=len,reverse=True): text=text.replace(code,prose[code])
        if text: text=text[0].upper()+text[1:]
        text=text.replace("under the proposed convention","under the displayed study interpretation")
        text=text.replace("Under the proposed convention","Under the displayed study interpretation")
        return {"label":judgment["label"],"clauses":judgment["clauses"],
                "clause_labels":[CLAUSE_LABELS.get(code,code) for code in judgment["clauses"]],"rationale":text}

    def _trial(self,s):
        phase=s["stage"]
        if phase not in ("practice","assisted","transfer"): return None
        ids=s["practice_ids"] if phase=="practice" else s["orders"][phase]
        cid=ids[s["phase_index"]]
        case=self.bundle["cases"][cid]
        result={"case_id":cid,"phase":phase,"display":copy.deepcopy(case["display"]),"examples":[]}
        if phase=="assisted":
            ids=self.bundle["card_sets"][s["condition"]][cid]
            for example_id in ids:
                c=self.bundle["cases"][example_id]
                result["examples"].append({
                    "case_id":example_id,"display":copy.deepcopy(c["display"]),
                    "judgments":{community:self.participant_judgment(c,community) for community in COMMUNITIES}})
        return result
    def public_session(self,s):
        phase=s["stage"]; i=s.get("phase_index",0)
        ptotal={"practice":len(s["practice_ids"]),"assisted":6,"transfer":12}.get(phase,0)
        current=0
        if phase=="assisted": current=i+1
        elif phase=="transfer": current=6+i+1
        elif phase in ("questionnaire","debrief"): current=18
        rules=[{"community":community,"clauses":[{"clause_id":cl["clause_id"],"label":CLAUSE_LABELS.get(cl["clause_id"],cl["clause_id"]),"text":cl["display_text"]}
                for cl in self.bundle["rules"]["communities"][community]["clauses"]]} for community in COMMUNITIES]
        signed_statement=SIGNED_CONSENT_STATEMENT if (phase=="information" and s["mode"]!="preview"
                                                      and self.in_person_signature_config()) else None
        return {"mode":s["mode"],"participant_code":s["participant_code"],"stage":phase,
                "release":{"id":self.release_id,"version":self.bundle["version"]},
                "rules":rules,"information":{"text":self.information(),
                    "typed_consent_statement":signed_statement,
                    "scope":self.bundle["rules"]["task_definition"]["scope_conventions"],
                    "study_interpretations":copy.deepcopy(self.bundle["rules"]["task_definition"].get("study_interpretations",[]))},
                "progress":{"current":current,"total":18,"phase_current":i+1 if ptotal else 0,"phase_total":ptotal},
                "trial":self._trial(s),"interaction_view_token":self.interaction_view_token(s),
                **({"debrief":{"text":self.debrief_information()}} if phase in ("debrief","withdrawn") else {})}

    def _withdraw_record(self,state,session,source,reviewer=None,reason=None):
        if session["status"]=="withdrawn":
            return False
        session.update(status="withdrawn",stage="withdrawn",withdrawn_utc=now(),responses=[],
                       questionnaire={},familiarity={},seen_submissions={},interaction_events=[],
                       seen_interaction_events={},data_withdrawn=True)
        event={"utc":now(),"event":"withdrawn","session_id":session["session_id"],"source":source}
        if reviewer is not None: event["reviewer"]=reviewer
        if reason is not None: event["reason"]=reason
        state["audit"].append(event)
        return True

    def admin_withdraw(self,payload):
        code=payload.get("participant_code","")
        reviewer=payload.get("reviewer","")
        reason=payload.get("reason","")
        if not isinstance(code,str) or not re.fullmatch(r"(?:P|PILOT|PREVIEW)-[0-9A-F]{6}",code.strip().upper()):
            raise StudyError("Provide the exact coded participant identifier.")
        if not isinstance(reviewer,str) or not reviewer.strip() or len(reviewer.strip())>64 or payload.get("request_confirmed") is not True:
            raise StudyError("A researcher code and confirmation of the genuine withdrawal request are required.")
        if not isinstance(reason,str) or not reason.strip() or len(reason)>1000:
            raise StudyError("Record a short coded reason without identifying participant details.")
        code=code.strip().upper()
        with self.transaction() as state:
            matches=[s for s in state["sessions"].values() if s.get("participant_code")==code]
            if len(matches)!=1: raise StudyError("Expected exactly one matching coded participant.",404 if not matches else 409)
            session=matches[0]
            changed=self._withdraw_record(state,session,"verified_researcher_request",reviewer.strip(),reason.strip())
            return {"participant_code":code,"release_id":self.release_id,"status":"withdrawn",
                    "purged_now":changed,"already_withdrawn":not changed,
                    "canonical_task_data_removed":not session["responses"] and not session["questionnaire"] and not session["familiarity"],
                    "coded_assignment_retained":session.get("assignment") is not None,
                    "followup":"Process any previously exported copies/backups under the approved consent and retention procedure."}

    def assert_current_session_consent(self,session):
        material=hashlib.sha256(self.information().encode()).hexdigest()
        apparatus=self.current_apparatus()
        if (session.get("consent_accepted") is not True
                or session.get("consent_material_sha256")!=material
                or session.get("consent_apparatus_sha256")!=apparatus
                or apparatus!=self.apparatus_sha256):
            raise StudyError("The study information or interface changed. Please ask the researcher before continuing. Your saved answers remain; withdrawal is still available.",409)

    def interaction_view_token(self,session):
        trial=self._trial(session)
        phase=session["stage"];cid=trial["case_id"] if trial else "none"
        message=phase+"."+cid
        signature=hmac.new(session["auth_hash"].encode(),
                           (session["apparatus_sha256"]+"."+message).encode(),hashlib.sha256).hexdigest()
        return message+"."+signature

    def record_interaction(self,session,payload):
        if not session.get("consent_accepted"): raise StudyError("Interaction is unavailable before consent.",409)
        allowed={"action","event_id","kind","community","example_case_id","elapsed_ms","view_token"}
        if set(payload)-allowed: raise StudyError("Invalid interaction fields.")
        event_id=payload.get("event_id")
        if not isinstance(event_id,str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}",event_id):
            raise StudyError("Invalid interaction identifier.")
        supplied=payload.get("view_token",self.interaction_view_token(session))
        if not isinstance(supplied,str) or len(supplied)>200: raise StudyError("Invalid interaction view.")
        parts=supplied.split(".")
        if len(parts)!=3: raise StudyError("Invalid interaction view.")
        phase,cid,signature=parts
        expected=hmac.new(session["auth_hash"].encode(),
                          (session["apparatus_sha256"]+"."+phase+"."+cid).encode(),hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature,expected): raise StudyError("Interaction view is not authentic.",409)
        if phase not in ("instructions","practice","assisted","transfer"):
            raise StudyError("Interaction is unavailable at this stage.",409)
        trial=self._trial(session)
        current=phase==session["stage"] and cid==(trial["case_id"] if trial else "none")
        prior=any(response.get("phase")==phase and response.get("case_id")==cid for response in session["responses"])
        if not current and not prior and not (phase=="instructions" and cid=="none"):
            raise StudyError("Interaction view was not visited.",409)
        kind=payload.get("kind");community=payload.get("community")
        if community not in (None,)+COMMUNITIES: raise StudyError("Invalid interaction community.")
        elapsed=payload.get("elapsed_ms")
        if elapsed is not None and (isinstance(elapsed,bool) or not isinstance(elapsed,(int,float)) or not 0<=elapsed<=86400000):
            raise StudyError("Invalid interaction elapsed time.")
        example_id=payload.get("example_case_id")
        if kind=="rules_open":
            if example_id is not None: raise StudyError("Rule event cannot identify an example.")
        elif kind=="explanation_open":
            if phase!="assisted": raise StudyError("Explanations are unavailable.",409)
            shown=self.bundle["card_sets"].get(session.get("condition"),{}).get(cid,[])
            if example_id not in shown: raise StudyError("Example is not displayed.",409)
        else: raise StudyError("Invalid interaction kind.")
        # Signature includes the displayed view, so a retry cannot silently move
        # an event to the next trial if a Save request reaches the server first.
        signature=digest({"view":supplied,**{key:payload.get(key) for key in ("kind","community","example_case_id","elapsed_ms")}})
        seen=session.setdefault("seen_interaction_events",{})
        if event_id in seen:
            if seen[event_id]!=signature: raise StudyError("Interaction identifier conflicts.",409)
            return {"ok":True,"recorded":False,"duplicate":True}
        self.assert_current_session_consent(session)
        events=session.setdefault("interaction_events",[])
        if len(events)>=1000: return {"ok":True,"recorded":False,"duplicate":False}
        events.append({"event_id":event_id,"kind":kind,"community":community,
                       "example_case_id":example_id,"phase":phase,
                       "case_id":None if cid=="none" else cid,
                       "client_elapsed_ms":elapsed,"recorded_utc":now()})
        seen[event_id]=signature
        return {"ok":True,"recorded":True,"duplicate":False}

    def action(self,sid,token,payload):
        if not isinstance(payload,dict): raise StudyError("Invalid request")
        action=payload.get("action")
        with self.transaction() as state:
            s=self.get_session_record(state,sid,token)
            if action=="withdraw":
                self._withdraw_record(state,s,"participant_interface")
                return self.public_session(s)
            if s["status"]=="withdrawn": raise StudyError("This session was withdrawn.",409)
            if action=="interaction": return self.record_interaction(s,payload)
            if action=="consent":
                if s["stage"]!="information": raise StudyError("Consent has already been recorded.",409)
                if payload.get("accepted") is not True:
                    s.update(stage="withdrawn",status="withdrawn",consent_accepted=False)
                else:
                    current_material=hashlib.sha256(self.information().encode()).hexdigest()
                    current_apparatus=self.current_apparatus()
                    if (s.get("material_sha256")!=current_material
                            or s.get("apparatus_sha256")!=current_apparatus
                            or current_apparatus!=self.apparatus_sha256):
                        raise StudyError("The study information or interface changed. Please ask the researcher to start a fresh session before agreeing.",409)
                    signature_config=self.in_person_signature_config() if s["mode"]!="preview" else None
                    consent_time=(self.save_witnessed_consent(s,payload,signature_config,current_material,current_apparatus)
                                  if signature_config else now())
                    s.update(stage="instructions",consent_accepted=True,consent_utc=consent_time,
                             consent_material_sha256=current_material,
                             consent_apparatus_sha256=current_apparatus)
            elif action=="start":
                if s["stage"]!="instructions": raise StudyError("Session is not ready to start.",409)
                self.assert_current_session_consent(s)
                fam=payload.get("familiarity")
                fields=("AskCulinary","Cooking","cooking")
                if not isinstance(fam,dict) or set(fam)!=set(fields):
                    raise StudyError("Provide each familiarity response or explicitly prefer not to answer.")
                for community in fields:
                    value=fam[community]
                    if value is not None and (isinstance(value,bool) or not isinstance(value,int) or value not in range(5)):
                        raise StudyError("Familiarity values must be between 0 and 4, or prefer not to answer.")
                s["familiarity"]={k:fam[k] for k in fields}
                s.update(stage="practice",phase_index=0,trial_started_utc=now())
            elif action=="respond":
                key=payload.get("idempotency_key","")
                if not isinstance(key,str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}",key):
                    raise StudyError("Missing submission identifier.")
                answers=payload.get("answers")
                if not isinstance(answers,dict) or set(answers)!=set(COMMUNITIES):
                    raise StudyError("Give a response or Skip for both communities.")
                normalized={}
                for community in COMMUNITIES:
                    answer=answers[community]
                    if not isinstance(answer,dict): raise StudyError("Invalid response.")
                    choice=answer.get("choice"); confidence=answer.get("confidence")
                    if choice not in LABELS+("skip",): raise StudyError("Choose permitted, not permitted, or Skip.")
                    if choice=="skip":
                        if confidence is not None: raise StudyError("Skip has no confidence value.")
                    elif isinstance(confidence,bool) or not isinstance(confidence,int) or not 50<=confidence<=100:
                        raise StudyError("Confidence must be an integer from 50 to 100.")
                    normalized[community]={"choice":choice,"confidence":confidence}
                submission_hash=digest({"case_id":payload.get("case_id"),"answers":normalized})
                if key in s["seen_submissions"]:
                    if s["seen_submissions"][key]!=submission_hash: raise StudyError("Submission identifier was reused with different answers.",409)
                    return self.public_session(s)
                self.assert_current_session_consent(s)
                trial=self._trial(s)
                if not trial or trial["case_id"]!=payload.get("case_id"):
                    raise StudyError("That case is no longer current. Reload the saved session.",409)
                accepted_at=now()
                if s["mode"]=="main" and trial["phase"] in ("assisted","transfer"):
                    ready=self.readiness(state,at=accepted_at)
                    if not ready["main_governance_ready"] or not ready["collection_window"]["measured_completion_open"]:
                        raise StudyError("Measured collection is closed or requires current researcher checks. Earlier responses remain saved; withdrawal remains available.",409)
                elapsed=payload.get("elapsed_ms")
                if isinstance(elapsed,bool) or not isinstance(elapsed,(int,float)) or not 0<=elapsed<=86400000:
                    raise StudyError("Invalid response duration.")
                start=datetime.datetime.fromisoformat(s["trial_started_utc"])
                server_elapsed=max(0,int((datetime.datetime.now(datetime.timezone.utc)-start).total_seconds()*1000))
                s["responses"].append({"phase":trial["phase"],"case_id":trial["case_id"],
                    "answers":normalized,"elapsed_ms":int(elapsed),"server_elapsed_ms":server_elapsed,
                    "shown_card_ids":[c["case_id"] for c in trial["examples"]],
                    "recorded_utc":accepted_at,"idempotency_key":key})
                s["seen_submissions"][key]=submission_hash
                s["phase_index"]+=1
                phase=s["stage"]
                if phase=="practice" and s["phase_index"]>=len(s["practice_ids"]):
                    self._allocate(state,s); s.update(stage="assisted",phase_index=0)
                elif phase=="assisted" and s["phase_index"]>=6:
                    s.update(stage="transfer_intro",phase_index=0)
                elif phase=="transfer" and s["phase_index"]>=12:
                    s.update(stage="questionnaire",status="complete",transfer_completed_utc=accepted_at,completed_utc=accepted_at,phase_index=0)
                s["trial_started_utc"]=now()
            elif action=="continue":
                if s["stage"]!="transfer_intro": raise StudyError("No phase transition is pending.",409)
                self.assert_current_session_consent(s)
                s.update(stage="transfer",phase_index=0,trial_started_utc=now())
            elif action=="questionnaire":
                if s["stage"]!="questionnaire": raise StudyError("Questionnaire is not current.",409)
                self.assert_current_session_consent(s)
                values=payload.get("responses",{})
                if not isinstance(values,dict): raise StudyError("Invalid questionnaire.")
                out={}
                for field in ("usefulness","clarity"):
                    value=values.get(field)
                    if value is not None and (isinstance(value,bool) or not isinstance(value,int) or value not in range(1,8)):
                        raise StudyError("Ratings must be between 1 and 7, or left blank.")
                    out[field]=value
                for field in ("confusion","explanation"):
                    value=values.get(field,"")
                    if not isinstance(value,str) or len(value)>4000: raise StudyError("Questionnaire text is too long.")
                    out[field]=value
                s.update(questionnaire=out,stage="debrief",questionnaire_completed_utc=now())
            else:
                raise StudyError("Unknown action.")
            return self.public_session(s)

    def admin_snapshot(self):
        with self.transaction(False) as state:
            cases=[]
            for cid in self.bundle["participant_case_ids"]:
                c=self.bundle["cases"][cid]; review=state["reviews"].get(cid,{})
                cases.append({"case_id":cid,"partition":c["partition"],"display":copy.deepcopy(c["display"]),
                              "review_status":review.get("status","pending"),
                              "ambiguity":max((j["ambiguity"] for j in c["judgments"].values()),key=lambda x:{"low":0,"medium":1,"high":2}[x])})
            sessions=[{"participant_code":s["participant_code"],"mode":s["mode"],"status":s["status"],
                       "started":s["created_utc"],"completed":s.get("completed_utc"),
                       "stage":s["stage"]} for s in state["sessions"].values()]
            return {"release":{"id":self.release_id,"version":self.bundle["version"]},
                    "readiness":self.readiness(state),"sessions":sessions,"cases":cases,
                    "flags":[{"key":k,"label":label,"value":self.readiness(state)["checks"].get(k,False)} for k,label in FLAG_LABELS.items()]}
    def _apparatus_units(self):
        pairs=sorted({(target,cid) for sets in self.bundle["card_sets"].values()
                      for target,cards in sets.items() for cid in cards})
        random.Random(int(digest({"release":self.release_id,"purpose":"method-hidden-review"})[:16],16)).shuffle(pairs)
        return [(target+"__"+cid,target,cid) for target,cid in pairs]

    def admin_apparatus_review(self):
        """Distinct target-card pairs with no selector-method or rank metadata."""
        with self.transaction(False) as state:
            records=state.get("apparatus_reviews",{})
            units=[]
            for uid,target,cid in self._apparatus_units():
                c=self.bundle["cases"][cid]
                units.append({"unit_id":uid,
                    "target":{"case_id":target,"display":copy.deepcopy(self.bundle["cases"][target]["display"])},
                    "example":{"case_id":cid,"display":copy.deepcopy(c["display"]),
                        "judgments":{name:{key:c["judgments"][name][key] for key in ("label","clauses","rationale")}
                                     for name in COMMUNITIES}},
                    "review":copy.deepcopy(records.get(uid))})
            rules=[{"community":name,"clauses":[{"clause_id":c["clause_id"],"text":c["display_text"]}
                         for c in self.bundle["rules"]["communities"][name]["clauses"]]} for name in COMMUNITIES]
            return {"release_id":self.release_id,"rules":rules,
                    "scope":copy.deepcopy(self.bundle["rules"]["task_definition"]["scope_conventions"]),
                    "units":units,"queue_order_sha256":digest([u["unit_id"] for u in units]),
                    "progress":{"reviewed":sum(u["review"] is not None for u in units),"total":len(units)},
                    "note":"Method labels are hidden here. Prior exposure and reviewer independence must be reported honestly."}

    def record_apparatus_review(self,payload):
        if payload.get("release_id")!=self.release_id:
            raise StudyError("The material release changed. Reload the review queue.",409)
        units={uid:(target,cid) for uid,target,cid in self._apparatus_units()}
        uid=payload.get("unit_id")
        if uid not in units: raise StudyError("Review pair not found.",404)
        reviewer=payload.get("reviewer","")
        if not isinstance(reviewer,str) or not reviewer.strip() or len(reviewer.strip())>64 or payload.get("personally_reviewed") is not True:
            raise StudyError("A reviewer code and personal-review confirmation are required.")
        ratings=payload.get("ratings")
        required={"situational_relevance","rule_utility","context_sufficiency"}
        if not isinstance(ratings,dict) or set(ratings)!=required or any(isinstance(x,bool) or not isinstance(x,int) or not 1<=x<=5 for x in ratings.values()):
            raise StudyError("Give each material-quality rating an integer from 1 to 5.")
        notes=payload.get("notes","")
        if not isinstance(notes,str) or len(notes)>4000: raise StudyError("Invalid review notes.")
        exposure=payload.get("prior_method_exposure")
        if exposure not in ("no","yes","unsure"): raise StudyError("Record prior exposure to the selection methods.")
        target,cid=units[uid]
        record={"unit_id":uid,"target_id":target,"card_id":cid,"reviewer":reviewer.strip(),"utc":now(),
                "ratings":copy.deepcopy(ratings),"notes":notes,"personally_reviewed":True,
                "prior_method_exposure":exposure,"release_id":self.release_id,
                "target_sha256":digest(semantic_case(self.bundle["cases"][target])),
                "card_sha256":digest(semantic_case(self.bundle["cases"][cid])),
                "rules_sha256":digest(self.bundle["rules"]),
                "apparatus_sha256":self.apparatus_sha256}
        with self.transaction() as state:
            state.setdefault("apparatus_reviews",{})[uid]=record
            state["audit"].append({"event":"apparatus_pair_review",**record})
            return {"review":copy.deepcopy(record),
                    "progress":{"reviewed":len(set(state["apparatus_reviews"])&set(units)),"total":len(units)},
                    "readiness":self.readiness(state)}

    def admin_apparatus(self):
        """Researcher-only exact displayed sets; never used by public routes."""
        targets=[]
        for cid in self.bundle["groups"]["assisted"]:
            ids={cond:self.bundle["card_sets"][cond][cid] for cond in ("baseline","contrast_aware")}
            counts={cond:sum(bool(self.bundle["cases"][x]["contrast"]) for x in chosen)
                    for cond,chosen in ids.items()}
            targets.append({"case":copy.deepcopy(self.bundle["cases"][cid]),
                "conditions":{cond:[copy.deepcopy(self.bundle["cases"][x]) for x in chosen]
                              for cond,chosen in ids.items()},
                "contrast_counts":counts,
                "shared_card_ids":sorted(set(ids["baseline"])&set(ids["contrast_aware"])),
                "membership_changed":set(ids["baseline"])!=set(ids["contrast_aware"])})
        return {"release_id":self.release_id,"rules":copy.deepcopy(self.bundle["rules"]),
                "targets":targets,"summary":{
                    "targets":len(targets),"cards_per_set":4,
                    "contrast_slots":{cond:sum(t["contrast_counts"][cond] for t in targets)
                                      for cond in ("baseline","contrast_aware")},
                    "changed_target_membership":sum(t["membership_changed"] for t in targets),
                    "meaning":"Descriptive manipulation check; no claim about participant outcomes."}}

    def admin_case(self,cid):
        if cid not in self.bundle["participant_case_ids"]: raise StudyError("Case not in this release.",404)
        with self.transaction(False) as state:
            return {"case":copy.deepcopy(self.bundle["cases"][cid]),"review":copy.deepcopy(state["reviews"].get(cid))}
    def admin_review(self,payload):
        cid=payload.get("case_id")
        if cid not in self.bundle["participant_case_ids"]: raise StudyError("Case not found.",404)
        raw_reviewer=payload.get("reviewer","")
        reviewer=raw_reviewer.strip() if isinstance(raw_reviewer,str) else ""
        if not reviewer or len(reviewer)>64 or payload.get("personally_reviewed") is not True:
            raise StudyError("A reviewer code and personal-review confirmation are required.")
        own=payload.get("own_labels",{})
        if not isinstance(own,dict) or set(own)!=set(COMMUNITIES) or any(own[c] not in LABELS for c in COMMUNITIES):
            raise StudyError("Record your own judgment for both communities.")
        notes=payload.get("notes","")
        if not isinstance(notes,str) or len(notes)>4000: raise StudyError("Invalid review notes.")
        matches=all(own[c]==self.bundle["cases"][cid]["judgments"][c]["label"] for c in COMMUNITIES)
        accepted=payload.get("accepted") is True and matches
        record={"case_id":cid,"reviewer":reviewer,"utc":now(),"personally_reviewed":True,
                "own_labels":own,"status":"accepted" if accepted else "changes_requested","notes":notes,
                "case_sha256":digest(semantic_case(self.bundle["cases"][cid])),
                "rules_sha256":digest(self.bundle["rules"])}
        with self.transaction() as state:
            state["reviews"][cid]=record
            state["audit"].append({"event":"case_review",**record})
            return {"review":record,"readiness":self.readiness(state)}
    def admin_readiness(self,payload):
        key=payload.get("key"); value=payload.get("value")
        raw_reviewer=payload.get("reviewer","")
        reviewer=raw_reviewer.strip() if isinstance(raw_reviewer,str) else ""
        if key not in FLAG_LABELS or not isinstance(value,bool) or not reviewer or len(reviewer)>64:
            raise StudyError("Provide a known check, boolean value, and reviewer code.")
        notes=payload.get("notes","")
        if not isinstance(notes,str) or len(notes)>4000: raise StudyError("Invalid notes.")
        with self.transaction() as state:
            if value and key in ("apparatus_reviewed","pilot_completed") and self.current_apparatus()!=self.apparatus_sha256:
                raise StudyError("Interface files changed. Restart the server before reviewing this build.",409)
            if key == "pilot_completed" and value and state.get("synthetic_test_fixture") is not True:
                raise StudyError("Record the pilot decision with its accepted policy and actual coded logs.", 409)
            state["flags"][key]=value
            if value:
                if key=="apparatus_reviewed": state["apparatus_review_sha256"]=self.apparatus_sha256
                if key=="consent_materials_confirmed": state["consent_review_sha256"]=hashlib.sha256(self.information().encode()).hexdigest()
                if key=="pilot_completed":
                    state["pilot_apparatus_sha256"]=self.apparatus_sha256
                    state["pilot_material_sha256"]=hashlib.sha256(self.information().encode()).hexdigest()
            state["audit"].append({"event":"readiness_check","key":key,"value":value,"reviewer":reviewer,"notes":notes,"utc":now()})
            return {"readiness":self.readiness(state)}
    def record_pilot_completion(self, policy, logs, reviewer, reason):
        """Record a human review decision against the current completed pilot."""
        from completion.pilot_diagnostics import diagnose_pilot

        if not 0 < len(reviewer.strip()) <= 64 or not 0 < len(reason.strip()) <= 4000:
            raise StudyError("Supply your researcher code and a reasoned pilot decision.")
        with self.transaction() as state:
            readiness = self.readiness(state)
            if state.get("synthetic_test_fixture") is True or not readiness["pilot_ready"]:
                raise StudyError("The current release requires completed personal reviews and confirmed procedures.", 409)
            if main_allocated_count(state):
                raise StudyError("Record the pilot decision before the first main allocation.", 409)
            if (policy.get("status") != "accepted_before_human_pilot"
                    or policy.get("apparatus_sha256") != readiness["apparatus_sha256"]
                    or policy.get("participant_information_sha256") != readiness["material_sha256"]):
                raise StudyError("Use the accepted pilot policy for the current build and information letter.", 409)
            sessions = [row for row in state["sessions"].values()
                        if row.get("mode") == "pilot" and row.get("consent_accepted") is True
                        and row.get("apparatus_sha256") == readiness["apparatus_sha256"]
                        and row.get("material_sha256") == readiness["material_sha256"]]
            report = diagnose_pilot(self.bundle, sessions, logs, policy)
            checks = report["pilot_log_checks"]
            if (not checks or report["flow"]["linked_logs_declaring_actual_human_evidence"] != len(checks)
                    or any(not row["preconditions_documented"] or not row["timing_documented"]
                           for row in checks)
                    or any(flag["kind"] in ("blocker", "integrity")
                           or flag["code"] in ("pilot_or_policy_timestamp_not_comparable",
                                               "pilot_or_policy_timestamp_missing",
                                               "complete_sessions_without_linked_actual_pilot_log")
                           for flag in report["flags"])):
                raise StudyError("Record current consented pilot sessions, matching logs, timing and resolved issue decisions.", 409)
            decision = {
                "schema": "pilot-completion-decision/1",
                "reviewer": reviewer.strip(),
                "reason": reason.strip(),
                "recorded_utc": now(),
                "release_id": self.release_id,
                "apparatus_sha256": readiness["apparatus_sha256"],
                "material_sha256": readiness["material_sha256"],
                "policy_sha256": digest(policy),
                "coded_logs_sha256": digest(logs),
                "condition_coverage": report["condition_coverage"],
                "review_flags": sorted({flag["code"] for flag in report["flags"]}),
            }
            state["pilot_decision"] = decision
            state["flags"]["pilot_completed"] = True
            state["pilot_apparatus_sha256"] = decision["apparatus_sha256"]
            state["pilot_material_sha256"] = decision["material_sha256"]
            state["audit"].append({"event": "pilot_completion_decision", **decision})
            return decision

    def export_sessions(self,mode=None):
        with self.transaction(False) as state:
            result=[]
            for s in state["sessions"].values():
                if mode and s["mode"]!=mode: continue
                row={k:copy.deepcopy(v) for k,v in s.items() if k not in ("auth_hash","seen_submissions","seen_interaction_events")}
                if state.get("synthetic_test_fixture") is True: row["synthetic"]=True
                result.append(row)
            return result
    def answer_key(self):
        return {cid:{c:self.bundle["cases"][cid]["judgments"][c]["label"] for c in COMMUNITIES}
                for cid in self.bundle["groups"]["assisted"]+self.bundle["groups"]["transfer"]}
