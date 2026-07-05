"""
Regression Release Command Center
5 Scrum Teams · HRM Project · Azure DevOps
Release-readiness dashboard for the Regression phase.
Separate from the PI Sprint Alert Center — different data model, different audience (leadership).
"""

import streamlit as st
import requests
import pandas as pd
import plotly.graph_objects as go
from datetime import datetime, date, timedelta
import base64
from collections import defaultdict
from io import BytesIO

st.set_page_config(
    page_title="Regression Release Command Center",
    page_icon="🎯",
    layout="wide",
    initial_sidebar_state="collapsed"
)

# ═════════════════════════════════════════════════════════════════
# CONFIG — edit these if your ADO field names differ.
# Use the "🔍 Discover Fields" tool in the sidebar to find exact
# reference names for custom fields (Module, Bug Type, etc).
# ═════════════════════════════════════════════════════════════════
RELEASE_DATE = date(2026, 7, 15)

TEAMS        = ["Echo Engineers","Code Commanders","Beta Brigade","Gamma Guardians","Hyper Hackers"]
TEAM_AVATARS = {"Echo Engineers":"⚡","Code Commanders":"🛡️","Beta Brigade":"🔥","Gamma Guardians":"🌀","Hyper Hackers":"💥"}
TEAM_COLORS  = {"Echo Engineers":"#38bdf8","Code Commanders":"#a78bfa","Beta Brigade":"#fb923c","Gamma Guardians":"#34d399","Hyper Hackers":"#f472b6"}

# Bug lifecycle — confirmed with the Scrum Master:
#   Resolved / Won't Fix / Invalid / Duplicate = developer thinks it's done, PENDING QA verification
#   Done                                       = QA-verified, fully closed
#   Later                                      = deferred out of this release
#   New / In Progress / QA Ready               = still open / active work
OPEN_STATES        = ["New", "In Progress", "QA Ready"]
DEFERRED_STATES    = ["Later"]
DEV_CLOSED_STATES  = ["Resolved", "Won't Fix", "Invalid", "Duplicate"]   # pending QA verification
QA_VERIFIED_STATES = ["Done"]                                            # fully closed

SEVERITY_ORDER = {"1 - Blocker":0, "2 - Critical":1, "3 - Major":2, "4 - Normal":3, "5 - Minor":4, "7 - Enhancement":5}
SEVERITY_STYLE = {
    "1 - Blocker":    {"color":"#991b1b","label":"Blocker"},
    "2 - Critical":   {"color":"#f87171","label":"Critical"},
    "3 - Major":      {"color":"#fb923c","label":"Major"},
    "4 - Normal":     {"color":"#60a5fa","label":"Normal"},
    "5 - Minor":      {"color":"#94a3b8","label":"Minor"},
    "7 - Enhancement":{"color":"#c084fc","label":"Enhancement"},
    "_unknown":       {"color":"#64748b","label":"Unspecified"},
}
HIGH_SEVERITY = ("1 - Blocker", "2 - Critical", "3 - Major")   # release-blocking tiers
URGENT_SEVERITY = ("1 - Blocker", "2 - Critical")              # tiers subject to aging escalation

# Bug Type is tag-based per team confirmation
FUNCTIONAL_TAG = "Functional_Bug"
UI_TAG         = "UI_Bug"

# Regression tasks are identified by a tag prefix (version suffix changes per cycle,
# e.g. "26R1_Regression_V10.3") — match on prefix so it survives version bumps.
REGRESSION_TAG_PREFIX = "26R1_Regression"

# Custom field reference names — CONFIRM these with the Field Explorer tool.
# Best-guess defaults below; override via the sidebar if wrong.
DEFAULT_MODULE_FIELD = "Custom.Module"

STATUS = {
    "ready":     {"color":"#34d399","bg":"rgba(52,211,153,0.12)","border":"#34d399","text":"Release Ready","icon":"🟢"},
    "at_risk":   {"color":"#fbbf24","bg":"rgba(251,191,36,0.12)","border":"#fbbf24","text":"At Risk",       "icon":"🟡"},
    "not_ready": {"color":"#f87171","bg":"rgba(248,113,113,0.12)","border":"#f87171","text":"Not Ready",    "icon":"🔴"},
    "no_data":   {"color":"#64748b","bg":"rgba(100,116,139,0.12)","border":"#64748b","text":"No Data",      "icon":"⚫"},
}

# ─────────────────────────────────────────────────────────────────
# ACCESS CONTROL (same pattern as the PI dashboard)
# ─────────────────────────────────────────────────────────────────
def check_access():
    try:
        allowed = st.secrets["access"]["allowed_emails"]
        user_email = st.user.email if hasattr(st, "user") and st.user else None
        if not user_email:
            return True
        if user_email not in allowed:
            st.markdown(f"""
            <div style="display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:80vh;text-align:center">
                <div style="font-size:56px;margin-bottom:20px">🚫</div>
                <div style="font-size:24px;font-weight:800;color:#e2e8f0;margin-bottom:10px">Access Denied</div>
                <div style="font-size:15px;color:#94a3b8;max-width:400px;line-height:1.7">
                    <b>{user_email}</b> is not authorised to access this dashboard.<br><br>
                    Please contact the Scrum Master to request access.
                </div>
            </div>
            """, unsafe_allow_html=True)
            st.stop()
    except Exception:
        pass
    return True

check_access()

def load_secrets():
    try:
        s = st.secrets["azure_devops"]
        if not st.session_state.get("pat"):
            st.session_state["org_url"] = s.get("org_url","")
            st.session_state["project"] = s.get("project","HRM")
            st.session_state["pat"]     = s.get("pat","")
    except Exception:
        pass

load_secrets()

if "module_field" not in st.session_state:
    st.session_state["module_field"] = DEFAULT_MODULE_FIELD
if "regression_tag_prefix" not in st.session_state:
    st.session_state["regression_tag_prefix"] = REGRESSION_TAG_PREFIX

# ─────────────────────────────────────────────────────────────────
# CSS — dark "mission control" theme (deliberately distinct from the PI dashboard)
# ─────────────────────────────────────────────────────────────────
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=JetBrains+Mono:wght@600;700&display=swap');
html, body, [class*="css"] { font-family:'Inter',sans-serif !important; }
.stApp {
    background: radial-gradient(circle at 15% 0%, #14213d 0%, #0b1120 45%, #05070d 100%) !important;
    color: #e2e8f0 !important;
}
.block-container { padding: 1.5rem 2.5rem !important; max-width: 100% !important; }
#MainMenu, footer, header { visibility: hidden; }
.stDeployButton { display:none; }
[data-testid="stSidebar"] { background:#0b1120 !important; border-right:1px solid #1e293b !important; }
[data-testid="stSidebar"] * { font-family:'Inter',sans-serif !important; color:#cbd5e1 !important; }
[data-testid="stSidebar"] input {
    background:#111827 !important; border:1px solid #1e293b !important; border-radius:6px !important; color:#e2e8f0 !important;
}
.stButton > button {
    font-family:'Inter',sans-serif !important; font-weight:600 !important; font-size:13px !important;
    border-radius:8px !important; border:1px solid #1e293b !important;
    background:#111827 !important; color:#cbd5e1 !important;
}
.stButton > button:hover { border-color:#38bdf8 !important; color:#38bdf8 !important; background:#0f172a !important; }
.stDownloadButton > button {
    font-weight:700 !important; border-radius:8px !important;
    background:rgba(56,189,248,0.12) !important; color:#38bdf8 !important; border:1px solid rgba(56,189,248,0.35) !important;
}
div[data-testid="stTabs"] button { color:#94a3b8 !important; font-weight:500 !important; }
div[data-testid="stTabs"] button[aria-selected="true"] { color:#f1f5f9 !important; font-weight:700 !important; }
[data-testid="stMetric"] {
    background:linear-gradient(145deg,#111827,#0b1120); border-radius:12px; padding:1rem;
    border:1px solid #1e293b;
}
[data-testid="stMetricValue"] { font-size:2.1rem !important; font-weight:800 !important; color:#f1f5f9 !important; }
[data-testid="stMetricLabel"] { font-size:12px !important; font-weight:600 !important; color:#94a3b8 !important; }
.stDataFrame { border-radius:10px !important; }
hr { border-color:#1e293b !important; margin:1.2rem 0 !important; }
::-webkit-scrollbar { width:6px; height:6px; }
::-webkit-scrollbar-track { background:#0b1120; }
::-webkit-scrollbar-thumb { background:#334155; border-radius:3px; }
.mono { font-family:'JetBrains Mono',monospace; }
</style>
""", unsafe_allow_html=True)

# ─────────────────────────────────────────────────────────────────
# AZURE DEVOPS CLIENT
# ─────────────────────────────────────────────────────────────────
class DevOpsClient:
    def __init__(self, org, proj, pat):
        self.org=org.rstrip("/"); self.proj=proj
        tok=base64.b64encode(f":{pat}".encode()).decode()
        self.h={"Authorization":f"Basic {tok}","Content-Type":"application/json"}
    def _get(self,url,p=None):
        try: r=requests.get(url,headers=self.h,params=p,timeout=20); r.raise_for_status(); return r.json()
        except: return None
    def _post(self,url,b):
        try: r=requests.post(url,headers=self.h,json=b,timeout=20); r.raise_for_status(); return r.json()
        except: return None
    def get_sprint(self,team):
        base=f"{self.org}/{self.proj}/{requests.utils.quote(team)}/_apis/work/teamsettings/iterations"
        d=self._get(base,{"$timeframe":"current","api-version":"7.0"})
        if d and d.get("value"): sp=d["value"][0]; sp["_tf"]="current"; return sp
        d=self._get(base,{"$timeframe":"past","api-version":"7.0"})
        if d and d.get("value"):
            sp=sorted(d["value"],key=lambda x:x.get("attributes",{}).get("finishDate",""),reverse=True)[0]
            sp["_tf"]="past"; return sp
        return None
    def get_wi_ids(self,team,iid):
        d=self._get(f"{self.org}/{self.proj}/{requests.utils.quote(team)}/_apis/work/teamsettings/iterations/{iid}/workitems",{"api-version":"7.0"})
        if not d: return []
        return list(set(w["target"]["id"] for w in d.get("workItemRelations",[]) if w.get("target") and w["target"].get("id")))
    def get_wi_batch(self,ids,extra_fields=None):
        if not ids: return []
        base_fields=["System.Id","System.Title","System.WorkItemType","System.State","System.AssignedTo",
                "System.Parent","System.Tags","System.CreatedDate","System.AreaPath",
                "Microsoft.VSTS.Scheduling.OriginalEstimate","Microsoft.VSTS.Scheduling.CompletedWork",
                "Microsoft.VSTS.Scheduling.RemainingWork","Microsoft.VSTS.Common.Priority",
                "Microsoft.VSTS.Common.Severity","Microsoft.VSTS.Common.ResolvedDate",
                "Microsoft.VSTS.Common.ClosedDate","Microsoft.VSTS.Common.Activity"]
        fields = list(dict.fromkeys(base_fields + extra_fields)) if extra_fields else base_fields
        out=[]; field_error=False
        for i in range(0,len(ids),200):
            chunk=ids[i:i+200]
            d=self._post(f"{self.org}/_apis/wit/workitemsbatch?api-version=7.0",{"ids":chunk,"fields":fields})
            if d:
                out.extend(d.get("value",[]))
            elif extra_fields:
                # The extra (custom) field name may be wrong for this org/process —
                # retry WITHOUT it so the rest of the dashboard still loads instead of going blank.
                field_error=True
                d2=self._post(f"{self.org}/_apis/wit/workitemsbatch?api-version=7.0",{"ids":chunk,"fields":base_fields})
                if d2: out.extend(d2.get("value",[]))
        self.last_field_error = field_error
        return out
    def discover_fields(self, wi_type):
        d=self._get(f"{self.org}/{self.proj}/_apis/wit/workitemtypes/{wi_type}/fields?api-version=7.0")
        if not d: return []
        return d.get("value",[])

# ─────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────
def pd_(v):
    if not v: return None
    try: return datetime.strptime(str(v)[:10],"%Y-%m-%d").date()
    except: return None

def inits(n):
    p=str(n).split(); return "".join(x[0] for x in p[:2]).upper() if p else "?"

def days_between(a,b):
    if not a or not b: return None
    return (b-a).days

def bug_bucket(state):
    if state in QA_VERIFIED_STATES: return "verified_closed"
    if state in DEV_CLOSED_STATES:  return "pending_qa"
    if state in DEFERRED_STATES:    return "deferred"
    return "open"

def severity_tier(sev):
    sev = sev or "_unknown"
    return SEVERITY_ORDER.get(sev, 99), sev if sev in SEVERITY_STYLE else "_unknown"

def has_tag(tags, needle):
    if not tags: return False
    return needle.lower() in str(tags).lower()

def bug_type_from_tags(tags):
    if has_tag(tags, FUNCTIONAL_TAG): return "Functional"
    if has_tag(tags, UI_TAG): return "UI"
    return "Unclassified"

def has_regression_tag(tags, tag_prefix):
    if not tags: return False
    return any(t.strip().lower().startswith(tag_prefix.lower()) for t in str(tags).split(";"))

def is_regression_task(tags, wi_type, tag_prefix):
    if wi_type != "Task": return False
    return has_regression_tag(tags, tag_prefix)

# ─────────────────────────────────────────────────────────────────
# HEALTH / READINESS
# ─────────────────────────────────────────────────────────────────
def compute_team_health(bugs, tasks):
    open_bugs = [b for b in bugs if b["bucket"]=="open"]
    crit_major_open = [b for b in open_bugs if b["sev_key"] in HIGH_SEVERITY]
    crit_open = [b for b in open_bugs if b["sev_key"] in URGENT_SEVERITY]
    pending_qa = [b for b in bugs if b["bucket"]=="pending_qa"]
    verified   = [b for b in bugs if b["bucket"]=="verified_closed"]
    deferred   = [b for b in bugs if b["bucket"]=="deferred"]

    task_total = len(tasks)
    task_done  = sum(1 for t in tasks if t["state"] in QA_VERIFIED_STATES or t["state"]=="Done")
    task_pct   = round(task_done/task_total*100) if task_total else 0

    blocker_open = [b for b in open_bugs if b["sev_key"]=="1 - Blocker"]
    aging_critical = sum(1 for b in crit_open if (b.get("age_days") or 0) > 2)

    if len(blocker_open) >= 1 or len(crit_major_open) >= 3 or aging_critical > 0:
        health = "not_ready"
    elif len(crit_major_open) >= 1 or task_pct < 70:
        health = "at_risk"
    elif task_total == 0 and len(bugs) == 0:
        health = "no_data"
    else:
        health = "ready"

    return {
        "health": health,
        "total_bugs": len(bugs), "open_bugs": len(open_bugs),
        "blocker_open": len(blocker_open),
        "crit_major_open": len(crit_major_open), "crit_open": len(crit_open),
        "aging_critical": aging_critical,
        "pending_qa": len(pending_qa), "verified_closed": len(verified), "deferred": len(deferred),
        "task_total": task_total, "task_done": task_done, "task_pct": task_pct,
    }

# ─────────────────────────────────────────────────────────────────
# DATA LOADER (live)
# ─────────────────────────────────────────────────────────────────
@st.cache_data(ttl=300, show_spinner=False)
def load_team(org, proj, pat, team, module_field, tag_prefix):
    cl=DevOpsClient(org,proj,pat)
    sp=cl.get_sprint(team)
    empty = {"team":team,"error":"No sprint found","bugs":[],"tasks":[],"sprint_name":"","sprint_start":None,
              "sprint_end":None, **compute_team_health([],[])}
    if not sp: return empty
    attrs=sp.get("attributes",{}); sname=sp.get("name",""); tf=sp.get("_tf","current")
    ss=pd_(attrs.get("startDate")); se=pd_(attrs.get("finishDate"))
    ids=cl.get_wi_ids(team,sp.get("id",""))
    if not ids:
        h=compute_team_health([],[])
        return {"team":team,"sprint_name":sname,"timeframe":tf,"sprint_start":ss,"sprint_end":se,
                "bugs":[],"tasks":[],"error":None,**h}
    raw=cl.get_wi_batch(ids, extra_fields=[module_field])
    bugs=[]; tasks=[]
    today=date.today()
    for wi in raw:
        f=wi.get("fields",{})
        wt=f.get("System.WorkItemType","")
        tags=f.get("System.Tags","") or ""
        af=f.get("System.AssignedTo",{})
        assignee=af.get("displayName","Unassigned") if isinstance(af,dict) else str(af or "Unassigned")
        created=pd_(f.get("System.CreatedDate"))
        resolved=pd_(f.get("Microsoft.VSTS.Common.ResolvedDate"))
        closed=pd_(f.get("Microsoft.VSTS.Common.ClosedDate"))
        state=f.get("System.State","")
        if wt=="Bug" and has_regression_tag(tags, tag_prefix):
            sev_key_raw=f.get("Microsoft.VSTS.Common.Severity","_unknown")
            tier,sev_key=severity_tier(sev_key_raw)
            bugs.append({
                "id":wi.get("id"),"title":f.get("System.Title",""),"state":state,"assignee":assignee,
                "team":team,"tags":tags,"bug_type":bug_type_from_tags(tags),
                "sev_key":sev_key,"sev_tier":tier,"module":f.get(module_field,"Unspecified") or "Unspecified",
                "created":created,"resolved":resolved,"closed":closed,
                "age_days":days_between(created,today) if created else None,
                "bucket":bug_bucket(state),
                "devops_url":f"{org}/{proj}/_workitems/edit/{wi.get('id')}",
            })
        elif wt=="Task" and is_regression_task(tags, wt, tag_prefix):
            tasks.append({
                "id":wi.get("id"),"title":f.get("System.Title",""),"state":state,"assignee":assignee,
                "team":team,"tags":tags,
                "est":f.get("Microsoft.VSTS.Scheduling.OriginalEstimate") or 0,
                "done":f.get("Microsoft.VSTS.Scheduling.CompletedWork") or 0,
                "rem":f.get("Microsoft.VSTS.Scheduling.RemainingWork") or 0,
                "module":f.get(module_field,"Unspecified") or "Unspecified",
                "devops_url":f"{org}/{proj}/_workitems/edit/{wi.get('id')}",
            })
    h=compute_team_health(bugs,tasks)
    return {"team":team,"sprint_name":sname,"timeframe":tf,"sprint_start":ss,"sprint_end":se,
            "bugs":bugs,"tasks":tasks,"error":None,"field_warning":getattr(cl,"last_field_error",False),**h}

# ─────────────────────────────────────────────────────────────────
# DEMO DATA — mirrors the shape of the team's existing Power BI board
# ─────────────────────────────────────────────────────────────────
def gen_demo():
    from random import seed,randint,choice,random,uniform
    seed(7)
    modules=["Mobile app / Kiosk","Payroll","Performance","Training & Development","Attendance",
             "On-board module","Absence Management","Recruitment","Dashboards / Analytics","EIM",
             "Predictive Analytics","Eligibility Configuration","Workflow","Loan Management",
             "eHRM","Beacon","Widgets"]
    states_open=["New","In Progress","QA Ready"]
    states_devclosed=["Resolved","Won't Fix","Invalid","Duplicate"]
    sev_weights=[("1 - Blocker",0.01),("2 - Critical",0.04),("3 - Major",0.13),("4 - Normal",0.55),("5 - Minor",0.20),("7 - Enhancement",0.07)]
    def wsev():
        r=random(); c=0
        for s,w in sev_weights:
            c+=w
            if r<=c: return s
        return "4 - Normal"
    cfgs={"Echo Engineers":  {"nb":62,"done_p":0.62,"ss":date(2026,6,29),"se":date(2026,7,10)},
          "Code Commanders": {"nb":48,"done_p":0.55,"ss":date(2026,6,29),"se":date(2026,7,10)},
          "Beta Brigade":    {"nb":57,"done_p":0.48,"ss":date(2026,6,29),"se":date(2026,7,10)},
          "Gamma Guardians": {"nb":40,"done_p":0.71,"ss":date(2026,6,29),"se":date(2026,7,10)},
          "Hyper Hackers":   {"nb":36,"done_p":0.80,"ss":date(2026,6,29),"se":date(2026,7,10)}}
    mems={"Echo Engineers":["Amila F.","Chamod B.","Hansani G.","Sharini N.","Udara W.","Luqman R."],
          "Code Commanders":["Kasun B.","Praveena G.","Nadith L.","Michelle P.","Iran U.","Maksudul R."],
          "Beta Brigade":["Sammani E.","Mihirani G.","Liyathambara G.","Alex K.","Priya M.","Suresh T."],
          "Gamma Guardians":["Nadia R.","Chen W.","Omar B.","Tara L.","Dev S.","Kim H."],
          "Hyper Hackers":["Raj P.","Fatima A.","Tom B.","Sara L.","Mei X.","Janaka K."]}
    today=date.today(); all_data=[]; iid=139000
    for team,cfg in cfgs.items():
        bugs=[]; tasks=[]; tm=mems[team]; n=cfg["nb"]; ss=cfg["ss"]; se=cfg["se"]
        for j in range(n):
            iid+=1
            is_done_final = random()<cfg["done_p"]
            if is_done_final:
                state="Done"
            elif random()<0.18:
                state=choice(states_devclosed)
            elif random()<0.12:
                state="Later"
            else:
                state=choice(states_open)
            sev=wsev()
            created=ss + timedelta(days=randint(0, max((min(today,se)-ss).days,0)))
            resolved = created + timedelta(days=randint(1,5)) if state in (QA_VERIFIED_STATES+DEV_CLOSED_STATES) else None
            closed   = resolved + timedelta(days=randint(0,3)) if state in QA_VERIFIED_STATES and resolved else None
            btype = choice(["Functional_Bug","UI_Bug"])
            tags = f"26R1_Regression;V10.3;{btype}"
            mod=modules[j%len(modules)]
            bugs.append({
                "id":iid,"title":f"[{'UI' if btype=='UI_Bug' else 'Functional'}] Issue in {mod} module — validation #{j}",
                "state":state,"assignee":tm[j%len(tm)],"team":team,"tags":tags,
                "bug_type":"UI" if btype=="UI_Bug" else "Functional",
                "sev_key":sev,"sev_tier":SEVERITY_ORDER.get(sev,99),"module":mod,
                "created":created,"resolved":resolved,"closed":closed,
                "age_days":days_between(created,today) if state in OPEN_STATES else None,
                "bucket":bug_bucket(state),
                "devops_url":f"https://dev.azure.com/YOUR_ORG/HRM/_workitems/edit/{iid}",
            })
        nt=randint(15,26)
        for k in range(nt):
            iid+=1
            done = random()<cfg["done_p"]
            state = "Done" if done else choice(["To Do","In Progress"])
            est=round(randint(2,8)*0.5,1)
            done_h = est if done else round(est*uniform(0.1,0.7),1)
            rem_h = 0 if done else round(max(est-done_h,0.5),1)
            mod=modules[k%len(modules)]
            tasks.append({
                "id":iid,"title":f"[QA] Regression test — {mod} module #{k}","state":state,
                "assignee":tm[k%len(tm)],"team":team,"tags":"26R1_Regression;V10.3",
                "est":est,"done":done_h,"rem":rem_h,"module":mod,
                "devops_url":f"https://dev.azure.com/YOUR_ORG/HRM/_workitems/edit/{iid}",
            })
        h=compute_team_health(bugs,tasks)
        all_data.append({"team":team,"sprint_name":f"26R1_REG_{team.replace(' ','_')}","timeframe":"current",
                          "sprint_start":ss,"sprint_end":se,"bugs":bugs,"tasks":tasks,"error":None,**h})
    return all_data

# ─────────────────────────────────────────────────────────────────
# EXCEL EXPORT
# ─────────────────────────────────────────────────────────────────
def build_excel(all_data):
    bug_rows=[]; task_rows=[]
    for t in all_data:
        for b in t.get("bugs",[]):
            bug_rows.append({"Bug ID":b["id"],"Title":b["title"],"Team":b["team"],"State":b["state"],
                "Bucket":b["bucket"],"Severity":b["sev_key"],"Bug Type":b["bug_type"],"Module":b["module"],
                "Assignee":b["assignee"],"Created":str(b.get("created","")),"Resolved":str(b.get("resolved","")),
                "Closed":str(b.get("closed","")),"Age (days)":b.get("age_days",""),"DevOps URL":b["devops_url"]})
        for tk in t.get("tasks",[]):
            task_rows.append({"Task ID":tk["id"],"Title":tk["title"],"Team":tk["team"],"State":tk["state"],
                "Module":tk["module"],"Assignee":tk["assignee"],"Est (h)":tk["est"],"Done (h)":tk["done"],
                "Rem (h)":tk["rem"],"DevOps URL":tk["devops_url"]})
    buf=BytesIO()
    with pd.ExcelWriter(buf,engine="openpyxl") as w:
        pd.DataFrame(bug_rows).to_excel(w,index=False,sheet_name="Bugs")
        pd.DataFrame(task_rows).to_excel(w,index=False,sheet_name="Regression Tasks")
        for sheet in w.sheets.values():
            for col in sheet.columns:
                ml=max((len(str(c.value or "")) for c in col), default=10)
                sheet.column_dimensions[col[0].column_letter].width=min(ml+4,55)
    buf.seek(0); return buf

# ─────────────────────────────────────────────────────────────────
# BUG BURN TREND (cumulative found vs verified-closed)
# ─────────────────────────────────────────────────────────────────
def render_burn_chart(all_bugs, window_start, window_end):
    if not window_start or not window_end:
        st.info("No sprint window available for trend chart."); return
    days=[]
    d=window_start
    end=min(window_end, date.today())
    while d<=end:
        days.append(d); d=d+timedelta(days=1)
    if not days:
        st.info("No data points in range yet."); return
    found=[]; closed=[]
    for d in days:
        found.append(sum(1 for b in all_bugs if b.get("created") and b["created"]<=d))
        closed.append(sum(1 for b in all_bugs if b.get("closed") and b["closed"]<=d))
    fig=go.Figure()
    fig.add_trace(go.Scatter(x=days,y=found,mode="lines",name="Found (cumulative)",
                              line=dict(color="#f87171",width=3),fill=None))
    fig.add_trace(go.Scatter(x=days,y=closed,mode="lines",name="Verified Closed (cumulative)",
                              line=dict(color="#34d399",width=3),fill="tonexty",
                              fillcolor="rgba(248,113,113,0.08)"))
    fig.update_layout(height=320,margin=dict(l=10,r=10,t=30,b=10),
                       plot_bgcolor="rgba(0,0,0,0)",paper_bgcolor="rgba(0,0,0,0)",
                       font=dict(color="#cbd5e1"),
                       legend=dict(orientation="h",yanchor="bottom",y=1.02,xanchor="left",x=0),
                       xaxis=dict(gridcolor="#1e293b"),yaxis=dict(gridcolor="#1e293b",title="Bugs"))
    st.plotly_chart(fig,width='stretch')

def bugs_to_df(items):
    rows=[{"ID":b["id"],"Title":(b["title"][:70]+"…") if len(b["title"])>70 else b["title"],
           "Team":b["team"],"Severity":SEVERITY_STYLE.get(b["sev_key"],SEVERITY_STYLE["_unknown"])["label"],
           "Type":b["bug_type"],"Module":b["module"],"State":b["state"],"Assignee":b["assignee"],
           "Age (d)":b.get("age_days","—"),"DevOps Link":b["devops_url"]} for b in items]
    return pd.DataFrame(rows)

def tasks_to_df(items):
    rows=[{"ID":t["id"],"Title":(t["title"][:70]+"…") if len(t["title"])>70 else t["title"],
           "Team":t["team"],"Module":t["module"],"State":t["state"],"Assignee":t["assignee"],
           "Est (h)":t["est"],"Done (h)":t["done"],"Rem (h)":t["rem"],
           "DevOps Link":t["devops_url"]} for t in items]
    return pd.DataFrame(rows)

def render_bugs_table(items, height=380, key=None):
    if not items:
        st.success("✅ No items in this category"); return
    st.dataframe(bugs_to_df(items),width='stretch',hide_index=True,height=height,key=key,
                 column_config={"DevOps Link":st.column_config.LinkColumn("DevOps Link",display_text="Open in DevOps ↗")})

def render_tasks_table(items, height=380, key=None):
    if not items:
        st.info("No items in this category"); return
    st.dataframe(tasks_to_df(items),width='stretch',hide_index=True,height=height,key=key,
                 column_config={"DevOps Link":st.column_config.LinkColumn("DevOps Link",display_text="Open in DevOps ↗")})

def render_readiness_gauge(score, key):
    fig=go.Figure(go.Indicator(
        mode="gauge+number",value=score,
        number={"suffix":"%","font":{"color":"#f1f5f9","size":26}},
        gauge={"axis":{"range":[0,100],"tickcolor":"#475569","tickfont":{"color":"#94a3b8","size":9}},
               "bar":{"color":"#38bdf8"},"bgcolor":"rgba(0,0,0,0)",
               "borderwidth":0,
               "steps":[{"range":[0,50],"color":"rgba(248,113,113,0.18)"},
                        {"range":[50,80],"color":"rgba(251,191,36,0.18)"},
                        {"range":[80,100],"color":"rgba(52,211,153,0.18)"}]}))
    fig.update_layout(height=150,margin=dict(l=15,r=15,t=15,b=5),
                       paper_bgcolor="rgba(0,0,0,0)",font=dict(color="#e2e8f0"))
    st.plotly_chart(fig,width='stretch',key=key)

# ─────────────────────────────────────────────────────────────────
# SIDEBAR
# ─────────────────────────────────────────────────────────────────
def render_sidebar():
    with st.sidebar:
        st.markdown('<div style="font-size:19px;font-weight:800;color:#f1f5f9;padding:8px 0 16px">🎯 Regression Connect</div>',unsafe_allow_html=True)
        has_secret = bool(st.session_state.get("pat") and "YOUR_ORG" not in st.session_state.get("org_url",""))
        if has_secret:
            st.success("✅ Connected via Streamlit Secrets")
        else:
            org =st.text_input("Organisation URL",value=st.session_state.get("org_url","https://dev.azure.com/YOUR_ORG"))
            proj=st.text_input("Project Name",value=st.session_state.get("project","HRM"))
            pat =st.text_input("Personal Access Token",value=st.session_state.get("pat",""),type="password")
            if st.button("🔄 Load Live",width='stretch'):
                if org and proj and pat:
                    st.session_state.update({"org_url":org,"project":proj,"pat":pat,"use_demo":False,"loaded":False})
                    st.cache_data.clear(); st.rerun()
                else: st.error("Fill all fields")
        if st.button("🧪 Demo Data",width='stretch'):
            st.session_state.update({"use_demo":True,"loaded":False}); st.rerun()
        if st.session_state.get("loaded"):
            if st.button("🔃 Refresh",width='stretch'):
                st.cache_data.clear(); st.session_state["loaded"]=False; st.rerun()

        st.markdown("---")
        st.markdown('<div style="font-size:13px;font-weight:700;color:#e2e8f0;margin-bottom:6px">⚙️ Field Config</div>',unsafe_allow_html=True)
        st.session_state["module_field"] = st.text_input("Module field (reference name)",value=st.session_state["module_field"])
        st.session_state["regression_tag_prefix"] = st.text_input("Regression tag prefix",value=st.session_state["regression_tag_prefix"])

        with st.expander("🔍 Discover Fields (live ADO lookup)"):
            st.caption("Finds exact reference names for custom fields like Module. Requires live connection.")
            wi_type = st.selectbox("Work item type",["Bug","Task"],key="disc_type")
            search = st.text_input("Filter by display name contains…",value="Module",key="disc_search")
            if st.button("Fetch field list",key="disc_btn"):
                org=st.session_state.get("org_url",""); proj=st.session_state.get("project",""); pat=st.session_state.get("pat","")
                if org and proj and pat and "YOUR_ORG" not in org:
                    cl=DevOpsClient(org,proj,pat)
                    flds=cl.discover_fields(wi_type)
                    if flds:
                        rows=[{"Display Name":f.get("name"),"Reference Name":f.get("referenceName")} for f in flds
                              if search.lower() in (f.get("name") or "").lower()]
                        st.dataframe(pd.DataFrame(rows),width='stretch',hide_index=True,height=250)
                    else:
                        st.warning("No fields returned — check your connection.")
                else:
                    st.warning("Connect to live Azure DevOps first.")

        st.markdown("---")
        st.markdown(f'<div style="font-size:12px;color:#64748b;line-height:1.8">'
                    f'<b style="color:#94a3b8">Release Date:</b> {RELEASE_DATE.strftime("%d %b %Y")}<br>'
                    f'<b style="color:#94a3b8">Bug bucket rules:</b><br>'
                    f'Open: New / In Progress / QA Ready<br>'
                    f'Pending QA: Resolved / Won\'t Fix / Invalid / Duplicate<br>'
                    f'Verified Closed: Done<br>'
                    f'Deferred: Later</div>',unsafe_allow_html=True)

def render_dashboard(all_data):
    all_bugs=[b for t in all_data for b in t.get("bugs",[])]
    all_tasks=[tk for t in all_data for tk in t.get("tasks",[])]

    today=date.today()
    days_left=(RELEASE_DATE-today).days
    dl_color = "#f87171" if days_left<=3 else "#fbbf24" if days_left<=7 else "#34d399"

    open_bugs=[b for b in all_bugs if b["bucket"]=="open"]
    crit_major_open=[b for b in open_bugs if b["sev_key"] in HIGH_SEVERITY]
    pending_qa=[b for b in all_bugs if b["bucket"]=="pending_qa"]
    verified=[b for b in all_bugs if b["bucket"]=="verified_closed"]
    deferred=[b for b in all_bugs if b["bucket"]=="deferred"]
    task_done=sum(1 for t in all_tasks if t["state"]=="Done")
    task_pct=round(task_done/len(all_tasks)*100) if all_tasks else 0

    # Overall go/no-go
    healths=[t.get("health","no_data") for t in all_data]
    if "not_ready" in healths: overall="not_ready"
    elif "at_risk" in healths: overall="at_risk"
    elif all(h in ("ready","no_data") for h in healths): overall="ready"
    else: overall="at_risk"
    os_=STATUS[overall]

    # ── Header ──
    hc1,hc2=st.columns([4,1.3])
    with hc1:
        st.markdown(
            f'<div style="padding:6px 0 4px">'
            f'<div style="font-size:12px;letter-spacing:2px;color:#38bdf8;font-weight:700">HRM PROJECT · REGRESSION PHASE</div>'
            f'<div style="font-size:30px;font-weight:900;color:#f8fafc;margin-top:2px">Regression Release Command Center</div>'
            f'<div style="font-size:13px;color:#94a3b8;margin-top:6px">5 Teams &nbsp;·&nbsp; Target Release: '
            f'<b style="color:#e2e8f0">{RELEASE_DATE.strftime("%d %b %Y")}</b></div>'
            f'</div>',unsafe_allow_html=True)
    with hc2:
        st.markdown(
            f'<div style="text-align:center;padding-top:8px">'
            f'<div class="mono" style="font-size:38px;font-weight:800;color:{dl_color}">{max(days_left,0)}</div>'
            f'<div style="font-size:11px;color:#94a3b8;letter-spacing:1px;margin-top:-6px">DAYS TO RELEASE</div>'
            f'<span style="background:{os_["bg"]};color:{os_["color"]};border:1px solid {os_["border"]};'
            f'border-radius:20px;padding:3px 14px;font-size:12px;font-weight:700;margin-top:8px;display:inline-block">'
            f'{os_["icon"]} {os_["text"].upper()}</span></div>',unsafe_allow_html=True)

    st.markdown(f'<div style="font-size:11px;color:#475569;margin:6px 0 14px">Last updated: {datetime.now().strftime("%d %b %Y  %H:%M")}</div>',unsafe_allow_html=True)
    if any(t.get("field_warning") for t in all_data):
        st.warning("⚠️ The configured Module field name wasn't recognised by Azure DevOps for one or more teams — everything else loaded fine, but Module data may be missing. Fix it via the sidebar **🔍 Discover Fields** tool.")

    st.markdown("---")

    # ── KPI row — every metric is clickable, shows the underlying items with direct DevOps links ──
    kpi_sets={
        "crit_major": ("🔴 Blocker/Critical/Major Open", len(crit_major_open), crit_major_open, "bugs"),
        "open_all":   ("🐞 Total Open Bugs", len(open_bugs), open_bugs, "bugs"),
        "pending_qa": ("🕵️ Pending QA Verification", len(pending_qa), pending_qa, "bugs"),
        "verified":   ("✅ Verified Closed", len(verified), verified, "bugs"),
        "deferred":   ("📦 Deferred (Later)", len(deferred), deferred, "bugs"),
        "reg_tasks":  ("🧪 Regression Test Progress", f"{task_pct}%", all_tasks, "tasks"),
    }
    m_cols=st.columns(6)
    for col,(key,(label,val,_,_)) in zip(m_cols,kpi_sets.items()):
        with col:
            st.metric(label, val)
            if st.button("View items ↗", key=f"kpi_{key}", width='stretch'):
                st.session_state["quick_filter"] = None if st.session_state.get("quick_filter")==key else key

    qf=st.session_state.get("quick_filter")
    if qf and qf in kpi_sets:
        label,_,items,kind=kpi_sets[qf]
        st.markdown(f'<div style="margin-top:10px;padding:10px 16px;background:#111827;border-left:4px solid #38bdf8;border-radius:8px;font-size:13px;font-weight:700;color:#e2e8f0">{label} — click any row\'s link to open it directly in Azure DevOps</div>',unsafe_allow_html=True)
        if kind=="bugs":
            render_bugs_table(items, height=320, key=f"quick_{qf}")
        else:
            render_tasks_table(items, height=320, key=f"quick_{qf}")
    st.markdown("---")

    # ── Trend + Severity/Module ──
    tc1,tc2=st.columns([1.6,1])
    with tc1:
        st.markdown('<div style="font-size:15px;font-weight:700;color:#f1f5f9;margin-bottom:8px">Bug Burn — Found vs Verified Closed (cumulative)</div>',unsafe_allow_html=True)
        starts=[t["sprint_start"] for t in all_data if t.get("sprint_start")]
        ends=[t["sprint_end"] for t in all_data if t.get("sprint_end")]
        render_burn_chart(all_bugs, min(starts) if starts else None, max(ends) if ends else None)
    with tc2:
        st.markdown('<div style="font-size:15px;font-weight:700;color:#f1f5f9;margin-bottom:8px">Open Bugs by Severity</div>',unsafe_allow_html=True)
        sev_counts=defaultdict(int)
        for b in open_bugs: sev_counts[b["sev_key"]]+=1
        if sev_counts:
            labels=[SEVERITY_STYLE.get(k,SEVERITY_STYLE["_unknown"])["label"] for k in sev_counts]
            colors=[SEVERITY_STYLE.get(k,SEVERITY_STYLE["_unknown"])["color"] for k in sev_counts]
            fig=go.Figure(go.Pie(labels=labels,values=list(sev_counts.values()),hole=0.6,
                                  marker=dict(colors=colors),textfont=dict(color="#0b1120",size=12)))
            fig.update_layout(height=320,margin=dict(l=10,r=10,t=10,b=10),showlegend=True,
                               paper_bgcolor="rgba(0,0,0,0)",font=dict(color="#cbd5e1"))
            fig.add_annotation(text=f"<b>{len(open_bugs)}</b><br>open",showarrow=False,font=dict(size=16,color="#f1f5f9"))
            sev_event=st.plotly_chart(fig,width='stretch',on_select="rerun",key="sev_donut")
            if sev_event and sev_event.get("selection") and sev_event["selection"].get("points"):
                pts=sev_event["selection"]["points"]
                if pts:
                    clicked_label=pts[0].get("label")
                    clicked_key=next((k for k,v in SEVERITY_STYLE.items() if v["label"]==clicked_label),None)
                    if clicked_key:
                        st.caption(f"Showing open bugs · Severity = {clicked_label}")
                        render_bugs_table([b for b in open_bugs if b["sev_key"]==clicked_key],height=260,key="sev_click_tbl")
        else:
            st.success("✅ No open bugs")

    st.markdown("---")

    # ── Module breakdown ──
    st.markdown('<div style="font-size:15px;font-weight:700;color:#f1f5f9;margin-bottom:8px">Open Bugs by Module <span style="font-size:11px;color:#64748b;font-weight:400">(click a bar to drill in)</span></div>',unsafe_allow_html=True)
    mod_counts=defaultdict(int)
    for b in open_bugs: mod_counts[b.get("module") or "Unspecified"]+=1
    if mod_counts:
        mods_sorted=sorted(mod_counts.items(),key=lambda x:x[1],reverse=True)
        fig=go.Figure(go.Bar(x=[c for _,c in mods_sorted],y=[m for m,_ in mods_sorted],orientation="h",
                              marker=dict(color="#38bdf8")))
        fig.update_layout(height=max(260,24*len(mods_sorted)),margin=dict(l=10,r=10,t=10,b=10),
                           plot_bgcolor="rgba(0,0,0,0)",paper_bgcolor="rgba(0,0,0,0)",
                           font=dict(color="#cbd5e1"),xaxis=dict(gridcolor="#1e293b"),
                           yaxis=dict(autorange="reversed"))
        mod_event=st.plotly_chart(fig,width='stretch',on_select="rerun",key="mod_bar")
        if mod_event and mod_event.get("selection") and mod_event["selection"].get("points"):
            pts=mod_event["selection"]["points"]
            if pts:
                clicked_mod=pts[0].get("y")
                if clicked_mod:
                    st.caption(f"Showing open bugs · Module = {clicked_mod}")
                    render_bugs_table([b for b in open_bugs if (b.get("module") or "Unspecified")==clicked_mod],height=260,key="mod_click_tbl")
        if "Unspecified" in mod_counts and mod_counts["Unspecified"]==len(open_bugs):
            st.caption("⚠️ All modules showing 'Unspecified' — check the Module field reference name in the sidebar Field Config / Discover Fields tool.")
    else:
        st.success("✅ No open bugs to break down by module")

    st.markdown("---")

    # ── Regression Testing Effort — actual time spent, not team ranking ──
    st.markdown('<div style="font-size:15px;font-weight:700;color:#f1f5f9;margin-bottom:14px">Regression Testing Effort</div>',unsafe_allow_html=True)
    total_est=sum(t.get("est",0) or 0 for t in all_tasks)
    total_done=sum(t.get("done",0) or 0 for t in all_tasks)
    total_rem=sum(t.get("rem",0) or 0 for t in all_tasks)
    util_pct=round(total_done/total_est*100) if total_est>0 else 0
    overrun_h=max(total_done-total_est,0)

    ec1,ec2=st.columns([1,2])
    with ec1:
        render_readiness_gauge(min(util_pct,100), key="effort_gauge")
        st.markdown(f'<div style="font-size:11px;color:#94a3b8;text-align:center;margin-top:-10px">Hours logged vs estimated'
                    + (f' · <span style="color:#f87171">+{overrun_h:.0f}h over</span>' if overrun_h>0 else '')
                    + '</div>',unsafe_allow_html=True)
    with ec2:
        e1,e2,e3,e4=st.columns(4)
        with e1: st.metric("⏱️ Estimated", f"{total_est:.0f}h")
        with e2: st.metric("✅ Logged", f"{total_done:.0f}h")
        with e3: st.metric("⏳ Remaining", f"{total_rem:.0f}h")
        with e4: st.metric("🧪 Tasks Done", f"{task_pct}%", f"{task_done}/{len(all_tasks)}")

    # Hours by module — estimated vs logged, so leadership sees WHERE time is going
    mod_hours=defaultdict(lambda:{"est":0.0,"done":0.0})
    for t in all_tasks:
        m=t.get("module") or "Unspecified"
        mod_hours[m]["est"]+=t.get("est",0) or 0
        mod_hours[m]["done"]+=t.get("done",0) or 0
    if mod_hours:
        st.markdown('<div style="font-size:13px;color:#94a3b8;margin:14px 0 8px">Hours by Module — Estimated vs Logged</div>',unsafe_allow_html=True)
        mods_sorted=sorted(mod_hours.items(),key=lambda x:x[1]["est"],reverse=True)
        mnames=[m for m,_ in mods_sorted]
        fig=go.Figure()
        fig.add_trace(go.Bar(x=[v["est"] for _,v in mods_sorted],y=mnames,orientation="h",name="Estimated",marker=dict(color="#334155")))
        fig.add_trace(go.Bar(x=[v["done"] for _,v in mods_sorted],y=mnames,orientation="h",name="Logged",marker=dict(color="#38bdf8")))
        fig.update_layout(barmode="overlay",height=max(240,24*len(mnames)),margin=dict(l=10,r=10,t=10,b=10),
                           plot_bgcolor="rgba(0,0,0,0)",paper_bgcolor="rgba(0,0,0,0)",font=dict(color="#cbd5e1"),
                           xaxis=dict(gridcolor="#1e293b",title="Hours"),yaxis=dict(autorange="reversed"),
                           legend=dict(orientation="h",yanchor="bottom",y=1.02,xanchor="left",x=0))
        st.plotly_chart(fig,width='stretch')

    st.markdown("---")

    # ── Drill-down + export ──
    ct,cd=st.columns([5,1])
    with ct:
        st.markdown('<div style="font-size:15px;font-weight:700;color:#f1f5f9">Drill-Down</div>',unsafe_allow_html=True)
    with cd:
        buf=build_excel(all_data)
        st.download_button("📥 Excel",data=buf,file_name=f"regression_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx",
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            key="dl_reg",width='stretch')

    tabs=st.tabs([f"🔴 Blocker/Critical/Major ({len(crit_major_open)})",
                  f"🐞 All Open Bugs ({len(open_bugs)})",
                  f"🕵️ Pending QA Verification ({len(pending_qa)})",
                  f"📦 Deferred ({len(deferred)})",
                  f"🧪 Regression Tasks ({len(all_tasks)})"])

    with tabs[0]: render_bugs_table(sorted(crit_major_open,key=lambda x:(x["sev_tier"], -(x.get("age_days") or 0))),height=380,key="t0")
    with tabs[1]: render_bugs_table(sorted(open_bugs,key=lambda x:x["sev_tier"]),height=420,key="t1")
    with tabs[2]: render_bugs_table(pending_qa,height=380,key="t2")
    with tabs[3]: render_bugs_table(deferred,height=320,key="t3")
    with tabs[4]:
        if not all_tasks: st.info("No regression tasks found — check the tag prefix in sidebar Field Config.")
        else: render_tasks_table(all_tasks,height=420,key="t4")

# ─────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────
def main():
    for k,v in [("use_demo",False),("loaded",False),("all_data",[]),("quick_filter",None),
                ("org_url","https://dev.azure.com/YOUR_ORG"),("project","HRM"),("pat","")]:
        if k not in st.session_state: st.session_state[k]=v

    render_sidebar()

    if not st.session_state["loaded"]:
        if st.session_state.get("use_demo"):
            with st.spinner("Loading demo data…"):
                st.session_state["all_data"]=gen_demo(); st.session_state["loaded"]=True
        elif st.session_state.get("pat") and "YOUR_ORG" not in st.session_state.get("org_url",""):
            prog=st.progress(0,"Connecting to Azure DevOps…"); all_data=[]
            for idx,team in enumerate(TEAMS):
                prog.progress((idx+1)/len(TEAMS),f"Loading {team}…")
                all_data.append(load_team(st.session_state["org_url"], st.session_state["project"],
                                           st.session_state["pat"], team,
                                           st.session_state["module_field"], st.session_state["regression_tag_prefix"]))
            st.session_state["all_data"]=all_data; st.session_state["loaded"]=True; prog.empty()
        else:
            st.markdown(
                '<div style="display:flex;flex-direction:column;align-items:center;justify-content:center;'
                'min-height:70vh;text-align:center">'
                '<div style="font-size:56px;margin-bottom:20px">🎯</div>'
                '<div style="font-size:28px;font-weight:800;color:#f1f5f9;margin-bottom:8px">Regression Release Command Center</div>'
                '<div style="font-size:15px;color:#94a3b8;line-height:1.7">'
                'Configure your Azure DevOps connection in Streamlit Secrets,<br>'
                'or use the sidebar to connect manually.</div></div>',unsafe_allow_html=True)
            _,cc,_=st.columns([3,2,3])
            with cc:
                if st.button("🧪 Load Demo Data",width='stretch'):
                    st.session_state.update({"use_demo":True,"loaded":False}); st.rerun()
            return

    render_dashboard(st.session_state["all_data"])

if __name__=="__main__": main()
