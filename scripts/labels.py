#!/usr/bin/env python3
"""Display names and URL slugs for companies, formats and difficulties.

The company half is a transcription of the site's own ``formatCompany`` /
``companySlug`` (``web/lib/labels.ts`` in the app repository), and it is a
transcription rather than an import because this repository has no TypeScript
toolchain and must be able to render offline from a fixture.

A transcription drifts, so it is a FALLBACK and not the source: ``company_label``
prefers the name the API itself returned for a slug (see
``catalog.fetch_company_labels``) and only reaches the rules below for a company
the API's single, capped page did not cover. The rules exist so the long tail
reads as "Capital One" rather than "Capitalone", not so this file can be the
authority on what a company is called.

``company_key`` is deliberately the same derivation the site uses for
``/problems/company/<slug>``, which means the file this repository generates for
a company and the page it links to are addressed by the same string. Two
spellings of one employer collapse onto one page here exactly as they do there.
"""

from __future__ import annotations

import re

# Tokens that stay uppercase when title-casing a slug we have no label for.
# Kept equal to the `ACRONYMS` set in the job lists' `lib/companies.mjs`: the
# two tables only agree about an employer's name while they agree about this.
# Casing never moves a slug, so an entry here is safe in a way a word break is
# not — see the note on COMPANY_LABELS below.
ACRONYMS = frozenset(
    {
        "ai", "ml", "ui", "ux", "ios", "qa", "sre", "api", "sde", "swe",
        "llm", "nlp", "hr", "it", "pm", "tpm", "em", "hp", "ibm", "kla",
        "amd", "nxp", "gm", "ge", "bmw", "sap", "usa", "uk",
    }
)

# Slugs whose real casing or word breaks title-casing cannot recover.
COMPANY_LABELS: dict[str, str] = {
    "openai": "OpenAI",
    "xai": "xAI",
    "x-ai": "xAI",
    "deepmind": "DeepMind",
    "ibm": "IBM",
    "aws": "AWS",
    "sap": "SAP",
    "nvidia": "NVIDIA",
    "tiktok": "TikTok",
    "bytedance": "ByteDance",
    "linkedin": "LinkedIn",
    "github": "GitHub",
    "gitlab": "GitLab",
    "paypal": "PayPal",
    "youtube": "YouTube",
    "doordash": "DoorDash",
    "capitalone": "Capital One",
    "goldmansachs": "Goldman Sachs",
    "jpmorgan": "JPMorgan",
    "twosigma": "Two Sigma",
    "akunacapital": "Akuna Capital",
    "walmartlabs": "Walmart Labs",
    "sofi": "SoFi",
    "scale.ai": "Scale AI",
    "scaleai": "Scale AI",
    # Casing only, below this line. An entry that inserts a SPACE changes the
    # slug (`capitalone` → `Capital One` → `capital-one`), and the slug is the
    # address of the company's page on the site — so a word break invented here
    # rather than transcribed from the site publishes a link to a page that does
    # not exist. Casing cannot do that: the slug lowercases either way. The
    # sibling job lists carry the same entries in `lib/companies.mjs`; an
    # employer that reads "Mongodb" on one list and "MongoDB" on the other is
    # the drift this closes.
    "mongodb": "MongoDB",
    "ebay": "eBay",
    "hubspot": "HubSpot",
    "geico": "GEICO",
    "okx": "OKX",
    "weride": "WeRide",
    "stackadapt": "StackAdapt",
    "crowdstrike": "CrowdStrike",
    "servicenow": "ServiceNow",
    "hashicorp": "HashiCorp",
    "digitalocean": "DigitalOcean",
    "coreweave": "CoreWeave",
    "pagerduty": "PagerDuty",
    "applovin": "AppLovin",
    "circleci": "CircleCI",
    "clickup": "ClickUp",
    "sonarsource": "SonarSource",
    "squarespace": "Squarespace",
    "elevenlabs": "ElevenLabs",
    "spacex": "SpaceX",
    "abbvie": "AbbVie",
    "epam": "EPAM",
    "pwc": "PwC",
    "kpmg": "KPMG",
    "wsp": "WSP",
    "hpe": "HPE",
    "kla": "KLA",
    "amd": "AMD",
    # Not casing: the sibling lists derive `field-ai` for this one, and a
    # registry entry is only ever found under one key.
    "fieldai": "Field AI",
    "chicagotrading": "Chicago Trading",

    # Transcribed from the site's web/lib/labels.ts (2026-11-26): the API names
    # only its 50 busiest companies, so every other employer is labelled here.
    "c3.ai": "C3 AI",
    "c3-ai": "C3 AI",
    "cvs-health": "CVS Health",
    "onemain-financial": "OneMain Financial",
    "u-s-bank": "U.S. Bank",
    "t-mobile": "T-Mobile",
    "monday-com": "monday.com",
    "booking-com": "Booking.com",
    "housing-com": "Housing.com",
    "adp": "ADP",
    "aqr": "AQR",
    "bnsf": "BNSF",
    "cibc": "CIBC",
    "drw": "DRW",
    "imc": "IMC",
    "sig": "SIG",
    "wex": "WEX",
    "buildops": "BuildOps",
    "cargurus": "CarGurus",
    "datologyai": "DatologyAI",
    "docusign": "DocuSign",
    "doubleverify": "DoubleVerify",
    "eliseai": "EliseAI",
    "falconx": "FalconX",
    "floqast": "FloQast",
    "furtherai": "FurtherAI",
    "gofundme": "GoFundMe",
    "hellofresh": "HelloFresh",
    "indmoney": "INDmoney",
    "mathworks": "MathWorks",
    "pharmeasy": "PharmEasy",
    "phonepe": "PhonePe",
    "playstation": "PlayStation",
    "plusai": "PlusAI",
    "stubhub": "StubHub",
    "uipath": "UiPath",
    "vmware": "VMware",
    "wisdomai": "WisdomAI",
    "ziprecruiter": "ZipRecruiter",
    "otter-ai": "Otter.ai",
    "axq-capital": "AXQ Capital",
    "pdt-partners": "PDT Partners",
    "stanley-black-and-decker": "Stanley Black & Decker",
    "x-twitter": "X (Twitter)",
    "aiprise": "AiPrise",
    "cred": "CRED",
    "inpost": "InPost",
    "iqm": "IQM",
    "ninjatrader": "NinjaTrader",
    "onepay": "OnePay",
    "rapidsos": "RapidSOS",
    "socialpilot": "SocialPilot",
    "taskrabbit": "TaskRabbit",
    # 2026-11-26: these five move the company folder too (atandt -> at-and-t ...),
    # matching the site, whose old company URLs redirect to the new slug.
    "ziphq": "ZipHQ",
    "atandt": "AT&T",
    "deshaw": "D. E. Shaw",
    "generalmotors": "General Motors",
    "sigmacomputing": "Sigma Computing",
    "tradedesk": "The Trade Desk",
    # Two spellings of one employer, filed under the one the site's page uses.
    "at-t": "AT&T",
    "janestreet": "Jane Street",
    "jumptrading": "Jump Trading",
    "purestorage": "Pure Storage",
    "xiaohongshu": "RedNote",
}

#: Folders that were published under another spelling of their company. The old
#: address keeps a page that points at the folder in use now.
MOVED_FOLDERS = ("at-t", "janestreet", "jumptrading", "purestorage", "xiaohongshu")

#: Names for the pages only, by folder name. Unlike COMPANY_LABELS these never
#: take part in :func:`company_key`, so an entry may add a space or an ampersand
#: without moving a company's folder or its page on the site.
DISPLAY_NAMES: dict[str, str] = {
    "alarm-com": "Alarm.com",
    "auxoai": "AuxoAI",
    "bamtech-media": "BAMTECH Media",
    "bank-of-america": "Bank of America",
    "better-com": "Better.com",
    "bharatpe": "BharatPe",
    "bitgo": "BitGo",
    "blackrock": "BlackRock",
    "bnp-paribas": "BNP Paribas",
    "bny-mellon": "BNY Mellon",
    "cars24": "CARS24",
    "character-ai": "Character.AI",
    "clickhouse": "ClickHouse",
    "coindcx": "CoinDCX",
    "dp-world": "DP World",
    "dtcc": "DTCC",
    "evenup": "EvenUp",
    "factset": "FactSet",
    "fleetworks": "FleetWorks",
    "flextrade": "FlexTrade",
    "gep": "GEP",
    "getmyparking": "GetMyParking",
    "godaddy": "GoDaddy",
    "goodscore": "GoodScore",
    "goto": "GoTo",
    "greyorange": "GreyOrange",
    "hackerearth": "HackerEarth",
    "hackerrank": "HackerRank",
    "heygen": "HeyGen",
    "honda-r-d": "Honda R&D",
    "hsbc": "HSBC",
    "huggingface": "Hugging Face",
    "hyperverge": "HyperVerge",
    "idfc-first-bank": "IDFC First Bank",
    "indiamart": "IndiaMART",
    "inmobi": "InMobi",
    "ixl-learning": "IXL Learning",
    "lotusflare": "LotusFlare",
    "lseg": "LSEG",
    "makemytrip": "MakeMyTrip",
    "mckinsey": "McKinsey",
    "mckinsey-company": "McKinsey",
    "media-net": "Media.net",
    "mobilecoin": "MobileCoin",
    "moodys": "Moody's",
    "multicoreware": "MulticoreWare",
    "mygate": "MyGate",
    "natwest": "NatWest",
    "netapp": "NetApp",
    "nike-inc": "Nike",
    "onetrust": "OneTrust",
    "oyo-rooms": "OYO Rooms",
    "paypay": "PayPay",
    "peoplestrong": "PeopleStrong",
    "pony-ai": "Pony.ai",
    "qrt": "QRT",
    "quitsure": "QuitSure",
    "rednote": "RedNote",
    "ro-co": "Ro",
    "sambanova-systems": "SambaNova Systems",
    "seekout": "SeekOut",
    "snap-inc": "Snap",
    "squadstack-ai": "SquadStack.ai",
    "tabapay": "TabaPay",
    "tcs": "TCS",
    "theoremone": "TheoremOne",
    "tripjack": "TripJack",
    "truefoundry": "TrueFoundry",
    "ukg": "UKG",
    "wework": "WeWork",
    "workboard": "WorkBoard",
    "yellow-ai": "Yellow.ai",
    "zomato-eternal": "Zomato (Eternal)",
    "zoominfo": "ZoomInfo",
    "zopsmart": "ZopSmart",
    "zs": "ZS",
}

#: What a question asks for, in the order the pages list it: ``key -> name``.
#: The key is the address of the format's page, and where the site has a
#: question type of its own the key is that type.
FORMATS: dict[str, str] = {
    "algorithm": "Coding",
    "sql": "SQL",
    "object-oriented-programming": "OOD / LLD",
    "ai-coding": "AI coding",
    "system-design": "System design",
    "debugging": "Debugging",
    "probability": "Probability",
    "statistics": "Statistics",
    "machine-learning": "Machine learning",
    "cs-fundamentals": "CS fundamentals",
    "product-case": "Product case",
    "behavioral": "Behavioral",
    "concept": "Concept",
}

#: Questions answered in writing share one ``type``; ``typeLabel`` says what they
#: ask. A label not listed here reads as "Concept" until it is.
FORMAT_BY_LABEL: dict[str, str] = {
    "Low-Level Design": "object-oriented-programming",
    "Object-Oriented Programming": "object-oriented-programming",
    "Distributed Systems": "system-design",
    "Production Troubleshooting": "debugging",
    "Probability & Brainteasers": "probability",
    "Trading & Market Making": "probability",
    "Statistics & Data Analysis": "statistics",
    "ML & AI Fundamentals": "machine-learning",
    "ML Coding": "machine-learning",
    "ML System Design": "machine-learning",
    "CS Fundamentals": "cs-fundamentals",
    "Concurrency": "cs-fundamentals",
    "Data Structures & Algorithms": "cs-fundamentals",
    "Frontend": "cs-fundamentals",
    "Product & Business Case": "product-case",
    "Behavioral Stories": "behavioral",
    "Motivation & Culture Fit": "behavioral",
    "Project Deep Dive": "behavioral",
}


def question_format(type_: str, type_label: str) -> str:
    """The key in :data:`FORMATS` of a question with the site's ``type``."""
    if type_ in FORMATS:
        return type_
    if type_ == "low-level-design":
        return "object-oriented-programming"
    return FORMAT_BY_LABEL.get(type_label, "concept")


DIFFICULTY_LABELS: dict[str, str] = {"easy": "Easy", "medium": "Medium", "hard": "Hard"}


def slugify(label: str) -> str:
    slug = label.lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", "-", slug).strip("-")


def titleize(value: str) -> str:
    parts = [part for part in re.split(r"[-_\s]+", value) if part]
    return " ".join(part.upper() if part in ACRONYMS else part[:1].upper() + part[1:] for part in parts)


def company_label(company: str, api_labels: dict[str, str] | None = None) -> str:
    """The display name for a stored company value.

    Free text the catalog stores as authored (anything with a space or a capital)
    is left exactly as written — the same rule the site applies, and the reason
    "Susquehanna International Group" does not come back mangled.
    """
    raw = company.strip()
    if not raw:
        return ""
    if api_labels:
        exact = api_labels.get(raw) or api_labels.get(raw.lower())
        if exact:
            return exact
    key = raw.lower()
    if key in COMPANY_LABELS:
        return COMPANY_LABELS[key]
    if any(character.isupper() for character in raw) or " " in raw:
        return raw
    return titleize(key)


def company_key(company: str, api_labels: dict[str, str] | None = None) -> str:
    """The slug a company's page is filed under — the site's own derivation."""
    return slugify(company_label(company, api_labels))


def display_name(key: str, label: str) -> str:
    """What the pages call the company filed under ``key``."""
    return DISPLAY_NAMES.get(key, label)


#: Interview rounds, in the order a candidate meets them.
ROUNDS: dict[str, str] = {
    "oa": "OA",
    "phone-screen": "Phone screen",
    "onsite": "Onsite",
    "take-home": "Take-home",
}

#: The site's seniority ladder, lowest first.
LEVELS: dict[str, str] = {
    "intern": "Intern",
    "new-grad": "New grad",
    # The rung of L4 / E4 / SDE II; the site labels it "Junior / Mid".
    "junior": "Mid",
    "senior": "Senior",
    "staff-plus": "Staff+",
    "manager": "Manager",
}
