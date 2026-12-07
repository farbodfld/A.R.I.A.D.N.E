"""Option A: the filler loop and its code guards (a fake page stands in for the browser), the browser session
driven by Continue / Stop, and the option B kit."""
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from ariadne.core.storage import get_store
from ariadne.db.models import Notification, Run
from ariadne.db.tenancy import tenant_session
from ariadne.discovery import runs
from ariadne.portal import service
from ariadne.portal.filler import Action, PageField, PageView, PortalStep, fill, refused
from ariadne.portal.kit import build_kit, kit_files
from ariadne.portal.queue import state
from ariadne.portal.run import prepare
from tests.fakes import FakeLLM
from tests.test_portal import TODAY, _portal, s  # noqa: F401


class FakePage:
    """Pages of fields; clicking a field whose id is in `goes` moves to that page."""

    def __init__(self, pages, goes=None):
        self.pages, self.goes, self.at, self.done = pages, goes or {}, 0, []

    def snapshot(self):
        return self.pages[self.at]

    def fill(self, fid, value):
        self.done.append(("fill", fid, value))

    def select(self, fid, value):
        self.done.append(("select", fid, value))

    def check(self, fid, on):
        self.done.append(("check", fid, on))

    def upload(self, fid, path):
        self.done.append(("upload", fid, Path(path).name))

    def click(self, fid):
        self.done.append(("click", fid))
        if fid in self.goes:
            self.at = self.goes[fid]


P1 = PageView(url="https://apply.leeds.ac.uk/1", title="Personal details", fields=[
    PageField(id="a1", kind="text", label="First name"),
    PageField(id="a2", kind="text", label="Passport number"),
    PageField(id="a3", kind="text", label="Password", input_type="password"),
    PageField(id="a4", kind="select", label="Ethnicity", options=["White", "Prefer not to say"]),
    PageField(id="a5", kind="button", label="Save and continue")])
P2 = PageView(url="https://apply.leeds.ac.uk/2", title="Documents", fields=[
    PageField(id="b1", kind="file", label="Upload CV"),
    PageField(id="b2", kind="file", label="Upload proposal"),
    PageField(id="b3", kind="button", label="Submit application"),
    PageField(id="b4", kind="button", label="Pay application fee")])


@pytest.fixture
def files(tmp_path):
    d = tmp_path / "files"
    d.mkdir()
    (d / "Ada_CV.pdf").write_bytes(b"%PDF-1.4")
    return d


def test_guards_refuse_private_fields_and_final_buttons():
    assert refused(P1.fields[1], Action(field_id="a2", op="fill", value="X1")) and \
        refused(P1.fields[2], Action(field_id="a3", op="fill", value="pw"))
    assert refused(P2.fields[2], Action(field_id="b3", op="click")) and refused(P2.fields[3], Action(field_id="b4", op="click"))
    assert refused(P1.fields[4], Action(field_id="a5", op="click")) is None           # Save is fine
    save_submit = PageField(id="x", kind="button", label="Save and submit")
    assert refused(save_submit, Action(field_id="x", op="click"))


def test_fill_goes_page_by_page_applies_only_safe_actions_and_stops_before_submit(files):
    page = FakePage([P1, P2], goes={"a5": 1})
    llm = FakeLLM({"portal_step": [
        PortalStep(actions=[Action(field_id="a1", op="fill", value="Ada"), Action(field_id="a2", op="fill", value="X123"),
                            Action(field_id="a3", op="fill", value="secret"),
                            Action(field_id="a4", op="select", value="Prefer not to say")],
                   next_button="a5", note="Personal details"),
        PortalStep(actions=[Action(field_id="b1", op="upload", value="Ada_CV.pdf"),
                            Action(field_id="b2", op="upload", value="../../etc/passwd"),
                            Action(field_id="b3", op="click")], finished=True)]})
    r = fill(page, llm, {"id": 301, "title": "Robots"}, files)
    assert r.status == "ready_for_submit"
    assert page.done == [("fill", "a1", "Ada"), ("select", "a4", "Prefer not to say"), ("click", "a5"),
                         ("upload", "b1", "Ada_CV.pdf")]
    assert any("applicant only" in x for x in r.log[0]["skipped"]) and len(r.log) == 2
    assert any("presses" in x for x in r.log[1]["skipped"]) and any("not a file in the pack" in x for x in r.log[1]["skipped"])
    assert "Ada_CV.pdf" in llm.calls[0][1] and "Personal details" in llm.calls[1][1]   # files and history in the prompt


def test_fill_hands_over_to_the_user(files):
    page = FakePage([P1])
    r = fill(page, FakeLLM({"portal_step": [PortalStep(needs_user="Log in first.")]}), {"id": 1}, files)
    assert r.status == "waiting_user" and r.message == "Log in first." and page.done == []
    r2 = fill(FakePage([P2]), FakeLLM({"portal_step": [PortalStep(next_button="b3")]}), {"id": 1}, files)
    assert r2.status == "waiting_user" and "presses" in r2.message                  # the next button is Submit
    r3 = fill(FakePage([P1]), FakeLLM({}), {"id": 1, "programme_cap": {"full": True}}, files)
    assert r3.status == "waiting_user" and "cap" in r3.message


def test_fill_step_limit(files):
    page = FakePage([P1], goes={"a5": 0})
    r = fill(page, FakeLLM({"portal_step": [PortalStep(next_button="a5")] * 3}), {"id": 1}, files, max_steps=3)
    assert r.status == "filling" and len(r.log) == 3


def test_browser_session_follows_continue_and_stop(s):
    from contextlib import contextmanager
    from ariadne.db.tenancy import current_tenant
    uid = current_tenant(s)
    p = _portal(s)
    prepare(s, get_store(), p, TODAY)
    st = state(s, p.id)
    st.fill_status = "queued"
    r = runs.request(s, ["portal_fill"], params={"position_id": p.id})[0]
    s.commit()
    rid = r.id
    page = FakePage([P1], goes={"a5": 0})
    commands = iter(["continue", "stop"])

    @contextmanager
    def browser(user_id):
        yield page

    def fake_wait(user_id, pid, sleep=None, limit=None):
        return next(commands)
    import ariadne.portal.service as svc
    orig = svc.wait_command
    svc.wait_command = fake_wait
    try:
        out = service.session(rid, uid, {"position_id": p.id}, browser=browser,
                              llm_factory=lambda u, r: FakeLLM({"portal_step": [PortalStep(needs_user="Upload your passport.")]}))
    finally:
        svc.wait_command = orig
    assert out["pages"] == 1
    with tenant_session(uid) as s2:
        pa = state(s2, p.id)
        assert pa.fill_status == "stopped" and pa.fill_log[0]["page"] == "Personal details"
        texts = [n.text for n in s2.scalars(select(Notification))]
        assert any("localhost:6080" in t for t in texts) and any("Upload your passport." in t for t in texts)


def test_worker_never_claims_browser_runs(s):
    from ariadne.db.tenancy import current_tenant
    uid = current_tenant(s)
    p = _portal(s)
    runs.request(s, ["portal_fill"], params={"position_id": p.id})
    s.commit()
    assert runs.claim_next() is None
    job = runs.claim_next(browser=True)
    assert job and job[1] == uid and job[2] == "portal_fill"


def test_kit_is_written_from_the_users_name(s):
    folder = build_kit(s)
    instr = (folder / "PROJECT_INSTRUCTIONS.md").read_text(encoding="utf-8")
    skill = (folder / "skills" / "portal-apply" / "SKILL.md").read_text(encoding="utf-8")
    assert "Ada Lovelace" in instr and skill.startswith("---\nname: portal-apply\n")
    assert "portal <number>" in skill and "submitted.json" in skill and "Farbod" not in skill + instr
    with zipfile.ZipFile(folder / "portal-apply.zip") as z:
        assert z.namelist() == ["portal-apply/SKILL.md"]
    assert kit_files(s)["skill"] == skill
