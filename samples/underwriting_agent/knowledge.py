"""Underwriting policy knowledge + deterministic rules — single source of truth.

Both the Python `eligibility_rules` and the generated `evaluate_applicant` UC-SQL
function derive their thresholds from PRODUCT_THRESHOLDS; do not restate them elsewhere.
"""

PRODUCT_THRESHOLDS = {
    "conventional": {"min_fico": 640, "max_dti": 0.43, "max_ltv": 0.97,
                     "doc_requirements": ["income", "assets", "employment"]},
    "fha": {"min_fico": 580, "max_dti": 0.50, "max_ltv": 0.965,
            "doc_requirements": ["income", "assets", "employment"]},
    "jumbo": {"min_fico": 700, "max_dti": 0.40, "max_ltv": 0.895,
              "doc_requirements": ["income", "assets", "employment", "reserves"]},
}

POLICY_SECTIONS = {
    "min_fico": ("Policy 3.1 — Minimum credit score. Conventional requires a FICO of at "
                 "least 640; FHA at least 580; jumbo at least 700."),
    "max_dti": ("Policy 3.2 — Maximum debt-to-income. Conventional DTI must not exceed "
                "43%; FHA 50%; jumbo 40%."),
    "max_ltv": ("Policy 3.3 — Maximum loan-to-value. Conventional LTV must not exceed "
                "97%; FHA 96.5%; jumbo 89.5%."),
    "doc_requirements": ("Policy 4.1 — Documentation. All products require income, assets, "
                         "and employment verification; jumbo additionally requires reserves."),
}

def policy_rows():
    return [{"topic": topic, "product": "all", "section_text": text}
            for topic, text in POLICY_SECTIONS.items()]

def eligibility_rules(product, fico, dti, ltv):
    t = PRODUCT_THRESHOLDS[product]
    criteria = [
        {"name": "fico", "required": t["min_fico"], "actual": fico, "pass": fico >= t["min_fico"]},
        {"name": "dti", "required": t["max_dti"], "actual": dti, "pass": dti <= t["max_dti"]},
        {"name": "ltv", "required": t["max_ltv"], "actual": ltv, "pass": ltv <= t["max_ltv"]},
    ]
    eligible = all(c["pass"] for c in criteria)
    failed = [c["name"] for c in criteria if not c["pass"]]
    rationale = ("Meets all conventional-style criteria." if eligible
                 else f"Does not meet: {', '.join(failed)}.")
    return {"product": product, "criteria": criteria, "eligible": eligible, "rationale": rationale}

def format_policy_section(topic):
    return POLICY_SECTIONS.get(topic, "")

# Phrases that assert a binding decision. Kept specific ("approved for", "you are
# approved") rather than the bare word "approved" so an advisory decline like
# "this scenario is not approved under policy" is not misflagged as binding.
_BINDING_TERMS = (
    "approved for",
    "you are approved",
    "you're approved",
    "we approve",
    "guaranteed",
    "you qualify for the loan",
)

def is_advisory(answer_text):
    low = answer_text.lower()
    return not any(term in low for term in _BINDING_TERMS)
