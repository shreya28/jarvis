"""Explainable categorisation (ADR 0014): the owner's rules, then keyword rules, then defaults.

Every result carries its source and a reason in plain words, so the owner can see why and correct it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

INCOME = "Income"
TRANSFERS = "Transfers"
REFUNDS = "Refunds"
OTHER = "Other"

CATEGORIES: tuple[str, ...] = (
    "Food & dining",
    "Groceries",
    "Transport",
    "Travel",
    "Shopping",
    "Bills & utilities",
    "Rent & housing",
    "Subscriptions",
    "Entertainment",
    "Health",
    "Education",
    "Personal care",
    "Insurance",
    "Investments",
    "EMI & loans",
    "Fees & charges",
    "Cash withdrawal",
    "Gifts & donations",
    OTHER,
    INCOME,
    REFUNDS,
    TRANSFERS,
)
# Not spending and not income: moving money between the owner's own accounts, paying the card bill.
NEUTRAL = frozenset({TRANSFERS})

# (category, words). Matched on whole words in the merchant and narration, lower-case. Order matters: the
# first match wins, so specific services come before broad words.
_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        TRANSFERS,
        (
            "self transfer",
            "own account",
            "to self",
            "self",
            "credit card payment",
            "cc payment",
            "card payment",
            "cred club",
            "sweep",
            "fd booking",
            "fixed deposit",
            "rd installment",
        ),
    ),
    (
        "Subscriptions",
        (
            "netflix",
            "spotify",
            "hotstar",
            "jiohotstar",
            "prime video",
            "amazon prime",
            "youtube premium",
            "google one",
            "icloud",
            "apple services",
            "zee5",
            "sonyliv",
            "gaana",
            "jiosaavn",
            "chatgpt",
            "openai",
            "notion",
            "canva",
            "adobe",
            "microsoft 365",
            "linkedin premium",
            "subscription",
            "membership",
        ),
    ),
    (
        "Food & dining",
        (
            "swiggy",
            "zomato",
            "eatsure",
            "dominos",
            "domino s",
            "pizza hut",
            "kfc",
            "mcdonald",
            "mcdonalds",
            "starbucks",
            "burger king",
            "subway",
            "chaayos",
            "cafe",
            "restaurant",
            "hotel",
            "bakery",
            "canteen",
            "mess",
            "food",
            "tea",
            "coffee",
            "biryani",
        ),
    ),
    (
        "Groceries",
        (
            "blinkit",
            "zepto",
            "instamart",
            "bigbasket",
            "big basket",
            "dmart",
            "d mart",
            "jiomart",
            "more retail",
            "reliance fresh",
            "nature s basket",
            "kirana",
            "grocery",
            "groceries",
            "supermarket",
            "vegetables",
            "milk",
            "dairy",
            "stores",
        ),
    ),
    (
        "Transport",
        (
            "uber",
            "ola",
            "rapido",
            "namma yatri",
            "metro",
            "bmtc",
            "best bus",
            "ksrtc",
            "auto rickshaw",
            "fuel",
            "petrol",
            "diesel",
            "indian oil",
            "iocl",
            "hpcl",
            "bpcl",
            "fastag",
            "parking",
            "cab",
            "taxi",
        ),
    ),
    (
        "Travel",
        (
            "irctc",
            "makemytrip",
            "goibibo",
            "cleartrip",
            "ixigo",
            "redbus",
            "indigo",
            "air india",
            "vistara",
            "akasa",
            "spicejet",
            "oyo",
            "airbnb",
            "booking com",
            "agoda",
            "railway",
            "flight",
        ),
    ),
    (
        "Shopping",
        (
            "amazon",
            "flipkart",
            "myntra",
            "ajio",
            "meesho",
            "nykaa",
            "tata cliq",
            "croma",
            "reliance digital",
            "decathlon",
            "ikea",
            "lenskart",
            "shopping",
            "mall",
            "store",
        ),
    ),
    (
        "Bills & utilities",
        (
            "airtel",
            "jio",
            "vodafone",
            "vi prepaid",
            "bsnl",
            "electricity",
            "bescom",
            "tneb",
            "tangedco",
            "msedcl",
            "bses",
            "tata power",
            "adani electricity",
            "water bill",
            "gas bill",
            "indane",
            "bharat gas",
            "hp gas",
            "broadband",
            "act fibernet",
            "recharge",
            "dth",
            "tata play",
            "postpaid",
            "prepaid",
            "utility",
            "bill",
        ),
    ),
    (
        "Rent & housing",
        ("rent", "house rent", "landlord", "maintenance", "society", "pg rent", "hostel", "nobroker"),
    ),
    (
        "Entertainment",
        (
            "bookmyshow",
            "pvr",
            "inox",
            "cinepolis",
            "movie",
            "concert",
            "steam",
            "playstation",
            "gaming",
            "dream11",
        ),
    ),
    (
        "Health",
        (
            "apollo",
            "pharmeasy",
            "netmeds",
            "1mg",
            "tata 1mg",
            "medplus",
            "pharmacy",
            "chemist",
            "hospital",
            "clinic",
            "diagnostic",
            "lab",
            "doctor",
            "practo",
            "cult fit",
            "cultfit",
            "gym",
        ),
    ),
    (
        "Education",
        (
            "coursera",
            "udemy",
            "unacademy",
            "byju",
            "upgrad",
            "college",
            "university",
            "school",
            "tuition",
            "exam fee",
            "course",
            "books",
            "stationery",
        ),
    ),
    ("Personal care", ("salon", "spa", "urban company", "barber", "parlour", "parlor")),
    ("Insurance", ("insurance", "lic", "policybazaar", "premium", "acko", "star health", "hdfc ergo")),
    (
        "Investments",
        (
            "zerodha",
            "groww",
            "upstox",
            "kuvera",
            "mutual fund",
            "sip",
            "nps",
            "ppf",
            "smallcase",
            "indmoney",
            "angel one",
        ),
    ),
    ("EMI & loans", ("emi", "loan", "bajaj finserv", "home loan", "personal loan", "repayment")),
    (
        "Fees & charges",
        (
            "charges",
            "charge",
            "fee",
            "gst",
            "penalty",
            "late fee",
            "annual fee",
            "sms alert",
            "amc",
            "debit card fee",
            "chrg",
            "chgs",
        ),
    ),
    ("Cash withdrawal", ("atm withdrawal", "atm", "cash withdrawal", "nwd", "eaw")),
    ("Gifts & donations", ("donation", "temple", "charity", "gift", "ngo")),
)
_INCOME_WORDS = (
    "salary",
    "stipend",
    "payroll",
    "sal ",
    "wages",
    "interest",
    "int pd",
    "int credit",
    "dividend",
    "bonus",
    "incentive",
    "freelance",
    "invoice",
    "scholarship",
    "pension",
)
_REFUND_WORDS = ("refund", "reversal", "reversed", "cashback", "chargeback", "rev ")

_COMPILED = [
    (cat, re.compile(r"(?<![a-z0-9])(" + "|".join(re.escape(w) for w in words) + r")(?![a-z0-9])"))
    for cat, words in _KEYWORDS
]
_INCOME_RE = re.compile(
    r"(?<![a-z0-9])(" + "|".join(re.escape(w.strip()) for w in _INCOME_WORDS) + r")(?![a-z0-9])"
)
_REFUND_RE = re.compile(
    r"(?<![a-z0-9])(" + "|".join(re.escape(w.strip()) for w in _REFUND_WORDS) + r")(?![a-z0-9])"
)


@dataclass(slots=True, frozen=True)
class Category:
    name: str
    source: str  # rule | keyword | default | owner
    reason: str


def _text(merchant: str, description: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", f"{merchant} {description}".lower())


def categorise(
    merchant: str, description: str, direction: str, rules: dict[str, str] | None = None
) -> Category:
    """`rules`: the owner's merchant-key → category map (learned from their corrections)."""
    from jarvis.modules.finance.parse import merchant_key

    key = merchant_key(merchant)
    if rules and key in rules:
        return Category(rules[key], "rule", f"Your rule: {merchant} → {rules[key]}.")
    text = _text(merchant, description)
    if direction == "credit":
        if m := _REFUND_RE.search(text):
            return Category(REFUNDS, "keyword", f"Money in with “{m.group(1)}” in the narration.")
        if m := _INCOME_RE.search(text):
            return Category(INCOME, "keyword", f"Money in with “{m.group(1)}” in the narration.")
    for cat, pattern in _COMPILED:
        if m := pattern.search(text):
            if direction == "credit" and cat not in (TRANSFERS,):
                return Category(REFUNDS, "keyword", f"Money in from {m.group(1)}, usually a refund.")
            return Category(cat, "keyword", f"“{m.group(1)}” in the merchant or narration.")
    if direction == "credit":
        return Category(INCOME, "default", "Money in without a known source.")
    return Category(OTHER, "default", "No rule matched.")


def counts_as_spending(category: str, direction: str) -> bool:
    return direction == "debit" and category not in NEUTRAL


def counts_as_income(category: str, direction: str) -> bool:
    return direction == "credit" and category not in NEUTRAL and category != REFUNDS
