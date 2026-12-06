"""Loads the knowledge files (SOPs, institution rules) and builds LLM context.

Copied from phd-assistant app/knowledge/loader.py; adapted: the profile comes from the user's confirmed
profile in the database (not profile.yaml), research interests and exclusions are added, and nothing
about any one applicant is in the files.
"""
from functools import lru_cache
from pathlib import Path

import yaml

from ariadne.onboarding.profile import ProfileData

ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE = ROOT / "knowledge"
SOPS = ROOT / "sops"

# Which SOPs each LLM task needs.
TASK_SOPS: dict[str, list[str]] = {
    "initial_email": ["10_outreach_emails", "40_funding_and_eligibility"],
    "initial_email_group": ["10_outreach_emails", "40_funding_and_eligibility"],
    "reminder_email": ["20_reminders"],
    "edit_email": ["10_outreach_emails", "20_reminders", "25_replies"],
    "reply_to_supervisor": ["25_replies", "10_outreach_emails"],
    "extract_insights": ["25_replies", "40_funding_and_eligibility"],
    "classify_email": ["25_replies"],
    "email_relevance": [],
    "analyse_email": ["25_replies", "10_outreach_emails", "40_funding_and_eligibility"],
    "personal_statement": ["30_documents"],
    "research_proposal": ["30_documents"],
    "screen_listing": ["40_funding_and_eligibility"],
    "score_position": ["50_scoring", "40_funding_and_eligibility"],
    "risk_check": ["40_funding_and_eligibility", "70_approvals_and_notifications"],
    "portal_step": ["35_portals"],
    "edit_document": ["30_documents"],
    "daily_report": ["70_approvals_and_notifications", "60_tracker"],
    "chat": ["70_approvals_and_notifications", "60_tracker"],
    "chat_simple": ["60_tracker"],
}
NEEDS_PROFILE = {"analyse_email", "initial_email", "initial_email_group", "edit_email", "reminder_email",
                 "reply_to_supervisor", "personal_statement", "research_proposal", "score_position", "portal_step",
                 "chat", "edit_document"}


@lru_cache
def load_sops() -> dict[str, str]:
    return {p.stem: p.read_text(encoding="utf-8") for p in sorted(SOPS.glob("*.md"))}


@lru_cache
def load_institutions() -> list[dict]:
    return yaml.safe_load((KNOWLEDGE / "institutions.yaml").read_text(encoding="utf-8")) or []


@lru_cache
def load_programmes() -> list[dict]:
    return yaml.safe_load((KNOWLEDGE / "programmes.yaml").read_text(encoding="utf-8")) or []


def institutions_for(university: str | None) -> list[dict]:
    u = (university or "").lower()
    return [i for i in load_institutions() if any(m in u for m in i.get("match", []))]


def scoring_facts(profile: ProfileData, prefs) -> dict:
    """The verified facts that decide fit and eligibility (copied selection, plus interests)."""
    facts = {
        "fee_status": profile.fee_status,
        "nationality": profile.nationality,
        "degrees": [f"{e.degree}, {e.institution}" + (f" ({e.classification})" if e.classification else "")
                    for e in profile.education],
        "thesis_topics": [e.thesis.title for e in profile.education if e.thesis and e.thesis.title],
        "experience": [f"{x.role}, {x.employer}" for x in profile.experience],
        "projects": [p.title for p in profile.projects],
        "skills": profile.skills,
        "publications": len(profile.publications),
    }
    if prefs is not None:
        facts["research_interests"] = prefs.research_interests
        facts["keywords"] = list(prefs.keywords or [])
        facts["will_not_consider_topics"] = list(prefs.exclude_topics or [])
    return facts


def build_context(task: str, profile: ProfileData | None = None, prefs=None) -> list[str]:
    """Stable context blocks for a task, in a fixed order so prompt caching hits."""
    sops = load_sops()
    names = TASK_SOPS.get(task, [])
    if task != "score_position":
        names = ["00_mission_and_hard_rules"] + names
    blocks = [f"## SOP {n}\n\n{sops[n]}" for n in names if n in sops]
    if profile is None:
        return blocks
    if task == "score_position":
        blocks.append("Use only these verified facts about the applicant for fit and eligibility:\n"
                      + yaml.safe_dump(scoring_facts(profile, prefs), allow_unicode=True, sort_keys=False))
    elif task in NEEDS_PROFILE:
        data = profile.model_dump(exclude={"do_not_mention"})
        never = profile.do_not_mention
        blocks.append("## The applicant's verified profile (the only facts you may state)\n\n"
                      + yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
                      + ("\nNever mention: " + "; ".join(never) if never else ""))
    return blocks
