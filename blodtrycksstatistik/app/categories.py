"""Blood pressure classification of single readings.

Highest matching category wins (a reading with 128/91 is stage 2 / grade 1,
because the diastolic value decides). Thresholds are office-measurement
guidelines; the export says so.
"""

SCHEMES = ("acc_aha", "esc_esh", "none")

# (key, test(sys, dia)) from most to least severe
_ACC_AHA = (
    ("crisis", lambda s, d: s > 180 or d > 120),
    ("stage2", lambda s, d: s >= 140 or d >= 90),
    ("stage1", lambda s, d: s >= 130 or d >= 80),
    ("elevated", lambda s, d: s >= 120),
    ("normal", lambda s, d: True),
)

_ESC_ESH = (
    ("grade3", lambda s, d: s >= 180 or d >= 110),
    ("grade2", lambda s, d: s >= 160 or d >= 100),
    ("grade1", lambda s, d: s >= 140 or d >= 90),
    ("high_normal", lambda s, d: s >= 130 or d >= 85),
    ("normal", lambda s, d: s >= 120 or d >= 80),
    ("optimal", lambda s, d: True),
)

_RULES = {"acc_aha": _ACC_AHA, "esc_esh": _ESC_ESH}

# Severity level 0..4 drives the colour; shared across schemes
LEVEL = {
    "optimal": 0,
    "normal": 0,
    "elevated": 1,
    "high_normal": 1,
    "stage1": 2,
    "grade1": 2,
    "stage2": 3,
    "grade2": 3,
    "crisis": 4,
    "grade3": 4,
}

LABELS = {
    "sv": {
        "optimal": "Optimalt",
        "normal": "Normalt",
        "elevated": "Förhöjt",
        "high_normal": "Högt normalt",
        "stage1": "Hypertoni steg 1",
        "stage2": "Hypertoni steg 2",
        "crisis": "Hypertensiv kris",
        "grade1": "Hypertoni grad 1",
        "grade2": "Hypertoni grad 2",
        "grade3": "Hypertoni grad 3",
    },
    "en": {
        "optimal": "Optimal",
        "normal": "Normal",
        "elevated": "Elevated",
        "high_normal": "High normal",
        "stage1": "Hypertension stage 1",
        "stage2": "Hypertension stage 2",
        "crisis": "Hypertensive crisis",
        "grade1": "Grade 1 hypertension",
        "grade2": "Grade 2 hypertension",
        "grade3": "Grade 3 hypertension",
    },
}

SCHEME_NAMES = {
    "sv": {
        "acc_aha": "ACC/AHA 2017",
        "esc_esh": "ESC/ESH 2018",
        "none": "Ingen klassificering",
    },
    "en": {
        "acc_aha": "ACC/AHA 2017",
        "esc_esh": "ESC/ESH 2018",
        "none": "No classification",
    },
}


def order(scheme):
    """Category keys from least to most severe."""
    return [key for key, _ in reversed(_RULES.get(scheme, ()))]


def classify(scheme, sys, dia):
    rules = _RULES.get(scheme)
    if not rules or sys is None or dia is None:
        return None
    for key, test in rules:
        if test(sys, dia):
            return key
    return None


def label(key, lang):
    if key is None:
        return ""
    return LABELS.get(lang, LABELS["en"]).get(key, key)
