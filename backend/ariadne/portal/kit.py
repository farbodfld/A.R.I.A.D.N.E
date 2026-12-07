"""Option B: the kit for the user's own Claude Project with Claude in Chrome (no API cost for portals).

Generated once per user (again whenever they want, e.g. after changing their name), not per position:
data/portals/u<user>/claude-portal-kit/PROJECT_INSTRUCTIONS.md and skills/portal-apply/SKILL.md (also zipped as
portal-apply.zip, ready to upload as a skill). The user creates a Claude Project once, pastes the instructions,
adds the skill and connects the folder data/portals/u<user>/; after that they type "portal 301" in that session.
"""
import io
import zipfile
from pathlib import Path

from sqlalchemy.orm import Session

from ariadne.db.tenancy import current_tenant
from ariadne.knowledge.loader import load_sops
from ariadne.onboarding import profile as profile_svc
from ariadne.portal.pack import user_dir

KIT = "claude-portal-kit"

INSTRUCTIONS = """# PhD portal applications for {name}

This project fills university PhD application portals for {name}, using portal packs prepared by ARIADNE.

The connected folder holds one folder per position, named by its ARIADNE number (for example `301/`):
- `portal_pack.json`: the exact facts (position, deadline, programme cap, institution rules, contact history,
  referees, English evidence, fee status, what is left for {name}).
- `Portal_Pack.md`: the same, to read.
- `files/`: the files to upload (CV, transcripts, certificates, and the statement, proposal or university template
  ARIADNE has for this position).

When {name} types `portal <number>`, use the portal-apply skill.

Hard rules:
- {name} logs in, creates accounts, types passwords, passport and visa details, answers immigration questions,
  signs declarations, pays fees and presses Submit. Never do any of these.
- Use only facts in the pack and in the files. Never invent grades, dates, addresses or answers.
- Never contact a referee or trigger a reference request without asking {name} first.
- Never use a dash as a sentence connector in anything written for {name}.
"""

SKILL = """---
name: portal-apply
description: Use when {name} types "portal <number>" (or asks to fill or start the portal for a PhD position): read its pack from the connected ARIADNE portals folder, write documents on the university's template, and fill the portal in Chrome up to Submit.
---

# Fill a PhD portal from an ARIADNE pack

1. Read `<number>/portal_pack.json` in the connected folder (and `Portal_Pack.md`). If the folder is missing,
   tell {name} to press "Prepare pack" for that position in ARIADNE.
2. If `programme_cap.full` is true, stop and tell {name}: the programme's cap is reached.
3. Open the advert (`advert_url`) in Chrome and read How to apply: required documents, lengths, file names,
   deadline, and where the portal is (`application_route`).
4. Look for the university's own templates (proposal, personal statement, training needs, CV). Use them.
5. Documents: use the statement and proposal in `files/` when they fit the university's requirements.
   Otherwise write them from the pack and the files only, on the university's template, and show each one to
   {name} before uploading.
6. Open the portal. {name} logs in or creates the account. Then fill it page by page, uploading from `files/` or
   from what you wrote. Press Save or Next on each page, never Submit.
7. Follow the institution rules in the pack. Equality and diversity questions: "Prefer not to say". Ask before
   any page that would send reference requests.
8. Stop before Submit and tell {name} exactly what is left: login, passport and visa, declarations, fees, Submit.
9. After {name} presses Submit: put the final version of every file you wrote, and `submitted.json`, in
   `<number>/submitted/`:
   {{"reference": "...", "uploaded": [{{"file": "Research_Proposal.pdf", "kind": "proposal"}}],
    "referees": ["..."], "answers": {{}}, "notes": "..."}}
   Then {name} presses "I submitted" in ARIADNE (or sends /done <number> <reference> to the bot).

## The rules ARIADNE follows for portals

{sop}
"""


def kit_dir(user_id: int) -> Path:
    return user_dir(user_id) / KIT


def build_kit(s: Session) -> Path:
    uid = current_tenant(s)
    prof = profile_svc.data_of(profile_svc.get(s))
    name = prof.full_name or "the applicant"
    folder = kit_dir(uid)
    (folder / "skills" / "portal-apply").mkdir(parents=True, exist_ok=True)
    (folder / "PROJECT_INSTRUCTIONS.md").write_text(INSTRUCTIONS.format(name=name), encoding="utf-8")
    skill = SKILL.format(name=name, sop=load_sops().get("35_portals", "").split("\n", 1)[-1].strip())
    (folder / "skills" / "portal-apply" / "SKILL.md").write_text(skill, encoding="utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("portal-apply/SKILL.md", skill)
    (folder / "portal-apply.zip").write_bytes(buf.getvalue())
    return folder


def kit_files(s: Session) -> dict:
    folder = build_kit(s)
    return {"folder": str(folder), "portals_folder": str(folder.parent),
            "instructions": (folder / "PROJECT_INSTRUCTIONS.md").read_text(encoding="utf-8"),
            "skill": (folder / "skills" / "portal-apply" / "SKILL.md").read_text(encoding="utf-8")}
