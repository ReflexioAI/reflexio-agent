from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from playwright.sync_api import expect

from reflexio_agent.interfaces import dictation as d


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    d._model.cache_clear()
    yield
    d._model.cache_clear()


@pytest.mark.unit
def test_speech_boundaries_and_preservation(isolated):
    silence = bytes(32000)
    assert not d.transcribe(silence)
    assert not d.transcribe(b"xx")
    assert not d.transcribe(b"xx" + silence)
    t = np.arange(16000) / 16000
    assert d.speech((np.sin(t * 810) * 20000).astype("<i2").tobytes(), np.sin(t * 810))
    for text in (
        "Don't delete 15 notes.",
        "Tuesday, sorry, Thursday at 3:15.",
        "Um, 15.",
        "请不要删除。",
    ):
        assert d.clean(text) == text
    assert d.clean("Um, please, please call Ana.") == "please call Ana."


@pytest.mark.unit
def test_local_options_and_cache(isolated, monkeypatch):
    monkeypatch.setattr(d, "speech", lambda *_: True)
    model = Mock()
    model.transcribe.return_value = [SimpleNamespace(text="Um, call Ana")]
    factory = Mock(return_value=model)
    monkeypatch.setattr(d, "Model", factory)
    monkeypatch.setattr(d, "hf_hub_download", lambda *a, **kw: "model")
    d.configure({"words": ["Ana", "Ana"]})
    d.prepare()
    with d._lock:
        d.prepare()
    assert d.transcribe(b"xx", hints=["Bob"]) == "call Ana"
    assert model.transcribe.call_args.kwargs == {"language": "auto", "initial_prompt": "Bob, Ana"}
    factory.assert_called_once()
    assert d.configure({"learn": "Reflexio"})["words"] == ["Ana", "Reflexio"]
    d.configure({"words": [], "cleanup": "verbatim", "language": "zh"})
    assert d.transcribe(b"xx") == "Um, call Ana"
    assert model.transcribe.call_args.kwargs == {"language": "zh", "initial_prompt": ""}
    for bad in [
        {"extra": True},
        {"words": [None]},
        {"words": ["a"] * 65},
        {"words": ["a\nb"]},
        {"model": "other"},
        {"language": 42},
        {"cleanup": "rewrite"},
    ]:
        with pytest.raises(ValueError):
            d.configure(bad)
    assert d.preferences()["words"] == []
    monkeypatch.setattr(d, "find_spec", lambda _: None)
    with pytest.raises(ValueError, match="mlx-audio"):
        d.configure({"model": "0.6"})
    monkeypatch.setattr(d, "find_spec", lambda _: True)
    monkeypatch.setattr(d, "import_module", lambda _: SimpleNamespace(load=lambda path: model))
    monkeypatch.setattr(d, "snapshot_download", lambda *a, **kw: "cached")
    model.generate.return_value = SimpleNamespace(text=" 中文 ")
    d.configure({"model": "0.6", "language": "auto"})
    assert d.transcribe(b"xx") == "中文"
    assert model.generate.call_args.kwargs == {"language": None, "hotwords": None}


@pytest.mark.browser
def test_voice_preferences(chat_page, tmp_path):
    page = chat_page
    page.locator("#sidebarSettings").click()
    page.locator("#voiceNav").click()
    words = page.locator("#speechWords")
    expect(words).to_be_enabled()
    page.locator("#showDictation").uncheck()
    assert page.evaluate("localStorage.liveDictation") == "off"
    page.locator("#recognitionLanguage").select_option("zh")
    expect(page.locator("#dictationNotice")).to_have_text("Saved")
    words.fill("A" * 49)
    page.locator("#saveWords").click()
    expect(page.locator("#dictationNotice")).to_contain_text("64")
    words.fill("Reflexio\nObsidian")
    page.locator("#saveWords").click()
    expect(page.locator("#dictationNotice")).to_have_text("Saved")
    page.locator("#back").click()
    page.locator("#sidebarSettings").click()
    page.locator("#voiceNav").click()
    expect(words).to_be_enabled()
    expect(words).to_have_value("Reflexio\nObsidian")
    expect(page.locator("#recognitionLanguage")).to_have_value("zh")


@pytest.mark.browser
def test_live_preview_cancel_learn_and_external_insertion(chat_page):
    page = chat_page
    page.add_init_script("""(() => {
        window.reflexioShortcuts = {setDictation: async () => true,
            onDictation(callback) {window.toggle = callback;}};
        window.reflexioInsert = async (op, text) => {
          if (op === "insert") window.inserted = text;
          return true;
        };
        navigator.mediaDevices.getUserMedia = async () => ({getTracks:()=>[]});
        window.AudioContext = class {
          sampleRate = 16000;
          state = 'running';
          createAnalyser() {return {getFloatTimeDomainData: a => a.fill(0.05)};}
          createMediaStreamSource() {return {connect(){},disconnect(){}};}
          createScriptProcessor() {return window.processor = {connect(){},disconnect(){}};}
          async resume() {}
          async close() {}
        };
        window.MediaRecorder = class {
          start() {this.state="recording"; this.onstart();}
          stop() {this.state="inactive"; this.onstop();}
        };
        window.OfflineAudioContext = class {
           async decodeAudioData() {
             return {length:16000,numberOfChannels:1,getChannelData:()=>new Float32Array(16000)};
           }
        };
        window.speak = () => {
          for(let i=0;i<6;i++) processor.onaudioprocess({
            inputBuffer:{getChannelData:()=>new Float32Array(4096).fill(i<4?0.15:0)}
          });
        };
    })()""")
    page.route("**/dictation-prepare", lambda r: r.fulfill(json={}))
    page.route(
        "**/dictation",
        lambda route: route.fulfill(
            json={
                "text": "tentative"
                if route.request.headers.get("x-reflexio-voice")
                else "Open reflection"
            }
        ),
    )
    page.reload()
    draft = page.locator("#chat form textarea")
    draft.fill("Selected words")
    page.locator("#dictate").click()
    page.evaluate("speak()")
    expect(page.locator("#dictationPreview")).to_have_text("tentative")
    page.locator("#discardRecording").click()
    expect(draft).to_have_value("Selected words")
    expect(page.locator("#dictationPreview")).to_be_hidden()
    draft.fill("")
    page.locator("#dictate").click()
    page.locator("#finishRecording").click()
    expect(draft).to_have_value("Open reflection")
    draft.fill("Open Reflexio")
    page.locator("#learnWord").click()
    expect(page.locator("#learnWord")).to_be_hidden()
    draft.fill("")
    page.evaluate('toggle("TextEdit")')
    page.locator("#finishRecording").click()
    expect(page.locator("#insertSpeech")).to_contain_text("TextEdit")
    page.locator("#insertSpeech").click()
    expect(draft).to_have_value("")
    assert page.evaluate("inserted") == "Open reflection"
    page.locator("#sidebarSettings").click()
    page.locator("#voiceNav").click()
    expect(page.locator("#speechWords")).to_have_value("Reflexio")
    page.locator("#insertMode").check()
    assert page.evaluate("localStorage.insertDictation") == "on"


@pytest.mark.browser
def test_companion_icon_starts_selected_input_and_releases_on_close(
    chat_page, tmp_path, monkeypatch
):
    from uuid import uuid4

    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    page = chat_page
    page.add_init_script("""(() => {
      localStorage.microphone="chosen";
      window.reflexioShortcuts={setDictation:async()=>true,
        onDictation(callback){window.externalShortcut=callback;}};
      window.reflexioInsert=async op=>{window.lastInsertAction=op;return true;};
      window.requests=[];
      window.reflexioCompanion={iconMode:true,onToggle(fn){window.toggle=fn;},
        async request(action){requests.push(action);return true;}};
      window.AudioContext=class {
        createScriptProcessor(){return window.proc={connect(){},disconnect(){}};}
        createMediaStreamSource(){return {connect(){}};}
        async resume(){}
        async close(){}
      };
      window.stops=0;
      navigator.mediaDevices.getUserMedia=async ({audio})=>{
        window.constraint=audio.deviceId.exact;
        const track=window.micTrack=new EventTarget();
        track.stop=()=>{window.stops++;};
        return {getTracks:()=>[track]};
      };
    })()""")
    page.reload()
    page.locator("#openCompanion").click()
    icon = page.locator("#companionIcon")
    expect(icon).to_be_visible()
    expect(icon).to_have_attribute("data-phase", "listening")
    expect(page.locator("#chat form")).to_be_hidden()
    expect(page.locator("#companionBar")).to_be_hidden()
    assert page.evaluate("constraint") == "chosen"
    page.evaluate('window.externalShortcut("TextEdit")')
    assert page.evaluate("lastInsertAction") == "cancel"
    expect(icon).to_have_attribute("data-phase", "listening")
    assert page.evaluate("requests.includes('icon')")
    page.evaluate(
        "proc.onaudioprocess({inputBuffer:{getChannelData:()=>new Float32Array(2048).fill(0.4)}})"
    )
    expect(icon).to_have_attribute("data-phase", "speaking")
    page.keyboard.press("Escape")
    expect(icon).to_be_hidden()
    expect(page.locator("#chat textarea")).to_be_visible()
    assert page.evaluate("stops") == 1
    assert page.evaluate("requests.at(-1)") == "close"
    page.evaluate("toggle()")
    expect(icon).to_have_attribute("data-phase", "listening")
    page.evaluate("""() => {
      const section = document.createElement("section");
      section.dataset.kind = "browser_request";
      section.textContent = "Allow opening Calculator?";
      document.querySelector("article").append(section);
    }""")
    approval = page.locator("article > section[data-kind=browser_request]")
    expect(approval).to_be_visible()
    expect(icon).to_be_hidden()
    page.evaluate("toggle()")
    page.evaluate("toggle()")
    expect(approval).to_be_visible()
    assert page.evaluate("requests.at(-1)") == "open"
    page.evaluate("toggle()")
    approval.evaluate("node => node.remove()")
    page.evaluate("toggle()")
    expect(icon).to_have_attribute("data-phase", "listening")
    identity = str(uuid4())
    session = Session(identity)
    session.add("failed", "started", {})
    session.add("failed", "user", "Test failure")
    session.add("failed", "finished", "Request budget exhausted")
    page.route("**/dictation", lambda route: route.fulfill(json={"text": "Test failure"}))
    page.route("**/send", lambda route: route.fulfill(json=identity))
    page.evaluate("""() => {
        for(let i=0;i<10;i++) proc.onaudioprocess({
          inputBuffer:{getChannelData:()=>new Float32Array(2048).fill(i<3?0.4:0)}
        });
    }""")
    expect(page.locator("section[data-kind=finished]")).to_be_visible()
    expect(icon).to_be_hidden()
    page.evaluate("toggle()")
    page.evaluate("toggle()")
    expect(icon).to_have_attribute("data-phase", "listening")
    page.evaluate("micTrack.dispatchEvent(new Event('ended'))")
    expect(icon).to_be_hidden()
    expect(page.locator("dialog[open]")).to_contain_text("Microphone disconnected")
    assert page.evaluate("stops") == 4


@pytest.mark.browser
def test_external_dictation_restores_before_shortcut_without_settings(chat_page):
    page = chat_page
    page.add_init_script("""(() => {
      Object.defineProperty(window, "mountSettings", {get:()=>undefined, set:()=>{}});
      localStorage.insertDictation="on";
      window.startup=[];
      window.reflexioInsert=async (action,value)=>{startup.push([action,value]);return true;};
      window.reflexioShortcuts={onDictation(){},
        setDictation:async()=>{startup.push(["register"]);return true;}};
    })()""")
    page.reload()
    page.wait_for_function("startup.some(item=>item[0]==='register')")
    assert page.evaluate("startup[0]") == ["enable", True]
