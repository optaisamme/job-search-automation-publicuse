"""Match a job title to one of the user's job titles (JOB_SEARCH_SETTINGS/job_search_settings.toml)."""
from __future__ import annotations

import re


def _c(p: str) -> re.Pattern:
    return re.compile(p, re.I)


def word_forms(w: str) -> str:
    """A title word that also matches its singular or plural: "victims" also finds "Victim",
    "advocate" also finds "Advocates", "policy" also finds "Policies"."""
    low = w.lower()
    pre = next((p for p in JOINABLE_PREFIXES if low.startswith(p) and len(low) >= len(p) + 4), None)
    if pre:   # "nonprofit" also finds "non-profit" and "non profit"
        return re.escape(w[:len(pre)]) + r"[\s\-–]?" + word_forms(w[len(pre):])
    if w.isupper() and 2 <= len(w) <= 5 and w.isalpha():   # "CPA" also finds "CPAs"
        return re.escape(w) + "s?"
    if len(low) <= 3 or not low[-1].isalpha():
        return re.escape(w)
    if low.endswith("ies"):
        return re.escape(w[:-3]) + "(?:y|ies)"
    if low.endswith("ss"):
        return re.escape(w) + "(?:es)?"
    if low.endswith(("ches", "shes", "xes", "sses")):
        return re.escape(w[:-2]) + "(?:es)?"
    if low.endswith("s"):
        return re.escape(w[:-1]) + "s?"
    if low.endswith("y") and low[-2] not in "aeiou":
        return re.escape(w[:-1]) + "(?:y|ies)"
    if low.endswith(("ch", "sh", "x")):
        return re.escape(w) + "(?:es)?"
    return re.escape(w) + "s?"


# prefixes written joined, hyphenated or apart: "nonprofit", "non-profit" and "non profit" are one word
JOINABLE_PREFIXES = ("non", "co", "multi", "cross", "self", "pre", "post", "sub", "inter")


def words(text: str) -> list[str]:
    """The words of a title or phrase, without symbols between them: "R&D", "C++" and "C#" stay whole;
    "Front-End" is two words; a trailing period ("Sr.") is dropped; "non-profit" is one word ("nonprofit")."""
    text = re.sub(r"\b(" + "|".join(JOINABLE_PREFIXES) + r")[\s\-–]+(?=[A-Za-z]{3})", r"\1", text or "", flags=re.I)
    return [w.rstrip(".") for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9'’&+#.]*", text) if w.rstrip(".")]


def _phrase(text: str) -> str:
    """A whole word or phrase, each word singular or plural, any capitals (applied with re.I). Words may be
    separated by spaces, hyphens or slashes: "on call" also finds "on-call"."""
    pat = r"(?<![A-Za-z0-9])" + r"[\s\-–/]+".join(word_forms(w) for w in words(text.replace("’", "'"))) + r"(?![A-Za-z0-9])"
    return pat.replace("'", "['’]")   # "driver's" also finds "driver’s"


class TitleMatcher:
    def __init__(self, profile: dict, skills: list[dict] | None = None):
        from .skills_match import SkillsMatcher
        self.skills = SkillsMatcher(profile.get("skills_matching"), skills)
        self.families = []
        for t in profile.get("titles", []):
            # all of the title's words, in any order: "Data Analyst" also finds "Analyst, Data" and "Senior Data Analyst";
            # each word also matches its singular or plural ("Victims Advocate" finds "Victim Advocate")
            # symbols between words are ignored: "Monitoring & Evaluation Officer", "Director - Programs" and
            # "Program Manager (Remote)" match the same listing titles as without them
            pats = [_c("".join(r"(?=.*(?<![A-Za-z0-9])" + word_forms(w) + r"(?![A-Za-z0-9]))" for w in words(pt)))
                    for pt in t.get("plain_titles", []) if words(pt)]
            if pats:
                self.families.append({"track": t["track"], "family": t["family"], "include": pats,
                                      "require_any": [w.lower() for w in t.get("require_any", [])]})
        tr = profile.get("title_rules", {})
        # title words to skip: whole words or phrases (singular or plural), title only (the posting text is never checked)
        self.exclude = [_c(_phrase(w)) for w in tr.get("exclude_plain", []) if isinstance(w, str) and w.strip()]
        # words the description must mention: whole words or phrases, singular or plural ("art" is not found in "start")
        self.must_mention = [w.lower() for w in tr.get("must_mention", []) if isinstance(w, str) and w.strip()]
        self._must_res = [_c(_phrase(w)) for w in self.must_mention]
        # listings with one of the job titles that were left out only by "words the description must mention"
        # (a set, because the same listing can be checked more than once)
        self.left_out_must_mention: set[tuple[str, str]] = set()

    def _mentions(self, title: str, low_text: str) -> bool:
        both = f"{title}\n{low_text}"
        return any(p.search(both) for p in self._must_res)

    def match_title(self, title: str) -> bool:
        """Title-only pre-screen (before the job description is downloaded)."""
        t = re.sub(r"\s+", " ", title or "").strip()
        return bool(t) and not any(p.search(t) for p in self.exclude) and any(
            p.search(t) for f in self.families for p in f["include"])

    def match(self, title: str, text: str = "") -> dict | None:
        t = re.sub(r"\s+", " ", title or "").strip()
        if not t or any(p.search(t) for p in self.exclude):
            return None
        low_text = (text or "").lower()
        title_matched = False
        for f in self.families:
            if not any(p.search(t) for p in f["include"]):
                continue
            title_matched = True
            if self.must_mention and not self._mentions(t, low_text):
                self.left_out_must_mention.add((t.lower(), low_text[:300]))
                continue
            if f["require_any"] and not any(w in low_text for w in f["require_any"]):
                continue
            return {"track": f["track"], "family": f["family"]}
        if title_matched:
            return None   # one of your titles, but a title condition failed: not a skills match either
        if self.must_mention and not self._mentions(t, low_text):
            return None
        return self.skills.match(t, text)   # other titles: skills-based matching (when on)
