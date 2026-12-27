"""Rule-based analysis for Career (ADR 0016): skills, stipend, work mode, duration, eligibility and deadline
read from a job description; matching with reasons; profile review; documents built only from the owner's
own facts; and the check that refuses a draft claiming skills or experience the profile does not have.

No model is used here, so nothing can be invented. Anything not found is None and shown as "not given".
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from jarvis.modules.career.linkedin import experience_years, graduation_year

# Skill → the words that mean it. Kept small and explainable; the owner's own skills are always matched
# by name too.
SKILLS: dict[str, tuple[str, ...]] = {
    "Python": ("python",),
    "Java": ("java",),
    "JavaScript": ("javascript", "js"),
    "TypeScript": ("typescript",),
    "C++": ("c\\+\\+", "cpp"),
    "C": ("c programming", "c language"),
    "C#": ("c#", "\\.net", "dotnet"),
    "Go": ("golang",),
    "Rust": ("rust",),
    "Kotlin": ("kotlin",),
    "Swift": ("swift",),
    "PHP": ("php",),
    "Ruby": ("ruby", "rails"),
    "SQL": ("sql", "mysql", "postgresql", "postgres", "sqlite"),
    "NoSQL": ("nosql", "mongodb", "dynamodb", "cassandra"),
    "HTML/CSS": ("html", "css", "tailwind"),
    "React": ("react", "react\\.js", "reactjs", "next\\.js", "nextjs"),
    "Angular": ("angular",),
    "Vue": ("vue", "vue\\.js"),
    "Node.js": ("node\\.js", "nodejs", "node", "express"),
    "Django": ("django",),
    "Flask": ("flask",),
    "FastAPI": ("fastapi",),
    "Spring": ("spring boot", "spring"),
    "REST APIs": ("rest api", "rest apis", "restful", "api design"),
    "GraphQL": ("graphql",),
    "Git": ("git", "github", "gitlab", "version control"),
    "Linux": ("linux", "unix", "bash", "shell scripting"),
    "Docker": ("docker", "containers"),
    "Kubernetes": ("kubernetes", "k8s"),
    "AWS": ("aws", "amazon web services"),
    "Azure": ("azure",),
    "GCP": ("gcp", "google cloud"),
    "CI/CD": ("ci/cd", "continuous integration", "github actions", "jenkins"),
    "Testing": ("unit testing", "test automation", "pytest", "jest", "selenium", "qa testing"),
    "Data structures & algorithms": ("data structures", "algorithms", "dsa"),
    "Machine learning": ("machine learning", "ml"),
    "Deep learning": ("deep learning", "neural networks"),
    "NLP": ("nlp", "natural language processing"),
    "LLMs": ("llm", "llms", "large language models", "generative ai", "genai", "prompt engineering"),
    "Computer vision": ("computer vision", "opencv"),
    "PyTorch": ("pytorch",),
    "TensorFlow": ("tensorflow", "keras"),
    "scikit-learn": ("scikit-learn", "sklearn"),
    "Pandas": ("pandas",),
    "NumPy": ("numpy",),
    "Data analysis": ("data analysis", "data analytics", "analytics"),
    "Statistics": ("statistics", "statistical"),
    "Excel": ("excel", "spreadsheets", "google sheets"),
    "Power BI": ("power bi", "powerbi"),
    "Tableau": ("tableau",),
    "Data visualisation": ("data visualisation", "data visualization", "dashboards"),
    "Android": ("android",),
    "iOS": ("ios",),
    "Flutter": ("flutter", "dart"),
    "Figma": ("figma",),
    "UI/UX design": ("ui/ux", "ux design", "ui design", "user research", "wireframing", "prototyping"),
    "Product management": ("product management", "product manager", "roadmap"),
    "Digital marketing": ("digital marketing", "performance marketing", "google ads"),
    "SEO": ("seo", "search engine optimisation", "search engine optimization"),
    "Social media": ("social media",),
    "Content writing": ("content writing", "copywriting", "technical writing", "blogging"),
    "Sales": ("sales", "business development", "lead generation"),
    "Finance": ("financial analysis", "financial modelling", "financial modeling", "accounting"),
    "Research": ("research",),
    "Communication": ("communication", "written and verbal", "presentation skills"),
    "Teamwork": ("teamwork", "collaboration", "team player"),
    "Leadership": ("leadership", "led a team", "mentoring"),
    "Problem solving": ("problem solving", "problem-solving", "analytical skills"),
    "Project management": ("project management", "agile", "scrum", "jira"),
    "Cybersecurity": ("cybersecurity", "security", "penetration testing", "owasp"),
}
_PATTERNS = {
    skill: re.compile(r"(?<![\w+#])(?:" + "|".join(words) + r")(?![\w+#])", re.I)
    for skill, words in SKILLS.items()
}
SOFT = {"Communication", "Teamwork", "Leadership", "Problem solving", "Research"}

INTERN = re.compile(r"\b(intern|internship|trainee|apprentice|co-?op|summer analyst)\b", re.I)
UNPAID = re.compile(r"\b(unpaid|no stipend|without stipend|volunteer(?:ing)? role)\b", re.I)
REMOTE = re.compile(r"\b(remote|work from home|wfh|anywhere)\b", re.I)
HYBRID = re.compile(r"\bhybrid\b", re.I)
ONSITE = re.compile(r"\b(on-?site|in-?office|in office|work from office|wfo)\b", re.I)
DURATION = re.compile(r"\b(\d{1,2})(?:\s*(?:-|to|\u2013)\s*(\d{1,2}))?[\s-]*(months?|weeks?)\b", re.I)
_CUR = {
    "₹": "INR",
    "rs": "INR",
    "rs.": "INR",
    "inr": "INR",
    "$": "USD",
    "usd": "USD",
    "€": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "gbp": "GBP",
}
MONEY = re.compile(
    r"(₹|rs\.?|inr|\$|usd|€|eur|£|gbp)\s?(\d[\d,]*(?:\.\d+)?)\s*(lakh|lpa|k|l)?(?![a-z])"
    r"(?:\s*(?:-|\u2013|to)\s*(?:₹|rs\.?|inr|\$|usd|€|eur|£|gbp)?\s?(\d[\d,]*(?:\.\d+)?)\s*(lakh|lpa|k|l)?(?![a-z]))?"
    r"(?:\s*(?:/|per|a|an)\s*(month|mo|year|yr|annum|week|hour|hr))?",
    re.I,
)
STIPEND_WORD = re.compile(r"\b(stipend|salary|compensation|pay|ctc|remuneration)\b", re.I)
DEGREES = {
    "B.Tech/B.E.": r"b\.?\s?tech|b\.?\s?e\.?(?=\W)|bachelor of (?:technology|engineering)",
    "B.Sc": r"b\.?\s?sc|bachelor of science",
    "BCA": r"\bbca\b",
    "B.Com": r"b\.?\s?com\b",
    "BBA": r"\bbba\b",
    "B.A.": r"\bb\.a\.|bachelor of arts",
    "M.Tech/M.E.": r"m\.?\s?tech|master of (?:technology|engineering)",
    "M.Sc": r"m\.?\s?sc|master of science",
    "MCA": r"\bmca\b",
    "MBA": r"\bmba\b|master of business",
    "PhD": r"\bph\.?\s?d\b|doctorate",
    "Bachelor's": r"bachelor'?s|undergraduate|\bug\b",
    "Master's": r"master'?s|postgraduate|\bpg\b",
}
_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    )
}
DEADLINE = re.compile(
    r"(?:apply by|deadline|last date(?: to apply)?|applications? close[sd]?(?: on)?|closing date)"
    r"\s*[:\-\u2013]?\s*"
    r"(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3,9})\.?,?\s+(\d{4})",
    re.I,
)
DEADLINE_ISO = re.compile(r"(?:apply by|deadline|last date|close[sd]?)\D{0,12}(\d{4})-(\d{2})-(\d{2})", re.I)
ELIGIBLE = re.compile(
    r"(eligib|currently (?:pursuing|enrolled)|pursuing|final[- ]year|pre-final|graduat|batch|class of|"
    r"degree in|students? (?:of|in|from)|cgpa|gpa|percentage|must be|should be|open to)",
    re.I,
)


def skills_in(text: str, extra: list[str] | None = None) -> list[str]:
    """Skills named in the text: the vocabulary plus the owner's own skill names (whole words)."""
    found = [s for s, p in _PATTERNS.items() if p.search(text or "")]
    for name in extra or []:
        n = name.strip()
        whole = r"(?<![\w+#])" + re.escape(n) + r"(?![\w+#])"
        if n and n not in found and len(n) > 1 and re.search(whole, text or "", re.I):
            found.append(n)
    return found


def canonical(skills: list[str]) -> set[str]:
    """The vocabulary names behind the owner's skill names (e.g. "PostgreSQL" → SQL), plus the names."""
    out = {s.strip().lower() for s in skills if s.strip()}
    for s in skills:
        out.update(k.lower() for k in skills_in(s))
    return out


def _amount(num: str, unit: str | None) -> float:
    v = float(num.replace(",", ""))
    u = (unit or "").lower()
    if u == "k":
        v *= 1_000
    elif u in ("l", "lakh", "lpa"):
        v *= 100_000
    return v


def stipend_from_text(text: str) -> dict[str, Any] | None:
    """The first amount near a pay word. Returns None when no amount is stated (never guessed)."""
    if not text:
        return None
    for m in MONEY.finditer(text):
        around = text[max(0, m.start() - 80) : m.end() + 40]
        if not STIPEND_WORD.search(around):
            continue
        cur = _CUR.get(m.group(1).lower().rstrip("."), _CUR.get(m.group(1).lower(), "INR"))
        low = _amount(m.group(2), m.group(3))
        high = _amount(m.group(4), m.group(5)) if m.group(4) else None
        per = (m.group(6) or "").lower()
        unit = (m.group(3) or "").lower()
        period = (
            "month"
            if per in ("month", "mo")
            else "year"
            if per in ("year", "yr", "annum") or unit == "lpa"
            else "week"
            if per == "week"
            else "hour"
            if per in ("hour", "hr")
            else None
        )
        if low <= 0:
            continue
        return {
            "min": round(low),
            "max": round(high) if high else None,
            "currency": cur,
            "period": period,
            "text": re.sub(r"\s+", " ", m.group(0)).strip()[:80],
            "from": "description",
        }
    return None


def monthly_inr(stipend: dict[str, Any] | None) -> int | None:
    """A monthly rupee figure for ranking, only when the stipend is in rupees with a known period."""
    if not stipend or stipend.get("unpaid") or stipend.get("currency") != "INR" or not stipend.get("min"):
        return None
    per = stipend.get("period")
    v = float(stipend["min"])
    if per == "month":
        return round(v)
    if per == "year":
        return round(v / 12)
    if per == "week":
        return round(v * 4.33)
    return None


def work_mode(*texts: str | None) -> str | None:
    t = " ".join(x for x in texts if x)
    if HYBRID.search(t):
        return "hybrid"
    if REMOTE.search(t):
        return "remote"
    if ONSITE.search(t):
        return "onsite"
    return None


def duration(text: str) -> str | None:
    m = DURATION.search(text or "")
    if not m:
        return None
    a, b, unit = m.group(1), m.group(2), m.group(3).lower()
    unit = unit if unit.endswith("s") or (a == "1" and not b) else unit + "s"
    return f"{a}\u2013{b} {unit}" if b else f"{a} {unit}"


def eligibility(text: str) -> list[str]:
    """Sentences that state who can apply, word for word (trimmed)."""
    out: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n+|•", text or ""):
        s = re.sub(r"\s+", " ", sentence).strip(" -*·")
        if 15 <= len(s) <= 300 and ELIGIBLE.search(s) and s not in out:
            out.append(s)
        if len(out) >= 6:
            break
    return out


def deadline(text: str) -> date | None:
    m = DEADLINE.search(text or "")
    if m:
        month = _MONTHS.get(m.group(2)[:3].lower())
        if month:
            try:
                return date(int(m.group(3)), month, int(m.group(1)))
            except ValueError:
                return None
    m = DEADLINE_ISO.search(text or "")
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    return None


def degrees_in(text: str) -> list[str]:
    return [name for name, rx in DEGREES.items() if re.search(rx, text or "", re.I)]


def years_required(text: str) -> int | None:
    m = re.search(
        r"(\d{1,2})\+?\s*(?:-\s*\d{1,2}\s*)?years?(?:'|\u2019)?\s+(?:of\s+)?(?:relevant\s+|professional\s+|work\s+)?experience",
        text or "",
        re.I,
    )
    return int(m.group(1)) if m else None


def grad_years_in(text: str) -> list[int]:
    hits = re.findall(
        r"(?:batch|class|graduat\w*|passing out|passout)\D{0,20}((?:20)\d{2})", text or "", re.I
    )
    hits += re.findall(r"((?:20)\d{2})\s*(?:graduates|batch|pass-?outs?)", text or "", re.I)
    return sorted({int(y) for y in hits})


# ------------------------------------------------------------------------------------------- matching


def check_eligibility(opp: dict[str, Any], profile: dict[str, Any], today: date) -> dict[str, Any]:
    """meets / check / may not meet, with reasons. Never "meets" without evidence from the profile."""
    text = " ".join([*opp.get("eligibility", []), opp.get("description", "")[:6000]])
    reasons: list[str] = []
    problems: list[str] = []
    edu = profile.get("education", [])
    degree_text = " ".join(f"{e.get('degree', '')} {e.get('school', '')}" for e in edu)
    wanted = degrees_in(" ".join(opp.get("eligibility", [])) or text)
    have = degrees_in(degree_text)
    if wanted:
        generic = {
            "Bachelor's": {"B.Tech/B.E.", "B.Sc", "BCA", "B.Com", "BBA", "B.A.", "Bachelor's"},
            "Master's": {"M.Tech/M.E.", "M.Sc", "MCA", "MBA", "Master's"},
        }
        ok = any(w in have or (w in generic and generic[w] & set(have)) for w in wanted)
        if ok:
            reasons.append(f"asks for {', '.join(wanted)}; your education lists {', '.join(have)}")
        elif have:
            problems.append(f"asks for {', '.join(wanted)}; your education lists {', '.join(have)}")
        else:
            problems.append(f"asks for {', '.join(wanted)}; your profile has no degree to compare")
    grad = graduation_year(edu)
    years = grad_years_in(text)
    if years:
        if grad is None:
            problems.append(
                f"mentions graduation year {', '.join(map(str, years))}; your profile has no end year"
            )
        elif grad in years:
            reasons.append(f"for graduation year {grad}, which matches your education")
        else:
            problems.append(f"for graduation year {', '.join(map(str, years))}; yours is {grad}")
    need = years_required(text)
    if need:
        have_years = experience_years(profile.get("positions", []), today.year)
        if have_years >= need:
            reasons.append(
                f"asks for {need}+ years of experience; your positions add up to about {have_years}"
            )
        else:
            problems.append(
                f"asks for {need}+ years of experience; your positions add up to about {have_years}"
            )
    if problems:
        state = "check" if not reasons and any("no " in p for p in problems) else "may not meet"
        if all("no " in p for p in problems):
            state = "check"
    elif reasons:
        state = "meets"
    else:
        state = "check"
        reasons.append("no clear requirement found: read the eligibility text yourself")
    return {"state": state, "reasons": reasons, "problems": problems}


def match(opp: dict[str, Any], profile: dict[str, Any], prefs: dict[str, Any], today: date) -> dict[str, Any]:
    """A score out of 100 with every reason: skills 60, eligibility 20, your preferences 20."""
    mine = canonical(profile.get("skills", []))
    needed = opp.get("skills", [])
    have = [s for s in needed if s.lower() in mine]
    missing = [s for s in needed if s.lower() not in mine]
    reasons: list[str] = []
    if needed:
        hard = [s for s in needed if s not in SOFT]
        hard_have = [s for s in have if s not in SOFT]
        cover = (len(hard_have) / len(hard)) if hard else (len(have) / len(needed))
        skill_points = round(60 * cover)
        reasons.append(
            f"skills: you have {len(have)} of {len(needed)} it names"
            + (f" ({', '.join(have[:6])})" if have else "")
        )
    else:
        skill_points = 30
        reasons.append("skills: the posting names none JARVIS recognises, so this part is neutral")
    elig = check_eligibility(opp, profile, today)
    elig_points = {"meets": 20, "check": 10, "may not meet": 0}[elig["state"]]
    reasons.append(f"eligibility: {elig['state']}")
    pref_points = 0
    loc_words = [w.lower() for w in prefs.get("locations", []) if w]
    modes = [m.lower() for m in prefs.get("work_modes", []) if m]
    where = f"{opp.get('location') or ''}".lower()
    if not loc_words and not modes:
        pref_points = 10
        reasons.append("no location or work-mode preference set")
    else:
        if modes and opp.get("work_mode") in modes:
            pref_points += 10
            reasons.append(f"work mode {opp['work_mode']} is one you want")
        elif modes and opp.get("work_mode"):
            reasons.append(f"work mode {opp['work_mode']} is not one you chose")
        elif modes:
            pref_points += 5
            reasons.append("work mode not given")
        if loc_words and any(w in where for w in loc_words):
            pref_points += 10
            reasons.append("location matches your preference")
        elif loc_words and opp.get("work_mode") == "remote":
            pref_points += 10
            reasons.append("remote, so location does not matter")
        elif loc_words:
            reasons.append("location is not one you chose")
        if not modes:
            pref_points += 5
    roles = [r.lower() for r in prefs.get("roles", []) if r]
    if roles and any(r in opp.get("title", "").lower() for r in roles):
        reasons.append("title matches a role you are looking for")
    monthly = monthly_inr(opp.get("stipend"))
    stipend = opp.get("stipend") or {}
    if stipend.get("unpaid"):
        reasons.append("says it is unpaid")
    elif monthly is not None:
        reasons.append(f"stipend about ₹{monthly:,} a month".replace(",", ","))
    elif stipend:
        reasons.append(f"pay stated: {stipend.get('text')}")
    else:
        reasons.append("stipend not given")
    return {
        "score": min(100, skill_points + elig_points + pref_points),
        "have": have,
        "missing": missing,
        "eligibility": elig,
        "reasons": reasons,
        "paid": bool(stipend) and not stipend.get("unpaid"),
        "monthly_inr": monthly,
    }


def rank_key(opp: dict[str, Any], m: dict[str, Any], prefs: dict[str, Any]) -> tuple[Any, ...]:
    """Paid internships first (the spec's priority), then score, then sooner deadlines."""
    paid = 2 if m["paid"] else 0 if (opp.get("stipend") or {}).get("unpaid") else 1
    intern_first = 1 if (opp.get("is_internship") or not prefs.get("internships_only")) else 0
    floor = prefs.get("min_stipend")
    below = 1 if floor and m["monthly_inr"] is not None and m["monthly_inr"] < floor else 0
    dl = opp.get("deadline")
    return (-intern_first, below, -paid, -m["score"], dl.isoformat() if isinstance(dl, date) else "9999")


# ----------------------------------------------------------------------------------------- profile review


def review_profile(data: dict[str, Any]) -> list[dict[str, str]]:
    """Plain suggestions with the reason, from the profile alone."""
    out: list[dict[str, str]] = []

    def add(level: str, text: str, why: str) -> None:
        out.append({"level": level, "text": text, "why": why})

    if not data.get("headline"):
        add("high", "Add a headline", "Recruiters and JARVIS's matching both use it to see what you do.")
    if len(data.get("summary") or "") < 200:
        add(
            "medium",
            "Write a short summary (3\u20135 lines)",
            "It is the first thing read after the headline.",
        )
    skills = data.get("skills", [])
    if len(skills) < 5:
        add("high", "List at least 5 skills you really have", "Matching compares postings with your skills.")
    positions = data.get("positions", [])
    if not positions:
        add(
            "medium",
            "Add internships, projects or roles under positions",
            "Experience is matched against postings.",
        )
    for p in positions:
        if len(p.get("description") or "") < 60:
            add(
                "medium",
                f"Describe what you did at {p.get('company') or p.get('title')}",
                "Specific work and results are what a resume is built from; JARVIS never writes them for "
                "you.",
            )
        if not p.get("start"):
            add("low", f"Add dates for {p.get('company') or p.get('title')}", "Experience totals need them.")
    if not data.get("education"):
        add("high", "Add your education", "Eligibility (degree, graduation year) is checked against it.")
    elif graduation_year(data.get("education", [])) is None:
        add("medium", "Add your graduation year", "Many internships are for a particular batch.")
    text_skills = skills_in(" ".join(p.get("description", "") for p in positions))
    unlisted = [s for s in text_skills if s.lower() not in canonical(skills) and s not in SOFT]
    if unlisted:
        add(
            "low",
            f"Your positions mention {', '.join(unlisted[:6])}, which are not in your skills",
            "Add them only if you can talk about them in an interview.",
        )
    return out


# -------------------------------------------------------------------------------------------- documents


def _relevance(p: dict[str, Any], wanted: list[str]) -> int:
    text = f"{p.get('title', '')} {p.get('description', '')}"
    return len(skills_in(text, wanted))


def tailored_resume(data: dict[str, Any], opp: dict[str, Any], m: dict[str, Any]) -> tuple[str, list[str]]:
    """A Markdown resume from the profile only: matching skills first, most relevant positions first, every
    description kept in the owner's own words."""
    wanted = opp.get("skills", [])
    skills = data.get("skills", [])
    mine_lower = {s.lower(): s for s in skills}
    first = [mine_lower[s.lower()] for s in m["have"] if s.lower() in mine_lower]
    first += [s for s in skills if s not in first and canonical([s]) & {w.lower() for w in m["have"]}]
    rest = [s for s in skills if s not in first]
    lines = [f"# {data.get('name') or '[CONFIRM: your name]'}", ""]
    if data.get("headline"):
        lines.append(f"**{data['headline']}**")
    contact = " · ".join(x for x in (data.get("location"), "[CONFIRM: email]", "[CONFIRM: phone]") if x)
    lines += [contact, ""]
    if data.get("summary"):
        lines += ["## Summary", "", data["summary"], ""]
    if skills:
        lines += ["## Skills", "", ", ".join(first + rest), ""]
    positions = sorted(data.get("positions", []), key=lambda p: -_relevance(p, wanted))
    if positions:
        lines += ["## Experience", ""]
        for p in positions:
            when = " \u2013 ".join(
                x for x in (p.get("start"), p.get("end") or ("present" if p.get("start") else "")) if x
            )
            lines.append(f"### {p.get('title') or ''}, {p.get('company') or ''}".strip(", "))
            meta = " · ".join(x for x in (when, p.get("location")) if x)
            if meta:
                lines.append(f"_{meta}_")
            if p.get("description"):
                lines += ["", p["description"]]
            lines.append("")
    if data.get("education"):
        lines += ["## Education", ""]
        for e in data["education"]:
            when = " \u2013 ".join(x for x in (e.get("start"), e.get("end")) if x)
            lines.append(
                f"- **{e.get('degree') or '[CONFIRM: degree]'}**, {e.get('school')}"
                + (f" ({when})" if when else "")
            )
        lines.append("")
    if data.get("certifications"):
        lines += ["## Certifications", ""]
        lines += [
            f"- {c['name']}" + (f", {c['authority']}" if c.get("authority") else "")
            for c in data["certifications"]
        ]
        lines.append("")
    notes = [
        f"Put first: {', '.join(first) or 'none of your skills are named in the posting'}.",
        "Experience is ordered by how many of the posting's skills each role mentions; descriptions are "
        "your own words.",
    ]
    if m["missing"]:
        notes.append(
            f"The posting also names {', '.join(m['missing'][:8])}. Add any of them only if you really have "
            "them."
        )
    notes.append("Fill in the [CONFIRM: …] parts before sending.")
    return "\n".join(lines).strip() + "\n", notes


def cover_letter(data: dict[str, Any], opp: dict[str, Any], m: dict[str, Any]) -> tuple[str, list[str]]:
    name = data.get("name") or "[CONFIRM: your name]"
    company, title = opp.get("company"), opp.get("title")
    best = max(data.get("positions", []) or [{}], key=lambda p: _relevance(p, opp.get("skills", [])))
    edu = (data.get("education") or [{}])[-1] if data.get("education") else {}
    body = [
        "Dear Hiring Team,",
        "",
        f"I am applying for the {title} role at {company}. "
        f"[CONFIRM: one or two sentences on why {company} and this role interest you.]",
        "",
    ]
    if m["have"]:
        body.append(f"My skills in {', '.join(m['have'][:5])} match what the role asks for.")
    if best.get("company"):
        body.append(
            f"As {best.get('title') or 'a member of the team'} at {best['company']}, "
            f"[CONFIRM: one specific thing you did there and its result, in your own words]."
        )
    if edu.get("school"):
        body.append(
            f"I am {('studying ' + edu['degree']) if edu.get('degree') else 'studying'} at {edu['school']}"
            + (f" (graduating {edu['end']})" if edu.get("end") else "")
            + "."
        )
    body += [
        "",
        "Thank you for considering my application. I would be glad to talk about how I can help.",
        "",
        "Regards,",
        name,
    ]
    notes = ["Every fact comes from your profile; the [CONFIRM: …] parts need your own words."]
    if m["missing"]:
        notes.append(f"Not claimed (not in your profile): {', '.join(m['missing'][:8])}.")
    return "\n".join(body) + "\n", notes


def hr_message(data: dict[str, Any], opp: dict[str, Any], m: dict[str, Any]) -> tuple[str, list[str]]:
    name = data.get("name") or "[CONFIRM: your name]"
    skills = f" with {', '.join(m['have'][:3])}" if m["have"] else ""
    text = (
        f"Hello [CONFIRM: recruiter's name],\n\n"
        f"I came across the {opp.get('title')} opening at {opp.get('company')} and have applied through the "
        "official "
        f"page [CONFIRM: or am about to]. I am "
        f"{data.get('headline') or '[CONFIRM: one line about you]'}{skills}. "
        "Could you tell me whether my profile fits, or who the right person to ask is?\n\nThank "
        f"you,\n{name}\n"
    )
    return text, [
        "JARVIS never sends this: copy it, or send it from Mail (sending needs your approval).",
        "Keep it short and only to someone who has listed themselves as the contact for this role.",
    ]


QUESTION_BANK: dict[str, list[str]] = {
    "Python": [
        "What is the difference between a list and a tuple, and when would you use each?",
        "How do you find and fix a slow Python function?",
    ],
    "Java": ["Explain the difference between an interface and an abstract class."],
    "JavaScript": ["What does `this` refer to in an arrow function compared with a normal function?"],
    "React": ["When does a React component re-render, and how do you avoid unnecessary renders?"],
    "SQL": [
        "Write a query for the second-highest salary in a table.",
        "What is the difference between INNER and LEFT JOIN?",
    ],
    "Data structures & algorithms": [
        "How would you detect a cycle in a linked list?",
        "Explain the time complexity of binary search.",
    ],
    "Machine learning": ["How do you tell overfitting from underfitting, and what do you do about each?"],
    "Data analysis": ["Walk through how you would clean a dataset with missing and duplicate values."],
    "Excel": ["When would you use XLOOKUP or INDEX/MATCH instead of VLOOKUP?"],
    "Git": ["How do you resolve a merge conflict?"],
    "REST APIs": ["What makes an API RESTful, and how do you version one?"],
    "Figma": ["Show a design you made and explain one decision you changed after feedback."],
    "Digital marketing": ["Which metrics would you track for a new campaign, and why?"],
    "Sales": ["How do you qualify a lead?"],
    "Communication": ["Tell me about a time you explained something technical to a non-technical person."],
}


def interview_prep(
    data: dict[str, Any], opp: dict[str, Any], m: dict[str, Any], company: dict[str, Any] | None
) -> tuple[str, list[str]]:
    lines = [f"# Interview preparation: {opp.get('title')} at {opp.get('company')}", ""]
    lines += ["## Skills they ask about", ""]
    asked = (m["have"] + m["missing"])[:8]
    for s in asked:
        mark = "you list this" if s in m["have"] else "not in your profile: be honest if asked"
        lines.append(f"**{s}** ({mark})")
        for q in QUESTION_BANK.get(
            s, [f"Describe a project where you used {s}. What would you do differently?"]
        ):
            lines.append(f"- {q}")
        lines.append("")
    lines += ["## About your experience (answer with Situation, Task, Action, Result)", ""]
    for p in data.get("positions", [])[:4]:
        lines.append(
            f"- Tell me about your work as {p.get('title') or 'a team member'} at {p.get('company')}. What "
            "was hardest?"
        )
    lines += [
        "- Tell me about a time something went wrong and how you handled it.",
        f"- Why do you want this {('internship' if opp.get('is_internship') else 'role')}?",
        "",
        "## About the company",
        "",
    ]
    if company and company.get("summary"):
        lines += [f"{company['summary']}", "", f"Source: {company.get('url')}", ""]
    else:
        lines += ["Read the company's own website and the posting again before the interview.", ""]
    lines += [
        "## Questions you can ask them",
        "",
        "- What does a typical week look like for someone in this role?",
        "- How will my work be reviewed, and by whom?",
        "- What would make someone successful here in the first three months?",
        "",
    ]
    return "\n".join(lines), ["Questions are general practice, not the company's actual questions."]


# ---------------------------------------------------------------------------------------- honesty check

_YEARS_CLAIM = re.compile(r"(\d{1,2})\+?\s*years?(?:'|\u2019)?\s+(?:of\s+)?(?:\w+\s+){0,2}experience", re.I)


def claims_check(text: str, data: dict[str, Any], today: date, allowed: list[str] | None = None) -> list[str]:
    """What a draft claims that the profile does not support: skills not listed and years of experience beyond
    the positions. Skills the text only names as missing ("not in my profile") still count, so drafts should
    leave them out."""
    problems: list[str] = []
    mine = canonical(data.get("skills", []) + (allowed or []))
    named = [s for s in skills_in(text) if s not in SOFT]
    extra = [s for s in named if s.lower() not in mine]
    if extra:
        problems.append(f"names skills that are not in your profile: {', '.join(extra[:8])}")
    have = experience_years(data.get("positions", []), today.year)
    for m in _YEARS_CLAIM.finditer(text):
        if int(m.group(1)) > max(have, 0) + 0.5:
            problems.append(f"claims {m.group(1)} years of experience; your positions add up to about {have}")
            break
    return problems
