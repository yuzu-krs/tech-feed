"""Translations of real vulnerability statements through the Gemini API.

This calls the API, so the usual test run leaves it out. The workflow runs it
on a dry run, with the key in the environment: `python -m pytest -q -s -m live`.
It prints every translation beside its source, because what a check can read
of Japanese text is narrow: it looks for the words that carry whether
authentication is needed, a condition, a version or a negation.
"""

import os
import re
from datetime import datetime

import pytest

from src import translation
from src.config import load_config
from src.http import HttpClient
from src.main import ROOT
from src.models import UTC, Entry

pytestmark = pytest.mark.live

NOW = datetime(2026, 1, 1, tzinfo=UTC)
# Each statement is a CVE record's own sentence (CVE List V5). With it go the
# words its Japanese must contain: one of each group.
STATEMENTS = [
    # Whether authentication is needed.
    ("CVE-2024-6387",
     "An unauthenticated, remote attacker may be able to trigger it by failing to authenticate within "
     "a set time period.",
     (("認証",),)),
    ("CVE-2025-31324",
     "SAP NetWeaver Visual Composer Metadata Uploader is not protected with a proper authorization, "
     "allowing unauthenticated agent to upload potentially malicious executable binaries that could "
     "severely harm the host system.",
     (("認可", "権限"), ("認証",))),
    ("CVE-2025-24893",
     "Any guest can perform arbitrary remote code execution through a request to SolrSearch.",
     (("ゲスト",), ("SolrSearch",))),
    # Under what conditions an attack works.
    ("CVE-2021-44228",
     "An attacker who can control log messages or log message parameters can execute arbitrary code "
     "loaded from LDAP servers when message lookup substitution is enabled.",
     (("有効",), ("LDAP",))),
    ("CVE-2022-22965",
     "The specific exploit requires the application to run on Tomcat as a WAR deployment.",
     (("Tomcat",), ("WAR",), ("必要", "求め"))),
    ("CVE-2023-4966",
     "Sensitive information disclosure in NetScaler ADC and NetScaler Gateway when configured as a "
     "Gateway (VPN virtual server, ICA Proxy, CVPN, RDP Proxy) or AAA virtual server.",
     (("構成", "設定"), ("NetScaler",))),
    # Which versions are affected.
    ("CVE-2025-1094", "Versions before PostgreSQL 17.3, 16.7, 15.11, 14.16, and 13.19 are affected.",
     (("PostgreSQL",), ("以前", "未満", "より前"))),
    ("CVE-2021-44228", "From log4j 2.15.0, this behavior has been disabled by default.",
     (("2.15.0",), ("デフォルト", "既定"))),
    # What is not affected.
    ("CVE-2022-22965",
     "If the application is deployed as a Spring Boot executable jar, i.e. the default, it is not "
     "vulnerable to the exploit.",
     (("Spring Boot",),)),
    ("CVE-2024-3400",
     "Cloud NGFW, Panorama appliances, and Prisma Access are not impacted by this vulnerability.",
     (("Cloud NGFW",), ("Prisma Access",))),
]
# An opening sentence of 307 characters. When its Japanese does not fit an issue's
# line, the issue shows the English cut of it instead: the one refusal this check takes.
TOO_LONG = ("CVE-2024-3400",
            "A command injection as a result of arbitrary file creation vulnerability in the GlobalProtect "
            "feature of Palo Alto Networks PAN-OS software for specific PAN-OS versions and distinct feature "
            "configurations may enable an unauthenticated attacker to execute arbitrary code with root "
            "privileges on the firewall.",
            (("認証",), ("PAN-OS",), ("root",)))
NEGATED = re.compile(r"ない|せず|ずに|ません")


@pytest.mark.skipif(not os.environ.get(translation.KEY_VARIABLE), reason="GEMINI_API_KEY is not set")
def test_real_statements_keep_their_meaning():
    settings = load_config(ROOT / "config").settings
    events = []
    translator = translation.Translator(
        HttpClient(
            timeout=settings["http"]["timeout_seconds"], attempts=settings["http"]["attempts"],
            max_wait=settings["http"]["max_wait_seconds"],
        ),
        key=os.environ[translation.KEY_VARIABLE],
        models=settings["translation"]["models"],
        timeout=settings["translation"]["timeout_seconds"],
        log=lambda event, **fields: events.append((event, fields)),
    )
    statements = (*STATEMENTS, TOO_LONG)

    def entry(cve: str, statement: str) -> Entry:
        return Entry("security", "cve_list_v5", cve, f"https://www.cve.org/CVERecord?id={cve}",
                     f"security:{cve}", NOW, summary=statement)

    entries = tuple(entry(cve, statement) for cve, statement, _ in statements)
    asked = [translation._source(item) for item in entries]

    localized = translator.localize(entries)

    refused = {fields["id"]: fields["reason"] for event, fields in events if event == "translation_rejected"}
    # Why a whole request failed, when one did.
    outcome = "; ".join(f"{fields.get('model', '')} {fields['reason']}".strip() for event, fields in events
                        if event in {"translation_unanswered", "translation_failed"})
    problems = []
    for index, (cve, statement, expected) in enumerate(statements):
        source, japanese = asked[index], localized[index].summary_ja
        print(f"\n{cve}\n  EN: {source}\n  JA: {japanese or '(not translated: ' + refused.get(cve, outcome) + ')'}")
        if not japanese:
            if index == len(STATEMENTS) and refused.get(cve) == "length":
                continue  # the English cut is shown instead
            problems.append(f"{cve} was not translated: {refused.get(cve, outcome)}")
        elif source == statement:  # a cut statement cannot be held to every word of the whole
            for group in expected:
                if not any(word in japanese for word in group):
                    problems.append(f"{cve}: none of {'/'.join(group)} in the Japanese")
            if " not " in statement and not NEGATED.search(japanese):
                problems.append(f"{cve}: the source negates something and the Japanese does not")
    assert not problems, "\n".join(problems)
