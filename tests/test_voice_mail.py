import pytest

from reflexio_agent.components import digest
from reflexio_agent.core.capabilities import Capabilities
from reflexio_agent.tools import paired_chrome, voice_mail


@pytest.mark.unit
def test_voice_command_boundary():
    for text in ("Send the email.", "Press the Send button!", "Send it", "Click send."):
        assert voice_mail.command(text, None) == {"send": True}
    for edit in (
        {"send": True},
        {"self": "true"},
        {"append": ""},
        {"body": 1},
        {"body": "hi", "append": "bye"},
        {"selector": "button"},
        {},
    ):
        assert not voice_mail.command("Don't send it", lambda *_, edit=edit: edit)
    assert voice_mail.command("dictation", lambda *_: {"body": " One.\r\nTwo.\n"}) == {
        "body": "One.\nTwo."
    }
    assert not Capabilities(voice_task=voice_mail.bind("a")).delegated().voice_task
    assert "Connect Chrome" in voice_mail.run("", None, None)
    assert "separate" in voice_mail.run("maybe", lambda *_: {}, True)


@pytest.mark.integration
def test_voice_mail_stays_in_authorized_tab(tmp_path):
    chrome = paired_chrome.Chrome(tmp_path)
    chrome.enabled.parent.mkdir(parents=True, exist_ok=True)
    chrome.enabled.touch()
    calls = []

    class Tab:
        url = voice_mail.URL

        def document(self, op, **args):
            calls.append((op, args))
            return {"url": self.url, "reply": "Ready", "dictation": {"subject": "hello"}}

    tab = chrome.tabs["chat"] = Tab()
    grants = set()

    def paired(args):
        return chrome.act("chat", args, voice="mic", granted=grants, check=lambda: None)

    def ask(*_):
        return {"open": True, "compose": True, "subject": "hello"}

    assert "Ready" not in voice_mail.run("Open Gmail", ask, paired)
    assert not calls
    grants.add("https://mail.google.com")
    assert voice_mail.run("Open Gmail", ask, paired) == "Ready"
    assert calls == [
        ("open", {"target": voice_mail.URL}),
        ("voice_mail", {"voice": "mic", "edit": ask()}),
    ]
    assert chrome.voice_context("chat", "mic") == {"subject": "hello"}
    assert not chrome.voice_context("chat", "another")
    assert not chrome.voice_context("other", "mic")
    assert voice_mail.run("Send it.", None, paired) == "Ready"
    assert calls[-1][1]["edit"] == {"send": True}
    tab.url = "https://accounts.google.com/"
    assert "signed-in" in voice_mail.run("Send it.", None, paired)
    assert calls[-1][0] == "location"


@pytest.mark.integration
@pytest.mark.browser
def test_compose_and_send_in_browser():
    """Run the production controller against a local Gmail-shaped page, never a real mailbox."""
    import subprocess
    from pathlib import Path

    node, cli = paired_chrome.compute_driver_executable()
    script = r"""
    const {chromium} = require(process.argv[1]);
    const assert = require("node:assert/strict");
    const run = OPERATION;
    (async()=>{
      const browser=await chromium.launch();
      try {
        const p=await browser.newPage();
        await p.route("**/*",r=>r.fulfill({contentType:"text/html",body:`
          <a aria-label="Google Account (me@example.org)"></a>
          <button gh="cm" role="button" onclick="this.after(t.content.cloneNode(true))">
            Compose</button>
          <template id=t><div role=dialog>
            <input name=from value="me@example.org">
            <input role=combobox aria-label="To recipients"
              onkeydown="if(event.key==='Enter'){this.nextElementSibling.dataset.hovercardId=
                this.value;this.value=''}">
            <span>To</span>
            <input name=subjectbox>
            <div contenteditable=true aria-label="Message Body"><div class="gmail_signature">
              <a href="#">signature</a></div></div>
            <button role=button data-tooltip="Send (Ctrl+Enter)"
              onclick="notice.textContent='Message sent';window.sent++">Send</button>
          </div></template>
          <div role=status><div id=notice></div></div><script>window.sent=0</script>`}));
        await p.goto("https://mail.google.com/mail/u/0/");
        const act = async(edit,voice="one")=>(await run(p,{voice,edit})).reply;
        await act({compose:true});
        assert.match(await act({subject:"test",body:"Hello."}),/Updated/);
        const incomplete=await run(p,{voice:"one",edit:{send:true}});
        assert.match(incomplete.reply,/recipient/);
        assert.deepEqual(incomplete.dictation,{subject:"test",body:"Hello."});
        const again=await run(p,{voice:"one",edit:{compose:true}});
        assert.deepEqual(again.dictation,incomplete.dictation);
        assert.match(await act({compose:true},"two"),/stopped/);
        await act({self:true});
        const appended=await run(p,{voice:"one",edit:{append:"More."}});
        assert.deepEqual(appended.dictation,{subject:"test",body:"Hello. More."});
        const body=p.locator("[contenteditable]");
        assert.equal(await body.innerText(),"Hello. More.");
        const send={send:true};
        assert.match(await act(send,"two"),/stopped/);
        await body.evaluate(el=>el.innerHTML+="<span hidden>extra</span>");
        assert.match(await act(send),/stopped/);
        await body.evaluate(el=>el.querySelector("span").remove());
        await body.fill("Tampered");
        assert.match(await act(send),/stopped/);
        await body.fill("Hello. More.");
        await p.locator("input[name=from]").fill("other@example.org");
        assert.match(await act(send),/stopped/);
        await p.locator("input[name=from]").fill("me@example.org");
        await p.locator("span").evaluate(el=>el.setAttribute("email","other@example.org"));
        assert.match(await act(send),/stopped/);
        await p.locator("span").evaluate(el=>el.setAttribute("email","me@example.org"));
        assert.equal(await p.evaluate(()=>window.sent),0);
        assert.match(await act(send),/confirmed/);
        assert.match(await act(send),/stopped/);
        assert.equal(await p.evaluate(()=>window.sent),1);
        await p.reload();
        await act({compose:true,body:"One.\nTwo."});
        await p.locator("input[name=subjectbox]").evaluate(el=>el.oninput=()=>{
          document.querySelector("[contenteditable]").innerHTML+="<span hidden>extra</span>";
        });
        assert.match(await act({subject:"new"}),/stopped/);
        await p.reload();
        await act({compose:true,self:true,subject:"test",body:"hi"});
        await p.evaluate(()=>{
          const send=document.querySelector("[data-tooltip]");
          send.animate([{transform:"translateX(2px)"},{transform:"translateX(50px)"}],500);
          setTimeout(()=>document.querySelector("span").setAttribute("email","other@example.org"),200);
        });
        assert.match(await act(send),/stopped/);
        assert.equal(await p.evaluate(()=>window.sent),0);
      } finally {await browser.close()}
    })()
    """.replace("OPERATION", voice_mail.OPERATION)
    subprocess.run([node, "-e", script, str(Path(cli).parent)], check=True, timeout=80)


@pytest.mark.unit
def test_local_voice_procedure():
    from types import SimpleNamespace

    log = []

    def ask(messages, purpose):
        assert "Standing rule" in messages[0]["content"]
        assert "Pack a raincoat. Bring a map." in messages[1]["content"]
        assert messages[-1]["content"] == "Replace raincoat with umbrella"
        assert "Keep the subject short" in messages[0]["content"]
        return {"body": "Pack an umbrella. Bring a map."}

    def paired(args, voice):
        assert args["edit"] == {"body": "Pack an umbrella. Bring a map."}
        return voice, None

    chrome = SimpleNamespace(
        voice_context=lambda session, nonce: {"body": "Pack a raincoat. Bring a map."}
    )
    env = SimpleNamespace(
        session=SimpleNamespace(id="session"),
        capabilities=SimpleNamespace(paired_chrome=chrome),
        catalog=SimpleNamespace(entries={("skills", "voice-gmail"): "Keep the subject short"}),
        browser=SimpleNamespace(paired=paired),
        review_action=lambda tool, args: log.append((tool, args)),
        requests=SimpleNamespace(ask=ask),
        event=lambda name, data: log.append((name, data)) or {"id": 1},
    )
    handler = voice_mail.bind("mic")
    assert handler(env, "Replace raincoat with umbrella", "Standing rule") == "mic"
    assert [name for name, _ in log] == ["skill_used", "tool_started", "voice_mail", "tool_result"]
    assert log[0][1] == {"name": "voice-gmail", "revision": digest("Keep the subject short")}
