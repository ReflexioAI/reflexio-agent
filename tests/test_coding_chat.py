"""Exercise local review, explicit publication and patch retrieval in the shared UI."""

import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.browser, pytest.mark.e2e]


@pytest.fixture
def web_setup(web_setup):
    return (
        web_setup
        + r"""
def assignment(session,text,*args,capabilities,**kwargs):
    turn="engineering"
    session.add(turn,"started",{})
    session.add(turn,"user",text)
    review=dict(tool="delegate",arguments=dict(agent="codex",task="Repair calculation",
        test="python check.py",github="example/project"),
        target=dict(operation="prepare",
        repository="/work/source",commit="original",executable="/bin/codex"))
    capabilities.browser_prompt("review",review,lambda:None,None)
    patch="+<img id=never-render-this>\n"
    file=session.artifact(patch.encode(),".patch")
    session.add(turn,"local_result",file.name)
    review={**review,"target":dict(operation="publish",
        destination="https://github.com/example/project",
        branch="reflexio/review",commit="candidate"),"patch":patch}
    capabilities.browser_prompt("review",review,lambda:None,None)
    session.add(turn,"assistant","Draft verified")
    session.add(turn,"finished","complete")
web.send=assignment
"""
    )


def test_coding_consent(chat_page):
    page = chat_page
    field = page.get_by_role("textbox", name="Message", exact=True)
    field.fill("Prepare a fix and open a draft.")
    field.press("Enter")
    expect(page.get_by_text("Send this assignment to Codex?")).to_be_visible()
    expect(page.get_by_text("/work/source", exact=True)).to_be_visible()
    expect(page.get_by_text("Publish draft", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Allow once", exact=True).click()
    expect(page.get_by_text("Open a draft pull request?")).to_be_visible()
    expect(page.get_by_text("https://github.com/example/project", exact=True)).to_be_visible()
    expect(page.get_by_text("+<img id=never-render-this>", exact=True)).to_be_visible()
    expect(page.locator("#never-render-this")).to_have_count(0)
    page.get_by_role("button", name="Publish draft", exact=True).click()
    expect(page.get_by_text("Draft verified", exact=True)).to_be_visible()
    page.get_by_text("Review patch", exact=True).click()
    with page.expect_download() as download:
        page.locator("details.local-result button").click()
    assert download.value.path().read_text() == "+<img id=never-render-this>\n"


def test_progress_is_scoped_to_one_assignment(chat_page):
    assert chat_page.evaluate("""() => {
      const steps = collectActivity([
        {id:"first",run:"r",kind:"tool_started",data:"delegate"},
        {run:"r",kind:"step",data:"Codex · Working on a copy…"},
        {run:"r",kind:"tool_result",data:{call:"first",tool:"delegate",result:{error:"redirect"}}},
        {id:"second",run:"r",kind:"tool_started",data:"delegate"}
      ]).get("r");
      return steps.map(step => step.progress || "");
    }""") == ["Codex · Working on a copy…", ""]
