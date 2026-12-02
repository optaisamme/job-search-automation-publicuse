"""Hard-filter tests. All inputs are synthetic TEST FIXTURES, not live listings."""
import pytest

from jobsearch.models import PASS, FAIL, UNCLEAR
from jobsearch.rules import salary, location, certs
from jobsearch.text import segment

URL = "https://example.test/job/1"


# ---------------------------------------------------------------- salary boundaries
@pytest.mark.parametrize("lo,hi,expected", [
    (100_000, 100_000, PASS),    # single salary exactly 100k
    (99_999, 99_999, FAIL),
    (90_000, 110_000, PASS),
    (95_000, 105_000, PASS),
    (90_000, 100_000, FAIL),     # range ending exactly at 100k: upper must be STRICTLY greater
    (85_000, 120_000, FAIL),     # lower below 90k
    (90_000, 100_001, PASS),
    (89_999, 150_000, FAIL),
])
def test_salary_amount_boundaries(lo, hi, expected):
    assert salary.evaluate_amounts(lo, hi)[0] == expected


@pytest.mark.parametrize("text,expected", [
    ("Salary: $100,000 per year.", PASS),
    ("The base salary range for this role is $90,000 - $110,000.", PASS),
    ("Base pay range: $95K–$105K annually.", PASS),
    ("Pay range: $90,000 to $100,000 per year.", FAIL),
    ("The annual salary range is $85,000-$120,000.", FAIL),
    ("Salary range $90-110K", PASS),
])
def test_salary_text_parsing(text, expected):
    assert salary.evaluate([], text, URL, True).outcome == expected


def test_salary_ignores_bonus_and_total_comp():
    t = "Total compensation of $150,000 - $180,000 including bonus. Base salary: $80,000 - $95,000."
    r = salary.evaluate([], t, URL, True)
    assert r.outcome == FAIL and r.data["max"] == 95_000


def test_salary_ote_only_is_unclear():
    r = salary.evaluate([], "OTE: $140,000 with uncapped commission.", URL, True)
    assert r.outcome == UNCLEAR


def test_salary_missing_is_unclear():
    assert salary.evaluate([], "Competitive salary and benefits.", URL, True).outcome == UNCLEAR


def test_salary_third_party_listing_counts_but_is_labeled():
    r = salary.evaluate([], "Salary: $120,000 per year", URL, authoritative=False)
    assert r.outcome == PASS and r.evidence[0].source == "third_party"


def test_salary_predicted_is_unclear():
    r = salary.evaluate([{"min": 120000, "max": 130000, "interval": "year", "predicted": True}], "", URL, authoritative=False)
    assert r.outcome == UNCLEAR


def test_salary_hourly_held_separately():
    r = salary.evaluate([], "Pay: $50 - $60 per hour", URL, True)
    assert r.outcome == UNCLEAR and r.data["compensation_type"] == "hourly"


def test_salary_contract_held_separately():
    r = salary.evaluate([], "Salary: $120,000 per year", URL, True, employment_type="Contract")
    assert r.outcome == UNCLEAR and r.data["compensation_type"] == "contract"


def test_salary_location_bands_nm_applicable():
    bands = [
        {"min": 120_000, "max": 140_000, "interval": "year", "label": "Zone A (CA, NY, WA)"},
        {"min": 85_000, "max": 100_000, "interval": "year", "label": "All other US locations"},
    ]
    assert salary.evaluate(bands, "", URL, True).outcome == FAIL


def test_salary_location_bands_nm_named_pass():
    bands = [
        {"min": 120_000, "max": 140_000, "interval": "year", "label": "Tier 1"},
        {"min": 92_000, "max": 115_000, "interval": "year", "label": "New Mexico"},
    ]
    assert salary.evaluate(bands, "", URL, True).outcome == PASS


def test_salary_location_bands_undeterminable_unclear():
    bands = [
        {"min": 120_000, "max": 140_000, "interval": "year", "label": "Zone 1"},
        {"min": 80_000, "max": 98_000, "interval": "year", "label": "Zone 2"},
    ]
    assert salary.evaluate(bands, "", URL, True).outcome == UNCLEAR


def test_salary_all_bands_pass():
    bands = [
        {"min": 120_000, "max": 140_000, "interval": "year", "label": "Zone 1"},
        {"min": 100_000, "max": 120_000, "interval": "year", "label": "Zone 2"},
    ]
    assert salary.evaluate(bands, "", URL, True).outcome == PASS


def test_salary_up_to_only():
    assert salary.evaluate([], "Salary up to $100,000 per year.", URL, True).outcome == FAIL
    assert salary.evaluate([], "Salary up to $130,000 per year.", URL, True).outcome == UNCLEAR


def test_salary_not_confused_by_org_revenue():
    r = salary.evaluate([], "We manage $16.2M in annual donations. Salary: $105,000 per year.", URL, True)
    assert r.outcome == PASS


# ---------------------------------------------------------------- location / NM
def L(loc, text, wt=None):
    return location.evaluate(loc, wt, text, URL, True)


def test_remote_anywhere_us_passes():
    assert L("Remote", "This role is fully remote and open to candidates anywhere in the United States.").outcome == PASS


def test_remote_us_passes_owner_policy():
    assert L("Remote - US", "This is a remote position.").outcome == PASS
    assert L("Remote", "Fully remote role for candidates based in the United States.").outcome == PASS


def test_remote_without_country_is_unclear():
    assert L("Remote", "This is a remote position.").outcome == UNCLEAR


def test_remote_us_with_other_state_label_is_unclear():
    assert L("Remote - Texas", "This is a remote position.").outcome == UNCLEAR


def test_join_us_is_not_a_us_location():
    assert L("Remote", "Join us! This is a remote position.").outcome == UNCLEAR


def test_nm_explicitly_excluded():
    r = L("Remote - US", "Fully remote. We are unable to hire in the following states: Alaska, Hawaii, New Mexico.")
    assert r.outcome == FAIL


def test_nm_excluded_by_abbreviation():
    assert L("Remote", "Remote (US). Excluding residents of CA, NY, NM.").outcome == FAIL


def test_allowed_state_list_without_nm():
    assert L("Remote", "Remote role. Candidates must reside in one of the following states: Texas, Colorado, Arizona.").outcome == FAIL


def test_allowed_state_list_with_nm():
    assert L("Remote", "Remote role. Candidates must reside in one of the following states: Texas, New Mexico, Arizona.").outcome == PASS


def test_anywhere_but_certain_states_is_unclear():
    t = "Remote anywhere in the US. We are not able to hire in all states; eligible states are listed on our careers page."
    assert L("Remote", t).outcome == UNCLEAR


def test_hybrid_rejected():
    assert L("Denver, CO (Hybrid)", "Great team.").outcome == FAIL
    assert L("Remote", "This is a hybrid role with 3 days per week in the office.").outcome == FAIL
    assert L("Austin, TX", "Join us.", wt="hybrid").outcome == FAIL


def test_onsite_not_remote_rejected():
    assert L("Chicago, IL", "Join our team in our downtown office.").outcome == FAIL


def test_non_us_rejected():
    assert L("Remote - Canada", "Fully remote.").outcome == FAIL


def test_new_mexico_not_confused_with_mexico():
    assert L("Remote - New Mexico", "Fully remote.").outcome == PASS


def test_travel_reported_separately():
    r = L("Remote", "Fully remote anywhere in the US. Travel up to 10% for annual team meetings.")
    assert r.outcome == PASS and r.data["travel"]


# ---------------------------------------------------------------- requirement rules: required vs preferred
def C(text, terms=("Epic", "Tableau")):
    from jobsearch.rules import custom
    return custom.evaluate_rule({"name": "test", "terms": list(terms), "reject_when": "required"}, segment(text), URL, True)


def test_req_required_rejected():
    assert C("Requirements:\n- 3+ years of reporting experience\n- Experience with Epic required").outcome == FAIL


def test_req_preferred_ok():
    assert C("Requirements:\n- 3+ years of reporting\nPreferred Qualifications:\n- Tableau experience").outcome == PASS


def test_req_a_plus_ok():
    assert C("Qualifications:\n- Tableau experience is a plus").outcome == PASS


def test_req_mixed_sentence_split():
    r = C("Qualifications:\n- Epic experience required; Tableau a plus")
    assert r.outcome == FAIL and r.data["required"] == ["Epic"]


def test_req_duty_after_hire_ok():
    assert C("Responsibilities:\n- Maintain our Tableau dashboards\nRequirements:\n- 2+ years reporting experience").outcome == PASS


def test_req_duty_demanding_prior_expertise():
    assert C("Responsibilities:\n- Leverage your deep Epic expertise to lead the rollout").outcome == FAIL


def test_req_mention_only_ok():
    assert C("About us: we recently moved our records to Epic.").outcome == PASS


def test_req_example_wording_ambiguous():
    assert C("Requirements:\n- Experience with reporting tools such as Tableau or Power BI").outcome == UNCLEAR


def test_req_no_section_ambiguous():
    assert C("Experience with Epic.").outcome == UNCLEAR


def test_req_or_similar_ok():
    assert C("Requirements:\n- Tableau or similar reporting experience").outcome == PASS


def test_req_not_required_wording():
    assert C("Requirements:\n- No Epic experience required").outcome == PASS


# ---------------------------------------------------------------- certifications (example allowed list: Food Handler, CPR)
def CE(text, prof=None):
    return certs.evaluate(segment(text), URL, True, prof)


def test_allowed_cert_required_passes_and_gap():
    r = CE("Requirements:\n- ServSafe Food Handler certification required")
    assert r.outcome == PASS
    assert any("not documented" in g for g in r.data["fit_gaps"])


def test_other_cert_required_prehire_rejected():
    assert CE("Requirements:\n- ITIL certification required").outcome == FAIL
    assert CE("Requirements:\n- Must hold an active PMP certification").outcome == FAIL


def test_other_cert_preferred_ok():
    assert CE("Preferred:\n- ITIL certification").outcome == PASS
    assert CE("Requirements:\n- ITIL certification preferred").outcome == PASS


def test_post_hire_cert_allowed_with_deadline():
    r = CE("Requirements:\n- Must obtain ITIL certification within six months of starting")
    assert r.outcome == PASS
    ph = r.data["post_hire"][0]
    assert "ITIL certification" in ph["names"] and "six months" in ph["deadline"]


def test_ambiguous_cert_deadline_unclear():
    assert CE("Requirements:\n- Must obtain ITIL certification").outcome == UNCLEAR


def test_cert_alternatives_with_allowed_option():
    assert CE("Requirements:\n- Food Handler or ITIL certification required").outcome == PASS


def test_cert_and_combination_rejected():
    assert CE("Requirements:\n- Food Handler and ITIL certifications required").outcome == FAIL


def test_degree_not_cert():
    assert CE("Requirements:\n- Bachelor's degree required").outcome == PASS


def test_cert_or_equivalent_experience_ok():
    assert CE("Requirements:\n- ITIL certification or equivalent experience").outcome == PASS


def test_cert_benefit_not_requirement():
    assert CE("Benefits:\n- We pay for certifications, including ITIL").outcome == PASS


def test_unnamed_cert_needs_verification():
    assert CE("Requirements:\n- Relevant certification required").outcome == UNCLEAR


def test_post_hire_cert_does_not_override_requirement_rule_failure():
    from jobsearch.classify import decide
    t = ("Requirements:\n- Epic experience required\n"
         "- Must earn Epic Analyst certification within 6 months of hire")
    rc = C(t)
    rce = certs.evaluate(segment(t), URL, True)
    assert rce.outcome == PASS and rc.outcome == FAIL
    status, _ = decide([rc, rce], None, True)
    assert status == "Rejected"


def test_salary_between_and():
    assert salary.evaluate([], "Salary between $95,000 and $115,000 per year.", URL, True).outcome == PASS


def test_salary_not_merged_with_401k():
    r = salary.evaluate([], "Salary: $100,000 per year and 401k matching.", URL, True)
    assert r.outcome == PASS and r.data["min"] == 100_000


# ---------------------------------------------------------------- configurable criteria (settings.toml)
def test_settings_change_home_state_and_salary():
    from jobsearch import criteria
    try:
        criteria.configure({"home_state": "Ohio", "home_state_abbr": "OH", "single_min": 80000,
                            "range_lower_min": 70000, "range_upper_gt": 80000})
        assert L("Remote - US", "Fully remote. We are unable to hire in the following states: Ohio, Alaska.").outcome == FAIL
        assert L("Remote - US", "Fully remote. We are unable to hire in the following states: New Mexico.").outcome == PASS
        assert salary.evaluate_amounts(75000, 85000)[0] == PASS
    finally:
        criteria.configure(None)


def test_settings_allowed_cert_list():
    from jobsearch import criteria
    criteria.configure({"cert_filter_on": True, "allowed_prehire_certs": ["PMP"]})
    assert CE("Requirements:\n- Must hold an active PMP certification").outcome == PASS
    criteria.configure({"cert_filter_on": True, "allowed_prehire_certs": []})
    assert CE("Requirements:\n- PMP certification required").outcome == FAIL
    criteria.configure({"cert_filter_on": False})
    assert CE("Requirements:\n- PMP certification required").outcome == PASS


FILLED_SETTINGS = """
[job_titles]
titles = ["Salesforce Administrator", "Advancement Services"]

[where_you_live]
state = "Ohio"
state_abbreviation = "OH"

[salary]
minimum_single_salary = 80000

[filters]
description_must_mention = ["Salesforce"]
exclude_titles_containing = ["Developer"]
check_certifications = true
certifications_allowed_before_hire = ["Salesforce Administrator"]
"""


def _settings_root(tmp_path, text):
    import shutil
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    (tmp_path / "config").mkdir()
    shutil.copy(root / "jobsearch/advanced_settings.toml", tmp_path / "config/search_profile.toml")
    shutil.copy(root / "tests/fixtures/blank_experience.toml", tmp_path / "config/experience_profile.toml")
    (tmp_path / "config/settings.toml").write_text(text)
    return tmp_path


def test_blank_example_settings_filter_nothing(tmp_path):
    from pathlib import Path
    from jobsearch import pipeline, criteria
    from jobsearch.titles import TitleMatcher
    root = Path(__file__).resolve().parent.parent
    try:
        prof, exp = pipeline.load_config(_settings_root(tmp_path, (root / "tests/fixtures/blank_settings.toml").read_text()))
        K = criteria.CRITERIA
        assert prof["titles"] == [] and exp.get("skills", []) == []
        assert K["home_state"] == "" and K["single_min"] == 0 and not K["cert_filter_on"]
        assert K["custom_rules"] == [] and prof["title_rules"] == {"must_mention": [], "exclude_plain": []}
        assert salary.evaluate([], "Salary: $40,000 per year", URL, True).outcome == PASS
        assert CE("Requirements:\n- PMP certification required").outcome == PASS
        assert L("Remote - US", "We are unable to hire in the following states: New Mexico.").outcome == PASS
        assert TitleMatcher(prof).match("Salesforce Administrator", "Salesforce") is None  # no titles yet
    finally:
        criteria.configure(None)


def test_filled_settings_apply(tmp_path):
    from jobsearch import pipeline, criteria
    from jobsearch.titles import TitleMatcher
    try:
        prof, exp = pipeline.load_config(_settings_root(tmp_path, FILLED_SETTINGS))
        m = TitleMatcher(prof)
        assert m.match("Senior Salesforce Administrator", "Salesforce admin role") is not None
        assert m.match("Salesforce Developer", "Salesforce") is None
        assert m.match("Advancement Services Manager", "Salesforce donor database") is not None
        assert m.match("Advancement Services Manager", "donor database") is None   # must mention "Salesforce"
        assert prof["search"]["queries"] == ["Salesforce Administrator", "Advancement Services"]
        assert criteria.CRITERIA["home_state"] == "Ohio" and criteria.CRITERIA["single_min"] == 80000
        assert CE("Requirements:\n- PMP certification required").outcome == FAIL
    finally:
        criteria.configure(None)


# ---------------------------------------------------------------- user-defined requirement rules
def test_custom_rule_required_vs_preferred():
    from jobsearch import criteria
    from jobsearch.rules import custom
    try:
        criteria.configure({"custom_rules": [{"name": "Coding", "on": True, "terms": ["Apex"], "reject_when": "required"}]})
        fail = custom.evaluate_all(segment("Requirements:\n- 2+ years of Apex development experience required"), URL, True)
        ok = custom.evaluate_all(segment("Preferred Qualifications:\n- Apex experience is a plus"), URL, True)
        duty = custom.evaluate_all(segment("Responsibilities:\n- Maintain existing Apex triggers with our developers"), URL, True)
        assert fail[0].outcome == FAIL and ok[0].outcome == PASS and duty[0].outcome == PASS
    finally:
        criteria.configure(None)


def test_custom_rule_mentioned_and_off():
    from jobsearch import criteria
    from jobsearch.rules import custom
    try:
        criteria.configure({"custom_rules": [
            {"name": "Clearance", "on": True, "terms": ["security clearance"], "reject_when": "mentioned"},
            {"name": "Off rule", "on": False, "terms": ["Salesforce"], "reject_when": "mentioned"}]})
        res = custom.evaluate_all(segment("About us:\nCandidates with a security clearance are welcome. Salesforce role."), URL, True)
        assert len(res) == 1 and res[0].outcome == FAIL
    finally:
        criteria.configure(None)


def test_custom_term_not_matched_inside_words():
    from jobsearch.rules import custom
    r = custom.evaluate_rule({"name": "x", "terms": ["SQL"], "reject_when": "mentioned"}, segment("We use NoSQLite tools."), URL, True)
    assert r.outcome == PASS


def test_custom_rule_rejects_in_full_classification():
    from jobsearch import criteria
    from jobsearch.classify import evaluate_posting, decide
    from jobsearch.models import RawPosting, Verification
    try:
        criteria.configure({"custom_rules": [{"name": "Coding", "on": True, "terms": ["Apex"], "reject_when": "required"}]})
        p = RawPosting("t", URL, "Acme", "Salesforce Administrator",
                       "Remote anywhere in the United States.\nRequirements:\n- Apex experience required\n"
                       "Salary: $120,000 per year", authoritative=True)
        ev = evaluate_posting(p, {})
        status, reasons = decide(ev["rules"], Verification("verified"), True)
        assert status == "Rejected" and any('Your rule "Coding"' in r for r in reasons)
    finally:
        criteria.configure(None)


def test_fill_in_slots_with_yes_no(tmp_path):
    from pathlib import Path
    from jobsearch import pipeline, criteria
    root = Path(__file__).resolve().parent.parent
    text = (root / "tests/fixtures/blank_settings.toml").read_text()
    # what the questionnaire writes into the blank settings file
    text = text.replace('[job_titles]\ntitles = []', '[job_titles]\ntitles = ["Salesforce Administrator"]', 1)
    text = text.replace('name = "Words that rule out a job"\non = "no"\nterms = []',
                        'name = "Words that rule out a job"\non = "yes"\nterms = ["security clearance"]', 1)
    assert 'titles = ["Salesforce Administrator"]' in text and 'on = "yes"' in text
    try:
        prof, exp = pipeline.load_config(_settings_root(tmp_path, text))
        assert [t["plain_titles"] for t in prof["titles"]] == [["Salesforce Administrator"]]
        assert criteria.CRITERIA["custom_rules"] == [{"name": "Words that rule out a job", "on": True,
                                                      "terms": ["security clearance"], "reject_when": "required"}]
    finally:
        criteria.configure(None)


# ---------------------------------------------------------------- any certification, no built-in list needed
def test_unlisted_certification_named_from_posting():
    from jobsearch import criteria
    try:
        criteria.configure({"cert_filter_on": True, "allowed_prehire_certs": []})
        r = CE("Requirements:\n- ServSafe Food Handler certification required")
        assert r.outcome == FAIL and "ServSafe Food Handler certification" in r.reason
        r = CE("Requirements:\n- Must hold a valid food safety certification")
        assert r.outcome == FAIL and "food safety certification" in r.reason
        assert CE("Requirements:\n- Certified Nursing Assistant required").outcome == FAIL
        assert CE("Requirements:\n- Relevant certification required").outcome == UNCLEAR  # no name: not guessed
        r = CE("Requirements:\n- Must obtain ServSafe Food Handler certification within 30 days of hire")
        assert r.outcome == PASS and r.data["post_hire"]
        assert CE("Preferred:\n- ServSafe Food Handler certification").outcome == PASS
        criteria.configure({"cert_filter_on": True, "allowed_prehire_certs": ["Food Handler"]})
        assert CE("Requirements:\n- ServSafe Food Handler certification required").outcome == PASS
    finally:
        criteria.configure(None)


def test_requirement_rule_allows_after_hire():
    from jobsearch.rules import custom
    rule = {"name": "Food safety", "terms": ["ServSafe"], "reject_when": "required"}
    assert custom.evaluate_rule(rule, segment("Requirements:\n- ServSafe certification required"), URL, True).outcome == FAIL
    assert custom.evaluate_rule(rule, segment("Requirements:\n- Must obtain ServSafe within 30 days of hire"), URL, True).outcome == PASS


# ---------------------------------------------------------------- remote_only setting
def test_remote_only_on_by_default_rejects_onsite():
    assert L("Chicago, IL", "Join our team in our downtown office.").outcome == FAIL
    assert L("Denver, CO (Hybrid)", "Great team.").outcome == FAIL


def test_remote_only_off_keeps_in_state_jobs():
    from jobsearch import criteria
    criteria.configure({"remote_only": False, "home_state": "New Mexico", "home_state_abbr": "NM", "home_cities": ["Albuquerque"]})
    assert L("Albuquerque, NM", "Join our team in our downtown office.").outcome == PASS
    assert L("Santa Fe, New Mexico (Hybrid)", "Great team.").outcome == PASS
    assert L("Chicago, IL", "Join our team in our downtown office.").outcome == FAIL
    assert L("", "Join our team in our office.").outcome == UNCLEAR
    assert L("Remote - US", "This is a remote position.").outcome == PASS  # remote jobs still checked as before
    assert L("Remote - US", "Fully remote. We are unable to hire in the following states: New Mexico.").outcome == FAIL


def test_remote_only_off_without_state_keeps_any_location():
    from jobsearch import criteria
    criteria.configure({"remote_only": False})
    assert L("Chicago, IL", "Join our team in our downtown office.").outcome == PASS


def test_remote_only_setting_parsed():
    from jobsearch import criteria
    assert criteria.from_settings({"where_you_live": {"remote_only": "no"}})["remote_only"] is False
    assert criteria.from_settings({"where_you_live": {}})["remote_only"] is True


def test_older_title_groups_are_combined(tmp_path):
    from jobsearch import pipeline, criteria
    old = '[[job_titles.group]]\ntitles = ["Data Analyst"]\n\n[[job_titles.group]]\ntitles = ["Program Manager"]\n'
    try:
        prof, _ = pipeline.load_config(_settings_root(tmp_path, old))
        assert [t["plain_titles"] for t in prof["titles"]] == [["Data Analyst", "Program Manager"]]
        assert prof["search"]["queries"] == ["Data Analyst", "Program Manager"]
    finally:
        criteria.configure(None)


def test_title_words_match_singular_and_plural():
    from jobsearch.titles import TitleMatcher
    prof = {"titles": [{"track": "", "family": "Your job titles", "plain_titles": ["victims advocate", "Policy Analyst", "Case Manager"]}]}
    m = TitleMatcher(prof)
    assert m.match("Victim Advocate (Volunteer)") and m.match("Victims Advocate") and m.match("Victim Advocates")
    assert m.match("Senior Policies Analyst") and m.match("Case Managers")
    assert not m.match("Victimology Advocate") and not m.match("Policy Analytics Lead")
    assert not m.match("Advocate")                      # every word is still needed


# Sentences measured on 2026-11-07: before the fix, 9 of 23 certification sentences and 6 of 15 rule sentences
# came out wrong (for example "All information and credentials submitted ... must be truthful" failed a job, and
# "Christian faith required" did not rule a job out).
CERT_CASES = [
    ("All information and credentials submitted in your application must be truthful and complete.", "pass"),
    ("Bachelor's degree from an accredited university required.", "pass"),
    ("Candidates must provide copies of degree certificates and transcripts.", "pass"),
    ("Certificate of insurance required before start.", "pass"),
    ("I certify that the information provided is true and complete.", "pass"),
    ("Login credentials will be provided on your first day.", "pass"),
    ("Must be able to obtain a security clearance; certification of eligibility required.", "pass"),
    ("Proof of COVID-19 vaccination certificate is required.", "pass"),
    ("Our hospital is accredited by the Joint Commission.", "pass"),
    ("You must be authorized to work in the US; we will verify credentials during the background check.", "pass"),
    ("Required: Bachelor's degree from an accredited university and 3 years of experience.", "pass"),
    ("CPR certification required.", "fail"),
    ("CPR Certification required.", "fail"),
    ("Must hold an active PMP certification.", "fail"),
    ("BLS certification required at hire.", "fail"),
    ("Certified Archivist credential required.", "fail"),
    ("Teaching certificate required.", "fail"),
    ("Certification in Project Management required.", "fail"),
    ("Must have current First Aid and CPR certifications.", "fail"),
    ("Must obtain Salesforce Administrator certification within 6 months of hire.", "pass"),
    ("PMP certification preferred.", "pass"),
    ("Relevant professional certification required.", "unclear"),
]


@pytest.mark.parametrize("sentence,want", CERT_CASES)
def test_certification_check_on_everyday_sentences(sentence, want):
    from jobsearch import criteria
    from jobsearch.rules import certs
    from jobsearch.text import segment
    criteria.configure({"cert_filter_on": True, "allowed_prehire_certs": []}, base=criteria.NEUTRAL)
    try:
        assert certs.evaluate(segment(sentence), "u", True, []).outcome == want
    finally:
        criteria.configure(None)


RULE_CASES = [
    ("We are a Christian organization serving families.", "pass"),
    ("Applicants must be a committed Christian and sign our statement of faith.", "fail"),
    ("Requirements: active security clearance.", "fail"),
    ("Ability to obtain a security clearance is a plus.", "pass"),
    ("We do not discriminate based on religion (including Christian, Jewish, Muslim).", "pass"),
    ("Qualifications: 3 years experience. Christian faith required.", "fail"),
    ("Security clearance not required.", "pass"),
    ("Must have a valid driver's license.", "fail"),
    ("A driver's license is preferred.", "pass"),
    ("3+ years of HubSpot experience required.", "fail"),
    ("You will use HubSpot to manage campaigns.", "pass"),
    ("Experience with HubSpot or a similar CRM.", "pass"),
    ("Occasional weekend work required.", "fail"),
    ("No weekend work.", "pass"),
    ("Our clients include Christian schools and public schools.", "pass"),
]


@pytest.mark.parametrize("sentence,want", RULE_CASES)
def test_words_that_rule_out_a_job_when_required(sentence, want):
    from jobsearch import criteria
    from jobsearch.rules import custom
    from jobsearch.text import segment
    criteria.configure({"custom_rules": [{"name": "Words that rule out a job", "on": True, "reject_when": "required",
                                          "terms": ["christian", "security clearance", "driver's license", "HubSpot", "weekend work"]}]},
                       base=criteria.NEUTRAL)
    try:
        assert custom.evaluate_all(segment(sentence), "u", True)[0].outcome == want
    finally:
        criteria.configure(None)


# Sentences from a live search on 2026-11-07, allowed before hire: Salesforce Administrator, Salesforce Business Analyst.
LIVE = [  # sentences from the 2026-11-07 live search; allowed: Salesforce Administrator, Salesforce Business Analyst
 ("Salesforce Certified Administrator required", "pass"),
 ("Required: Salesforce Certified Platform Administrator (formerly Administrator).", "pass"),
 ("Required: Certified Salesforce.com Administrator", "pass"),
 ("CPQ certification deemed relevant", "pass"),
 ("An employee's position within the salary range will be based on several factors including, but not limited to, relevant education, qualifications, certifications, experience, skills, geographic location.", "pass"),
 ("The following range takes into account a wide range of factors including but not limited to, skills, experience, education, licenses, certifications, business needs, and internal equity.", "pass"),
 ("Salesforce certifications (e.g., Salesforce Administrator, Business Analyst) are a plus but not required.", "pass"),
 ("Follow iMentor's policies on credential handling, software installation, and third-party access to iMentor systems, and raise concerns early", "pass"),
 ("We are SGS – the world's leading testing, inspection and certification company.", "pass"),
 ("If you already hold AI certifications, it's a strong asset.", "pass"),
 ("Any combination of education and experience that would likely provide the required knowledge, skills and abilities as well as possession of any required licenses or certifications is qualifying.", "pass"),
 ("Not all internships include certification training by Vets2PM, as many host companies include their own internship-focused training instead.", "pass"),
 ("Any appropriate combination of relevant education, experience and/or certifications may be considered.", "pass"),
 ("We evaluate candidates on demonstrated results rather than credentials.", "pass"),
 ("All information and credentials submitted in your application must be truthful and complete.", "pass"),
 ("Required: Active Salesforce certifications: Salesforce Administrator and Salesforce Platform Developer I.", "fail"),
 ("Required: SAFe Product Owner/Product Manager certification", "fail"),
 ("Certification in Revenue Integrity required (e.g., CRCR, CHRI, CPC, CPMA).", "fail"),
 ("Required: Veeva Vault CRM Administrator certification.", "fail"),
 ("Required: Salesforce Advanced Administrator certification.", "fail"),
]


@pytest.mark.parametrize("sentence,want", LIVE)
def test_certification_check_on_live_search_sentences(sentence, want):
    from jobsearch import criteria
    from jobsearch.rules import certs
    from jobsearch.text import segment
    criteria.configure({"cert_filter_on": True, "allowed_prehire_certs": ["Salesforce Administrator", "Salesforce Business Analyst"]},
                       base=criteria.NEUTRAL)
    try:
        assert certs.evaluate(segment(sentence), "u", True, []).outcome == want
    finally:
        criteria.configure(None)


def test_company_note_listing_every_way_of_working_is_not_a_hybrid_requirement():
    """American Express, 2026-11: location "Remote, Remote, US" was failed as hybrid because of this note."""
    note = ("Depending on role and business needs, colleagues will either work onsite, in a hybrid model "
            "(combination of in-office and virtual days) or fully virtually. Remote within the United States, anywhere in the US.")
    r = location.evaluate("Remote, Remote, US", None, note, "u", True)
    assert r.outcome == PASS and r.data.get("remote") is True
    # a real hybrid requirement still fails
    assert location.evaluate("Remote, US", None, "This is a hybrid role: two days a week in our Denver office.", "u", True).outcome == FAIL


def test_remote_in_the_job_title_counts_as_advertised_remote():
    """Eleos Health via Built In, 2026-11: no location given, title "(US, Remote)"."""
    r = location.evaluate("", None, "Manage our Salesforce org.", "u", False, None, "Salesforce Administrator (US, Remote)")
    assert r.data.get("remote") is True and r.outcome != FAIL
    assert location.evaluate("", None, "Manage our Salesforce org.", "u", False, None, "Salesforce Administrator").outcome == FAIL


def test_jobs_asking_for_more_years_are_flagged_in_the_fit_column():
    from jobsearch import fit
    from jobsearch.report import _fit_cell
    f = fit.assess(segment("Requirements:\n- 8+ years of program management experience required."),
                   {"skills": [], "tenure": {"years_of_experience": 1}})
    cell = _fit_cell({"fit": __import__("json").dumps(f)})
    assert "asks 8+ years (you: 1)" in cell and "skills match" not in cell   # no skills listed: no "0 skills match"


# Review 2026-12-01: location sentences that were read wrongly (all 18 were wrong before the fix).
# Not covered: "Tel Aviv, IL" cannot be told from "Chicago, IL" without a list of cities.
LOC_CASES = [('Virginia', 'VA', 'Remote - US', 'We are unable to hire in West Virginia. Remote within the United States.', 'pass'),
    ('Indiana', 'IN', 'Remote - US', 'Except for quarterly trips to our headquarters located in Indianapolis, Indiana, this role is fully remote within the US.', 'pass'),
    ('Indiana', 'IN', 'Remote - US', 'Requirements:\n- Unable to hire in California or New York\n- Preference for candidates in Indiana or Ohio\nRemote within the United States.', 'pass'),
    ('Indiana', 'IN', 'Remote - US', 'WE ARE UNABLE TO HIRE IN CALIFORNIA. Remote within the United States.', 'pass'),
    ('Oregon', 'OR', 'Remote - US', 'We cannot employ residents of WA OR CA. Remote within the United States.', 'pass'),
    ('Ohio', 'OH', 'Virtual', 'This is a virtual position open to candidates anywhere in the United States.', 'pass'),
    ('Ohio', 'OH', 'Telework', 'Eligible for full-time telework anywhere in the United States.', 'pass'),
    ('Ohio', 'OH', 'Home Based - US', 'Home based role, anywhere in the United States.', 'pass'),
    ('New Mexico', 'NM', 'Remote - US', 'We can hire in AZ, CO, TX and UT.', 'fail'),
    ('New Mexico', 'NM', 'Remote - US', 'Applicants must currently reside in AZ, CO, TX or UT.', 'fail'),
    ('New Mexico', 'NM', 'Remote - US', 'Remote. Must reside in AZ, CO, or TX\n- Coordinate programs across our New Mexico sites', 'fail'),
    ('New Mexico', 'NM', 'Remote - US', 'This role is not available in New Mexico. Remote within the United States.', 'fail'),
    ('New Mexico', 'NM', 'Remote - US', 'Remote within the United States. Not eligible: New Mexico, Alaska, Hawaii.', 'fail'),
    ('New Mexico', 'NM', 'Remote (US) - excludes NM', 'Remote role.', 'fail'),
    ('California', 'CA', 'Toronto, ON, CA', 'Remote role.', 'notpass'),
    ('Ohio', 'OH', 'Remote - Latin America', 'Remote role across Latin America.', 'notpass'),
    ('Hawaii', 'HI', 'Remote - Continental US', 'Remote anywhere in the continental US.', 'notpass')]


@pytest.mark.parametrize("home,abbr,label,text,want", LOC_CASES)
def test_location_review_cases(home, abbr, label, text, want):
    from jobsearch import criteria
    criteria.configure({"home_state": home, "home_state_abbr": abbr, "remote_only": True}, base=criteria.NEUTRAL)
    try:
        got = location.evaluate(label, None, text, "u", True).outcome
        assert got == want if want != "notpass" else got != "pass"
    finally:
        criteria.configure(None)


# Review 2026-12-01: salary wording that was read wrongly (10 of 11 were wrong before the fix).
SAL_CASES = [(0, 90000, 0, 'Ohio', 'OH', 'Salary range: $50,000.00 - $60,000.00 per year.', 'fail'),
    (80000, 0, 0, 'Ohio', 'OH', 'Salary: $85,000.00 to $95,000.00 annually.', 'pass'),
    (0, 90000, 100000, 'Ohio', 'OH', 'Salary range: $85,000.00 - $95,000.00 per year.', 'fail'),
    (0, 90000, 100000, 'Ohio', 'OH', 'Salary: $95,000 - $105,000 + bonus.', 'pass'),
    (100000, 0, 0, 'Ohio', 'OH', 'Base salary $90,000; OTE $150,000.', 'fail'),
    (0, 80000, 0, 'Ohio', 'OH', 'Pay: $40-$48 per hour, or $83,200-$99,840 annually.', 'pass'),
    (0, 90000, 0, 'Ohio', 'OH', 'Salary range: 80,000 - 95,000 USD per year.', 'fail'),
    (0, 90000, 0, 'Ohio', 'OH', 'Salary: 105k - 125k per year.', 'pass'),
    (0, 120000, 0, 'Indiana', 'IN', 'The base salary for this role in California is $130,000 - $150,000.\nColorado: $85,000 - $95,000', 'notpass'),
    (0, 120000, 0, 'Oregon', 'OR', 'New York or San Francisco: $130,000 - $150,000\nAll other US locations: $85,000 - $95,000', 'fail'),
    (0, 90000, 0, 'Ohio', 'OH', 'Salary range: CAD $95,000 - $110,000 per year.', 'notpass')]


@pytest.mark.parametrize("single,start,end,home,abbr,text,want", SAL_CASES)
def test_salary_review_cases(single, start, end, home, abbr, text, want):
    from jobsearch import criteria
    criteria.configure({"single_min": single, "range_lower_min": start, "range_upper_gt": end,
                        "home_state": home, "home_state_abbr": abbr}, base=criteria.NEUTRAL)
    try:
        got = salary.evaluate([], text, "u", True).outcome
        assert got == want if want != "notpass" else got != "pass"
    finally:
        criteria.configure(None)


def test_salary_currency_from_careers_pages():
    from jobsearch import criteria
    criteria.configure({"single_min": 0, "range_lower_min": 90000, "range_upper_gt": 0}, base=criteria.NEUTRAL)
    try:
        band = lambda cur: [{"min": 95000, "max": 110000, "interval": "year", "currency": cur, "label": ""}]
        assert salary.evaluate(band("USD"), "", "u", True).outcome == PASS
        assert salary.evaluate(band("CAD"), "", "u", True).outcome == UNCLEAR
    finally:
        criteria.configure(None)


@pytest.mark.parametrize("sentence,allowed,want", [
    ("Required: Bachelor's degree or relevant certification.", [], "pass"),
    ("Associate degree or certificate in accounting required.", [], "pass"),
    ("Food Handlers certificate required.", ["Food Handler"], "pass"),
])
def test_certification_review_cases(sentence, allowed, want):
    from jobsearch import criteria
    criteria.configure({"cert_filter_on": True, "allowed_prehire_certs": allowed}, base=criteria.NEUTRAL)
    try:
        assert certs.evaluate(segment(sentence), "u", True, []).outcome == want
    finally:
        criteria.configure(None)


@pytest.mark.parametrize("sentence,want", [
    ("No degree required, but you must have 3+ years of Salesforce experience.", "fail"),
    ("Must have 3+ years of Salesforce experience (nice to have: Tableau).", "fail"),
    ("Salesforce experience isn't required.", "pass"),
    ("Salesforce experience is not mandatory.", "pass"),
    ("Must be able to work weekends.", "fail"),
    ("CPAs required.", "fail"),
    ("Must be available for on-call shifts.", "fail"),
    ("Must have a valid driver’s license.", "fail"),
])
def test_rule_word_review_cases(sentence, want):
    from jobsearch import criteria
    from jobsearch.rules import custom
    criteria.configure({"custom_rules": [{"name": "r", "on": True, "reject_when": "required",
                                          "terms": ["Salesforce", "weekend", "CPA", "on call", "driver's license"]}]},
                       base=criteria.NEUTRAL)
    try:
        assert custom.evaluate_all(segment(sentence), "u", True)[0].outcome == want
    finally:
        criteria.configure(None)


def test_skills_match_whole_words_only():
    from jobsearch.skills_match import SkillsMatcher
    m = SkillsMatcher({"on": "yes", "minimum_skills_matched": 1},
                      [{"name": n, "keywords": [n.lower()]} for n in ("Excel", "Grants", "Teams", "Canva", "Access")])
    assert m.matched_skills("excellent immigrant steams canvassing accessible") == []
    assert m.matched_skills("advanced excel and grant writing") == ["Excel", "Grants"]


def test_long_postings_empty_postings_and_hand_edited_settings():
    import time
    from jobsearch import criteria
    from jobsearch.classify import evaluate_posting
    from jobsearch.models import RawPosting
    criteria.configure({"remote_only": True, "cert_filter_on": True}, base=criteria.NEUTRAL)
    try:
        t = time.time()
        location.evaluate("Remote", None, "remote" + " " * 20000 + "x", "u", True)
        certs.evaluate(segment("certification required " + "a" * 20000), "u", True, [])
        assert time.time() - t < 2
        evaluate_posting(RawPosting("x", "u", "E", "T", None), {})   # no description: no crash
    finally:
        criteria.configure(None)
    c = criteria.from_settings({"salary": {"minimum_single_salary": "$100,000"},
                                "where_you_live": {"state": "Ohio", "state_abbreviation": "oh", "cities": "Columbus"}})
    assert (c["single_min"], c["home_state_abbr"], c["home_cities"]) == (100000, "OH", ["Columbus"])


@pytest.mark.parametrize("home,abbr,label,want", [
    ("Illinois", "IL", "Tel Aviv, IL", "fail"), ("Illinois", "IL", "Chicago, IL", "pass"),
    ("Delaware", "DE", "Berlin, DE", "fail"), ("New Hampshire", "NH", "Berlin, NH", "pass"),
    ("Indiana", "IN", "Bangalore, IN", "fail"), ("Indiana", "IN", "Indianapolis, IN", "pass"),
    ("Colorado", "CO", "Bogotá, CO", "fail"), ("Florida", "FL", "Panama City, FL", "pass"),
    ("Ohio", "OH", "Remote - Lima, OH", "pass"), ("New York", "NY", "Delhi, NY", "pass"),
    ("Illinois", "IL", "Cairo, IL", "pass"), ("California", "CA", "Toronto, CA", "fail"),
])
def test_foreign_cities_written_with_a_country_code(home, abbr, label, want):
    """A city counts as foreign only when followed by its own country's code: many names are also US towns."""
    from jobsearch import criteria
    criteria.configure({"home_state": home, "home_state_abbr": abbr, "remote_only": True}, base=criteria.NEUTRAL)
    try:
        assert location.evaluate(label, "remote", "Remote role.", "u", True).outcome == want
    finally:
        criteria.configure(None)


@pytest.mark.parametrize("term,text,want", [
    ("nonprofit", "a non-profit organization", True), ("non-profit", "a nonprofit organization", True),
    ("nonprofit", "non profit org", True), ("nonprofit", "non-profits", True),
    ("coordinator", "co-ordinator", True), ("preschool", "pre-school teacher", True),
])
def test_joined_and_hyphenated_words_match(term, text, want):
    import re
    from jobsearch.titles import _phrase
    assert bool(re.search(_phrase(term), text, re.I)) == want
