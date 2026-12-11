#!/usr/bin/env python3
"""SG Lab Job Scout - daily collector for molecular biology / immunology lab jobs in Singapore.

Sources
  * MyCareersFuture (Singapore government job portal, public JSON API, salary is mandatory)
  * SuccessFactors RSS feeds: NUS, A*STAR, SingHealth, NHG Health
  * Workday JSON API: NTU (best effort; may block some networks)

Output
  data/jobs.json  - every tracked job (active + recently closed), with enrichment
  data/meta.json  - run log, flash news, salary benchmarks, quick links

Run:  python scraper/scout.py
Optional: set ANTHROPIC_API_KEY to add an AI summary + pros/cons for new jobs.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import re
import statistics
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote

import requests

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "scraper" / "config.json").read_text())
JOBS_FILE = ROOT / "data" / "jobs.json"
META_FILE = ROOT / "data" / "meta.json"
POOL_FILE = ROOT / "data" / "salary_pool.json"

SGT = dt.timezone(dt.timedelta(hours=8))
NOW = dt.datetime.now(SGT)
TODAY = NOW.date().isoformat()

S = requests.Session()
S.headers.update({
    "User-Agent": "Mozilla/5.0 (compatible; SG-Lab-Job-Scout/1.0; personal job tracker)",
    "Accept-Language": "en-SG,en;q=0.9",
})
LOG: list[str] = []


def log(msg: str) -> None:
    print(msg, flush=True)
    LOG.append(msg)


# --------------------------------------------------------------------------- text helpers
def html_to_text(s: str | None) -> str:
    if not s:
        return ""
    s = re.sub(r"(?i)<\s*(br|/p|/div|/li|/h\d|/tr)\s*/?>", "\n", s)
    s = re.sub(r"(?i)<\s*li[^>]*>", "\n• ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\xa0]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n\n", s)
    return s.strip()


def term_regex(words: list[str]) -> list[tuple[str, re.Pattern]]:
    return [(w, re.compile(r"(?<![a-z0-9])" + re.escape(w.lower()))) for w in words]


TERMS = {k: (v["weight"], term_regex(v["words"])) for k, v in CFG["terms"].items()}
TECHS = {k: term_regex(v) for k, v in CFG["techniques"].items()}


def hits(text: str, pats) -> list[str]:
    return [w for w, p in pats if p.search(text)]


# --------------------------------------------------------------------------- employer + role
EMPLOYER_MAP = [
    (r"national university of singapore|^nus\b", "NUS", "University"),
    (r"nanyang technological|^ntu\b", "NTU", "University"),
    (r"duke-nus|duke nus", "Duke-NUS", "University"),
    (r"agency for science|a\*star|a-star", "A*STAR", "Research institute"),
    (r"singapore university of technology|sutd", "SUTD", "University"),
    (r"singapore institute of technology", "SIT", "University"),
    (r"kk women|kkh", "KK Women's and Children's Hospital", "Hospital / healthcare"),
    (r"singapore general hospital|\bsgh\b", "Singapore General Hospital", "Hospital / healthcare"),
    (r"national cancer centre|nccs", "National Cancer Centre Singapore", "Hospital / healthcare"),
    (r"singhealth|singapore health services", "SingHealth", "Hospital / healthcare"),
    (r"national university hospital|nuhs|national university health", "NUHS", "Hospital / healthcare"),
    (r"tan tock seng|nhg|national healthcare group", "NHG Health", "Hospital / healthcare"),
    (r"health sciences authority|\bhsa\b", "Health Sciences Authority", "Government"),
    (r"national environment agency|\bnea\b", "National Environment Agency", "Government"),
    (r"communicable disease|\bcda\b|ncid", "Communicable Diseases Agency / NCID", "Government"),
    (r"defence science|dso national", "DSO National Laboratories", "Government"),
]
SINGHEALTH_CODES = {
    "SGH": "Singapore General Hospital", "KKH": "KK Women's and Children's Hospital", "NCCS": "National Cancer Centre Singapore",
    "NHCS": "National Heart Centre Singapore", "NNI": "National Neuroscience Institute", "SNEC": "Singapore National Eye Centre",
    "SERI": "Singapore Eye Research Institute", "NDCS": "National Dental Centre Singapore", "CGH": "Changi General Hospital",
    "SKH": "Sengkang General Hospital", "DUKENUS": "Duke-NUS", "SHHQ": "SingHealth HQ", "SHP": "SingHealth Polyclinics",
}


def employer_info(name: str) -> tuple[str, str]:
    n = (name or "").lower()
    for pat, short, sector in EMPLOYER_MAP:
        if re.search(pat, n):
            return short, sector
    if re.search(r"recruit|staffing|persol|manpower|\bconsult|talent|executive search|\bresources\b|kelly services|adecco|randstad", n):
        return (name.title() if name.isupper() else name), "Recruitment agency"
    if re.search(r"hospital|clinic|medical|health", n):
        return name.title(), "Hospital / healthcare"
    if re.search(r"universit|college|polytechnic|institute of", n):
        return name.title(), "University"
    if re.search(r"research|institute|laborator", n):
        return name.title(), "Research institute"
    return (name.title() if name.isupper() else name), "Industry"


ROLE_FAMILIES = [
    (r"senior research fellow|senior postdoc", "Senior Research Fellow"),
    (r"research fellow|post-?doc", "Research Fellow / Postdoc"),
    (r"(senior|principal|lead|staff) (research )?scientist|principal investigator", "Senior / Principal Scientist"),
    (r"associate scientist|research associate|research officer|research engineer|research executive", "Research Associate / Officer"),
    (r"research assistant|research technician|lab(oratory)? (assistant|technician)|research coordinator", "Research Assistant / Technician"),
    (r"(medical|lab|laboratory) technologist|lab(oratory)? executive|lab(oratory)? officer|qc (analyst|executive)|analyst", "Lab Technologist / Executive"),
    (r"lab(oratory)? manager|research manager|manager", "Lab / Research Manager"),
    (r"scientist", "Scientist"),
]


def role_family(title: str) -> str:
    t = title.lower()
    for pat, fam in ROLE_FAMILIES:
        if re.search(pat, t):
            return fam
    return "Other lab role"


# --------------------------------------------------------------------------- extraction
MONEY = r"(?:s\$|sgd|\$)\s?(\d{1,3}(?:,\d{3})+|\d{3,6})(?:\.\d+)?\s?(k)?"


def parse_salary(text: str) -> dict | None:
    t = text.lower()
    m = re.search(MONEY + r"\s*(?:-|–|to)\s*(?:s\$|sgd|\$)?\s?(\d{1,3}(?:,\d{3})+|\d{3,6})(?:\.\d+)?\s?(k)?(.{0,25})", t)
    if not m:
        return None
    def num(v, k):
        x = float(v.replace(",", ""))
        return x * 1000 if k else x
    lo, hi = num(m.group(1), m.group(2)), num(m.group(3), m.group(4))
    tail = m.group(5)
    annual = bool(re.search(r"annum|annual|year|p\.a", tail)) or lo > 25000
    if annual:
        lo, hi = lo / 12, hi / 12
    if not (1000 <= lo <= hi <= 40000):
        return None
    return {"min": round(lo), "max": round(hi), "source": "parsed from description" + (" (annual ÷ 12)" if annual else "")}


PHD_RX = re.compile(r"\bph\.?\s?d\b|doctoral degree|doctorate", re.I)
LOWER_DEGREE_RX = re.compile(r"\bbachelor|\bb\.?\s?sc\b|\bmasters?\b|master's|master’s|\bm\.?\s?sc\b|\bdiploma\b|honours|"
                             r"undergraduate degree|\bdegree holders?\b", re.I)
EXCL_TITLE_RX = [re.compile(r"(?<![a-z])" + re.escape(w.lower())) for w in CFG.get("exclude_titles", [])]


def parse_degree(text: str) -> str:
    """Lowest degree the post mentions (= the minimum it accepts)."""
    t = text.lower()
    if re.search(r"\bdiploma\b", t):
        return "Diploma"
    if re.search(r"\bbachelor|\bb\.?\s?sc\b|honours|undergraduate degree|\bdegree holders?\b", t):
        return "Bachelor"
    if re.search(r"\bmasters?\b|\bm\.?\s?sc\b|master's|master’s", t):
        return "Masters"
    if PHD_RX.search(t):
        return "PhD only"
    return "Not stated"


def phd_only(title: str, text: str) -> bool:
    t = title + "\n" + text
    return bool(PHD_RX.search(t)) and not LOWER_DEGREE_RX.search(t)


def blocked_for_candidate(title: str, text: str) -> str | None:
    """Reason a job is closed to the candidate (no PhD), or None."""
    tl = title.lower()
    for rx in EXCL_TITLE_RX:
        if rx.search(tl):
            return "postdoc / research fellow title"
    if CFG.get("exclude_phd_only") and phd_only(title, text):
        return "PhD required"
    return None


def parse_years(text: str) -> int | None:
    m = re.findall(r"(\d{1,2})\s*\+?\s*(?:-\s*\d+\s*)?years?(?:'|’)?\s*(?:of)?\s*(?:relevant |working |research |laboratory |lab |post-?doctoral |industry )?(?:work )?experience", text.lower())
    vals = [int(x) for x in m if 0 < int(x) < 25]
    return min(vals) if vals else None


def parse_contract(text: str, given: str | None) -> str:
    t = text.lower()
    dur = re.search(r"(\d+(?:\.\d)?)[- ]?(?:year|yr)s?\s*(?:renewable\s*)?(?:contract|appointment|term|position)", t)
    dur2 = re.search(r"(?:contract|appointment) (?:of|for) (\d+(?:\.\d)?)\s*(?:year|month)s?", t)
    d = dur.group(1) + "-year" if dur else (dur2.group(0) if dur2 else "")
    kind = given or ("Contract" if re.search(r"contract|fixed[- ]term|grant[- ]funded|project[- ]based", t) else
                     "Permanent" if re.search(r"permanent", t) else "Not stated")
    return f"{kind} ({d})" if d and kind != "Permanent" else kind


def score_job(title: str, text: str) -> dict:
    tl, xl = title.lower(), (title + "\n" + text).lower()
    s, why = 0.0, []
    w, p = TERMS["title_boost"]; h = hits(tl, p)
    if h: s += w; why.append("lab title")
    w, p = TERMS["immunology"]; h_im = hits(xl, p); ti = hits(tl, p)
    s += w * min(len(h_im), 3) + (w if ti else 0)
    w, p = TERMS["molecular"]; h_mol = hits(xl, p); s += w * min(len(h_mol), 5)
    w, p = TERMS["handson"]; h_ho = hits(xl, p); s += w * min(len(h_ho), 3)
    w, p = TERMS["negative"]; neg = hits(tl, p); s += w * min(len(neg), 1)
    w, p = TERMS["computational"]; comp = hits(tl, p); s += w * min(len(comp), 1)
    focus = []
    if h_im: focus.append("Immunology")
    if re.search(r"molecular|crispr|cloning|pcr|gene editing|genomic", xl): focus.append("Molecular biology")
    if re.search(r"cell biolog|cell culture|stem cell|organoid", xl): focus.append("Cell biology")
    if re.search(r"virolog|microbiolog|infectious|pathogen", xl): focus.append("Infection / microbiology")
    if re.search(r"cancer|tumou?r|oncolog", xl): focus.append("Cancer biology")
    if re.search(r"bioprocess|gmp|manufactur", xl): focus.append("Bioprocess / GMP")
    hands = len(h_ho) + len([1 for k in ("cell culture", "pcr", "western blot", "elisa", "flow cytometr", "mice", "assay") if k in xl])
    return {
        "score": round(s, 1),
        "immuno_terms": h_im[:8],
        "focus": focus or ["General life science"],
        "hands_on": "High" if hands >= 5 else "Medium" if hands >= 2 else "Low",
        "excluded_by": neg + comp,
        "has_bio": bool(h_im) or len(h_mol) >= 3,
    }


def techniques(text: str) -> list[str]:
    xl = text.lower()
    return [k for k, pats in TECHS.items() if hits(xl, pats)]


# --------------------------------------------------------------------------- sources
def get(url, **kw):
    for attempt in range(3):
        try:
            r = S.get(url, timeout=20, **kw)
            if r.status_code == 429:
                time.sleep(5 * (attempt + 1)); continue
            return r
        except requests.RequestException as e:
            last = e; time.sleep(2)
    raise RuntimeError(f"GET failed {url}")


class SourceDown(Exception):
    pass


def probe(url: str, name: str) -> None:
    """One quick request; raise SourceDown if the site does not answer properly."""
    try:
        r = S.get(url, timeout=20)
    except requests.RequestException as e:
        raise SourceDown(f"{name} did not answer ({type(e).__name__})")
    if r.status_code != 200:
        raise SourceDown(f"{name} answered HTTP {r.status_code}")


def fetch_mcf() -> list[dict]:
    probe("https://api.mycareersfuture.gov.sg/v2/jobs?search=immunology&limit=1", "MyCareersFuture")
    out = {}
    for q in CFG["mcf_queries"]:
        try:
            for page in range(3):
                url = f"https://api.mycareersfuture.gov.sg/v2/jobs?search={quote(q)}&limit=100&page={page}&sortBy=new_posting_date"
                d = get(url).json()
                res = d.get("results", [])
                for j in res:
                    out[j["uuid"]] = j
                if len(res) < 100:
                    break
                time.sleep(0.4)
        except Exception as e:  # noqa
            log(f"  ! MCF query '{q}' failed: {e}")
        time.sleep(0.3)
    log(f"MyCareersFuture: {len(out)} unique postings from {len(CFG['mcf_queries'])} searches")
    jobs = []
    for j in out.values():
        md, sal = j.get("metadata", {}), j.get("salary") or {}
        comp = j.get("postedCompany") or {}
        hire = j.get("hiringCompany") or {}
        emp_name = (hire or {}).get("name") or comp.get("name", "")
        cats = [c["category"] for c in j.get("categories", [])]
        salary = None
        if sal.get("minimum") and not md.get("isHideSalary"):
            lo, hi = sal["minimum"], sal.get("maximum") or sal["minimum"]
            stype = (sal.get("type") or {}).get("salaryType", "Monthly")
            if stype == "Annually":
                lo, hi = lo / 12, hi / 12
            if stype in ("Monthly", "Annually"):
                salary = {"min": round(lo), "max": round(hi), "source": "stated on MyCareersFuture"}
            else:
                salary = {"min": lo, "max": hi, "unit": stype.lower(), "source": "stated on MyCareersFuture"}
        jobs.append({
            "id": "mcf-" + j["uuid"],
            "source": "MyCareersFuture",
            "title": j.get("title", "").strip(),
            "employer_raw": emp_name,
            "url": md.get("jobDetailsUrl") or f"https://www.mycareersfuture.gov.sg/job/{j['uuid']}",
            "api_url": f"https://api.mycareersfuture.gov.sg/v2/jobs/{j['uuid']}",
            "description": html_to_text(j.get("description")),
            "posted": md.get("newPostingDate") or md.get("originalPostingDate"),
            "original_posted": md.get("originalPostingDate"),
            "expiry": md.get("expiryDate"),
            "salary": salary,
            "employment_type": ", ".join(e["employmentType"] for e in j.get("employmentTypes", [])) or None,
            "position_level": ", ".join(p["position"] for p in j.get("positionLevels", [])) or None,
            "min_years": j.get("minimumYearsExperience"),
            "applications": md.get("totalNumberJobApplication"),
            "views": md.get("totalNumberView") or md.get("totalNumberOfView"),
            "vacancies": j.get("numberOfVacancies"),
            "skills": [s["skill"] for s in j.get("skills", [])][:15],
            "categories": cats,
            "location": ", ".join(filter(None, [(j.get("address") or {}).get("building"), (j.get("address") or {}).get("street")])) or None,
            "district": ((j.get("address") or {}).get("districts") or [{}])[0].get("location"),
        })
    return jobs


def fetch_sf_rss(portal: dict) -> list[dict]:
    probe(f"{portal['base']}/services/rss/job/?locale=en_GB&keywords=(immunology)", portal["name"])
    out = {}
    for q in CFG["portal_queries"]:
        url = f"{portal['base']}/services/rss/job/?locale=en_GB&keywords=({quote(q)})"
        try:
            r = get(url)
            root = ET.fromstring(r.content)
            for it in root.findall(".//item"):
                link = (it.findtext("link") or "").split("?")[0]
                m = re.search(r"/(\d{5,})/?$", link)
                jid = m.group(1) if m else hashlib.md5(link.encode()).hexdigest()[:12]
                out[jid] = (it, link)
        except Exception as e:  # noqa
            log(f"  ! {portal['name']} query '{q}' failed: {e}")
        time.sleep(0.4)
    log(f"{portal['name']}: {len(out)} unique postings")
    jobs = []
    for jid, (it, link) in out.items():
        title = (it.findtext("title") or "").strip()
        loc = ""
        m = re.match(r"^(.*?)\s*\(([^()]*\bSG)\)\s*$", title)
        if m:
            title, loc = m.group(1).strip(), m.group(2)
        emp = portal["employer"]
        if portal["employer"] == "SingHealth":
            code = re.search(r"singhealth\.com\.sg/([A-Z]+)/job", link)
            if code:
                emp = SINGHEALTH_CODES.get(code.group(1), f"SingHealth ({code.group(1)})")
        pub = it.findtext("pubDate")
        try:
            posted = dt.datetime.strptime(pub.strip()[:16], "%a, %d %b %Y").date().isoformat()
        except Exception:  # noqa
            posted = None
        desc = html_to_text(it.findtext("description"))
        jobs.append({
            "id": f"{portal['employer'].lower().replace('*', '').replace(' ', '')}-{jid}",
            "source": portal["name"], "title": title, "employer_raw": emp, "url": link,
            "description": desc, "posted": posted, "expiry": None, "salary": None,
            "employment_type": None, "location": loc or None,
        })
    return jobs


def fetch_workday(wd: dict) -> list[dict]:
    api = f"{wd['host']}/wday/cxs/{wd['tenant']}/{wd['site']}"
    seen, jobs = {}, []
    for q in CFG["portal_queries"][:12]:
        try:
            r = S.post(api + "/jobs", json={"limit": 20, "offset": 0, "searchText": q, "appliedFacets": {}}, timeout=30)
            if r.status_code != 200:
                log(f"  ! {wd['name']} returned HTTP {r.status_code}; skipping this source today")
                return []
            for p in r.json().get("jobPostings", []):
                seen[p["externalPath"]] = p
        except Exception as e:  # noqa
            log(f"  ! {wd['name']} failed: {e}"); return []
        time.sleep(0.5)
    log(f"{wd['name']}: {len(seen)} unique postings")
    for path, p in seen.items():
        title = p.get("title", "")
        pre = score_job(title, "")
        if pre["excluded_by"]:
            continue
        desc, posted = "", None
        try:
            d = S.get(api + path, timeout=30).json().get("jobPostingInfo", {})
            desc = html_to_text(d.get("jobDescription"))
            posted = d.get("startDate")
        except Exception:  # noqa
            pass
        jobs.append({
            "id": f"{wd['tenant']}-" + path.rsplit("_", 1)[-1], "source": wd["name"], "title": title,
            "employer_raw": wd["employer"], "url": f"{wd['host']}/{wd['site']}{path}", "description": desc,
            "posted": posted, "expiry": None, "salary": None, "employment_type": None,
            "location": p.get("locationsText"),
        })
        time.sleep(0.3)
    return jobs


# --------------------------------------------------------------------------- still-open checks
def still_open(job: dict) -> bool | None:
    """Return True/False if we can tell, None if unknown."""
    try:
        if job["source"] == "MyCareersFuture":
            r = get(job["api_url"])
            if r.status_code == 404:
                return False
            j = r.json(); md = j.get("metadata", {})
            status = ((j.get("status") or {}).get("jobStatus") or "").lower()
            exp = md.get("expiryDate")
            if "closed" in status or (exp and exp[:10] < TODAY):
                return False
            return True
        r = S.get(job["url"], timeout=30, allow_redirects=True)
        if r.status_code == 404:
            return False
        if r.status_code == 200:
            txt = r.text.lower()
            if "no longer available" in txt or "job not found" in txt or "has expired" in txt or "/search/" in r.url:
                return False
            return True
    except Exception:  # noqa
        return None
    return None


# --------------------------------------------------------------------------- AI enrichment (optional)
def llm_enrich(job: dict) -> dict | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    prompt = (
        "You help a molecular biologist with immunology interest find hands-on wet-lab jobs in Singapore. "
        "Read the job post and reply with JSON only, keys: summary (2 short sentences), duties (3-5 short items), "
        "must_have (3-5 short items), pros (2-4 short items), cons (2-4 short items), "
        "fit (one of: Strong, Good, Partial, Weak) and fit_reason (1 sentence). Base every item on the post text; "
        "do not invent salary or facts.\n\n"
        f"TITLE: {job['title']}\nEMPLOYER: {job['employer']}\nSALARY: {job.get('salary')}\n"
        f"POST:\n{job['description'][:7000]}"
    )
    try:
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": CFG["llm_model"], "max_tokens": 900, "messages": [{"role": "user", "content": prompt}]},
            timeout=90,
        )
        r.raise_for_status()
        txt = r.json()["content"][0]["text"]
        txt = txt[txt.find("{"): txt.rfind("}") + 1]
        out = json.loads(txt)
        out["model"] = CFG["llm_model"]; out["date"] = TODAY
        return out
    except Exception as e:  # noqa
        log(f"  ! AI enrichment failed for {job['id']}: {e}")
        return None


# --------------------------------------------------------------------------- benchmarks
def pct(vals, q):
    vals = sorted(vals)
    if not vals:
        return None
    k = (len(vals) - 1) * q
    f = int(k); c = min(f + 1, len(vals) - 1)
    return round(vals[f] + (vals[c] - vals[f]) * (k - f))


def build_benchmarks(pool: dict) -> dict:
    fams: dict[str, list[float]] = {}
    for rec in pool.values():
        fams.setdefault(rec["family"], []).append(rec["mid"])
    bm = {}
    for fam, v in fams.items():
        bm[fam] = {"n": len(v), "p25": pct(v, .25), "median": pct(v, .5), "p75": pct(v, .75),
                   "min": round(min(v)), "max": round(max(v))}
    return bm


# --------------------------------------------------------------------------- pros / cons
def rule_pros_cons(j: dict, bm: dict) -> tuple[list[str], list[str]]:
    pros, cons = [], []
    s, c = j.get("salary"), j.get("salary_compare")
    if c and c.get("diff_pct") is not None:
        if c["diff_pct"] >= 10:
            pros.append(f"Pay is about {c['diff_pct']}% above the median for {j['role_family']} posts")
        elif c["diff_pct"] <= -10:
            cons.append(f"Pay is about {abs(c['diff_pct'])}% below the median for {j['role_family']} posts")
    if not s:
        cons.append("Salary is not stated in the post")
    if "Immunology" in j["focus"]:
        pros.append("Immunology focus")
    if j["hands_on"] == "High":
        pros.append("Strong hands-on wet-lab content")
    elif j["hands_on"] == "Low":
        cons.append("Little hands-on lab work is mentioned")
    if len(j["techniques"]) >= 4:
        pros.append("Broad technique exposure: " + ", ".join(j["techniques"][:4]))
    ct = (j.get("contract") or "").lower()
    if "permanent" in ct or "full time" in ct:
        pros.append("Permanent / full-time role")
    if "contract" in ct or "temporary" in ct:
        cons.append(f"{j['contract']} – check renewal and grant funding")
    apps = j.get("applications")
    if isinstance(apps, int):
        if apps >= 100:
            cons.append(f"High competition: {apps} applications already")
        elif apps <= 15:
            pros.append(f"Low competition so far: {apps} applications")
    if j["degree"] == "Masters":
        cons.append("Asks for at least a Master's degree")
    elif j["degree"] in ("Bachelor", "Diploma"):
        pros.append(f"Open to {j['degree']} holders")
    if PHD_RX.search(j["description"]):
        cons.append("Mentions PhD (preferred or alternative) – check the exact wording")
    if j.get("min_years") and j["min_years"] >= 5:
        cons.append(f"Needs about {j['min_years']}+ years of experience")
    if "Animal work (in vivo)" in j["techniques"]:
        cons.append("Includes animal work (in vivo) – note if this matters to you")
    if j["sector"] in ("University", "Research institute"):
        pros.append("Academic / institute setting: publications and training")
    elif j["sector"] == "Industry":
        pros.append("Industry setting: often better pay progression")
    return pros[:6], cons[:6]


# --------------------------------------------------------------------------- main
def norm_title(t: str) -> str:
    t = re.sub(r"\(.*?\)", " ", t.lower())
    return re.sub(r"[^a-z]+", " ", t).strip()


def main() -> int:
    started = time.time()
    log(f"Run started {NOW.isoformat(timespec='minutes')} SGT")
    old = {j["id"]: j for j in json.loads(JOBS_FILE.read_text())} if JOBS_FILE.exists() else {}
    pool = json.loads(POOL_FILE.read_text()) if POOL_FILE.exists() else {}

    raw: list[dict] = []
    down_sources: set[str] = set()
    source_counts = {}
    for fn, arg, name in ([(fetch_mcf, None, "MyCareersFuture")] +
                          [(fetch_sf_rss, p, p["name"]) for p in CFG["portals"]] +
                          [(fetch_workday, w, w["name"]) for w in CFG["workday"]]):
        status = "ok"
        try:
            got = fn(arg) if arg else fn()
        except SourceDown as e:
            log(f"  ! {e} – skipped today; its jobs are kept from the last good run"); got = []; status = "down"
        except Exception as e:  # noqa
            log(f"  ! source {name} failed completely: {e}"); got = []; status = "down"
        if status == "ok" and not got and any(name in l and "failed" in l for l in LOG):
            status = "down"
        if status == "down":
            down_sources.add(name)
        source_counts[name] = {"fetched": len(got), "status": status}
        raw.extend(got)

    # enrich + filter
    kept: dict[str, dict] = {}
    removed_phd: dict[str, int] = {}
    # drop jobs tracked earlier that the current rules no longer allow (e.g. postdoc / PhD-only)
    for jid in list(old):
        v = old[jid]
        sc0 = score_job(v["title"], v.get("description", ""))
        if (blocked_for_candidate(v["title"], v.get("description", "")) or sc0["excluded_by"]
                or not sc0["has_bio"] or sc0["score"] < CFG["min_score"]):
            old.pop(jid)
            continue
        # refresh labels with the current rules (matters when a source is down and the job is carried over)
        v.update({"score": sc0["score"], "focus": sc0["focus"], "hands_on": sc0["hands_on"],
                  "role_family": role_family(v["title"]), "degree": parse_degree(v.get("description", "")),
                  "techniques": techniques(v["title"] + "\n" + v.get("description", ""))})
    pool = {k: v for k, v in pool.items() if not blocked_for_candidate(v.get("title", ""), "")}
    for j in raw:
        emp, sector = employer_info(j.get("employer_raw", ""))
        j["employer"], j["sector"] = emp, sector
        sc = score_job(j["title"], j["description"])
        fam = role_family(j["title"])
        # salary pool for benchmarks: every MCF science/lab post with a salary, even if not kept
        blocked = blocked_for_candidate(j["title"], j["description"])
        if j["source"] == "MyCareersFuture" and j.get("salary") and not j["salary"].get("unit") and not sc["excluded_by"] and sc["has_bio"] and not blocked and \
                (any("Sciences" in c or "Healthcare" in c for c in j.get("categories", [])) or sc["score"] >= CFG["min_score"]):
            pool[j["id"]] = {"family": fam, "mid": (j["salary"]["min"] + j["salary"]["max"]) / 2, "seen": TODAY,
                             "title": j["title"][:80], "employer": emp}
        if sc["excluded_by"] or not sc["has_bio"] or sc["score"] < CFG["min_score"]:
            continue
        if blocked:
            removed_phd[blocked] = removed_phd.get(blocked, 0) + 1
            continue
        txt = j["title"] + "\n" + j["description"]
        if not j.get("salary"):
            j["salary"] = parse_salary(j["description"])
        j.update({
            "score": sc["score"], "focus": sc["focus"], "hands_on": sc["hands_on"], "immuno_terms": sc["immuno_terms"],
            "role_family": fam, "techniques": techniques(txt), "degree": parse_degree(j["description"]),
            "contract": parse_contract(j["description"], j.get("employment_type")),
        })
        if j.get("min_years") is None:
            j["min_years"] = parse_years(j["description"])
        source_counts[j["source"]]["kept"] = source_counts[j["source"]].get("kept", 0) + 1
        kept[j["id"]] = j

    # merge MCF duplicates of portal posts (same employer + same normalised title, unique match only)
    by_key: dict[tuple, list[str]] = {}
    for jid, j in kept.items():
        by_key.setdefault((j["employer"], norm_title(j["title"])), []).append(jid)
    for key, ids in by_key.items():
        mcf = [i for i in ids if i.startswith("mcf-")]
        oth = [i for i in ids if not i.startswith("mcf-")]
        if len(mcf) == 1 and len(oth) == 1:
            a, b = kept[oth[0]], kept.pop(mcf[0])
            a["also_on"] = [{"source": b["source"], "url": b["url"]}]
            for f in ("salary", "applications", "views", "expiry", "min_years", "skills", "vacancies"):
                if b.get(f) and not a.get(f):
                    a[f] = b[f]

    # drop exact reposts (same source + employer + title + salary)
    seen_rep = {}
    for jid in sorted(kept):
        j = kept[jid]
        k = (j["source"], j["employer"], j["title"].lower().strip(), json.dumps(j.get("salary"), sort_keys=True))
        if k in seen_rep:
            kept.pop(jid)
        else:
            seen_rep[k] = jid

    # prune salary pool (180 days) and build benchmarks
    cutoff = (NOW.date() - dt.timedelta(days=180)).isoformat()
    pool = {k: v for k, v in pool.items() if v["seen"] >= cutoff}
    bm = build_benchmarks(pool)

    # merge with history
    new_ids, closed_today, reopened = [], [], []
    jobs: dict[str, dict] = {}
    for jid, j in kept.items():
        prev = old.get(jid)
        j["first_seen"] = prev["first_seen"] if prev else TODAY
        j["last_seen"] = TODAY
        j["active"] = True
        j["last_checked"] = TODAY
        if prev and prev.get("ai") and prev.get("description") == j["description"]:
            j["ai"] = prev["ai"]
        if prev and not prev.get("active"):
            reopened.append(jid)
        if not prev:
            new_ids.append(jid)
        jobs[jid] = j

    # jobs we had before but did not see today -> verify they are still open
    checks, check_deadline = 0, time.time() + 8 * 60
    for jid, prev in old.items():
        if jid in jobs:
            continue
        if not prev.get("active"):
            if prev.get("closed_on", TODAY) >= (NOW.date() - dt.timedelta(days=CFG["keep_closed_days"])).isoformat():
                jobs[jid] = prev
            continue
        if prev["source"] in down_sources:      # source is down today: keep as it was
            jobs[jid] = prev
            continue
        state = None
        if checks < 120 and time.time() < check_deadline:
            state = still_open(prev); checks += 1; time.sleep(0.3)
        if state is True or (state is None and prev.get("last_seen", TODAY) >= (NOW.date() - dt.timedelta(days=3)).isoformat()):
            prev["last_checked"] = TODAY
            if state is True:
                prev["last_seen"] = TODAY
            jobs[jid] = prev
        else:
            prev["active"] = False
            prev["closed_on"] = TODAY
            closed_today.append(jid)
            jobs[jid] = prev
    # expired by date
    for j in jobs.values():
        if j.get("active") and j.get("expiry") and j["expiry"][:10] < TODAY:
            j["active"] = False; j["closed_on"] = TODAY; closed_today.append(j["id"])

    # salary comparison + pros/cons + optional AI
    llm_calls = 0
    for j in jobs.values():
        fam_bm = bm.get(j["role_family"])
        s = j.get("salary")
        if fam_bm and fam_bm["n"] >= 3:
            comp = {"family": j["role_family"], **fam_bm}
            if s and not s.get("unit"):
                mid = (s["min"] + s["max"]) / 2
                comp["diff_pct"] = round((mid - fam_bm["median"]) / fam_bm["median"] * 100)
                comp["label"] = ("Above market" if comp["diff_pct"] >= 10 else
                                 "Below market" if comp["diff_pct"] <= -10 else "Around market")
            else:
                comp["label"] = "Not stated – typical range shown"
            j["salary_compare"] = comp
        else:
            j["salary_compare"] = None
        j["pros"], j["cons"] = rule_pros_cons(j, bm)
        if j.get("active") and not j.get("ai") and llm_calls < CFG["max_llm_calls_per_run"] and os.environ.get("ANTHROPIC_API_KEY"):
            ai = llm_enrich(j); llm_calls += 1
            if ai:
                j["ai"] = ai

    # flash news
    active = [j for j in jobs.values() if j.get("active")]
    soon = sorted([j for j in active if j.get("expiry") and j["expiry"][:10] <= (NOW.date() + dt.timedelta(days=7)).isoformat()],
                  key=lambda x: x["expiry"])
    new_sorted = sorted([jobs[i] for i in new_ids], key=lambda x: -x["score"])
    news = []
    if old:
        news.append({"type": "summary", "text": f"{len(new_ids)} new job(s) today, {len(closed_today)} closed, {len(active)} open in total."})
    else:
        news.append({"type": "summary", "text": f"First run: {len(active)} matching open jobs found."})
    for name in sorted(down_sources):
        news.append({"type": "summary", "text": f"{name} did not answer today – its jobs are shown from the last good run."})
    for j in new_sorted[:8]:
        if old:
            news.append({"type": "new", "id": j["id"], "text": f"NEW: {j['title']} – {j['employer']}"})
    for j in [x for x in new_sorted if "Immunology" in x["focus"]][:3]:
        news.append({"type": "immuno", "id": j["id"], "text": f"Immunology: {j['title']} – {j['employer']}"})
    for j in soon[:5]:
        news.append({"type": "closing", "id": j["id"], "text": f"Closing {j['expiry'][:10]}: {j['title']} – {j['employer']}"})
    for jid in reopened[:3]:
        news.append({"type": "reopened", "id": jid, "text": f"Re-opened: {jobs[jid]['title']} – {jobs[jid]['employer']}"})

    # write
    out = sorted(jobs.values(), key=lambda x: (not x.get("active"), -(x.get("score") or 0)))
    for j in out:
        j.pop("employer_raw", None)
        j["description"] = j["description"][:12000]
    JOBS_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    POOL_FILE.write_text(json.dumps(pool, ensure_ascii=False))
    meta = {
        "updated": NOW.isoformat(timespec="minutes"), "today": TODAY,
        "counts": {"active": len(active), "new_today": len(new_ids), "closed_today": len(closed_today),
                   "tracked": len(out), "ai_enriched_this_run": llm_calls},
        "new_ids": new_ids, "closed_ids": closed_today, "news": news,
        "sources": source_counts, "removed_for_degree": removed_phd, "benchmarks": bm, "salary_pool_size": len(pool),
        "quick_links": CFG["quick_links"], "run_seconds": round(time.time() - started), "log": LOG[-60:],
        "ai_enabled": bool(os.environ.get("ANTHROPIC_API_KEY")),
    }
    META_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    log(f"Done: {len(active)} active, {len(new_ids)} new, {len(closed_today)} closed, {len(pool)} salary samples, {round(time.time()-started)} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
