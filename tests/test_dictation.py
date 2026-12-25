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
def test_clean_restores_names_without_guessing_similar_words():
    words = ["GitHub", "OpenAI", "Maya Chen", "PDF", "Qwen", "ElevenLabs"]
    assert d.clean("Um, open git hub for maya chen. Read the P D F.", words) == (
        "open GitHub for Maya Chen. Read the PDF."
    )
    assert d.clean("Open AI and Eleven Labs", words) == "OpenAI and ElevenLabs"
    original = "Don't call Quinn or change 13 to 30. Visit github.com/a or a@github.com."
    assert d.clean(original, words) == original
    assert (
        d.clean("Call o’neil and jean-luc.", ["O'Neil", "Jean-Luc"]) == "Call O'Neil and Jean-Luc."
    )
    assert d.clean("A part", ["Apart"]) == "A part"
    assert d.clean("open ai", ["OpenAI", "Open AI"]) == "open ai"


@pytest.mark.unit
def test_preferences_use_managed_state_without_moving_personal_files(isolated, tmp_path):
    personal = tmp_path / "dictation.json"
    personal.write_text('{"notes":"personal"}')
    saved = d.configure({"model": "small", "words": ["Reflexio"]})
    assert personal.read_text() == '{"notes":"personal"}'
    assert (tmp_path / ".internal/state/dictation.json").is_file()
    assert d.preferences() == saved


@pytest.mark.unit
def test_default_model_and_saved_choice(isolated, monkeypatch):
    monkeypatch.setattr(d.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(d.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(d.platform, "mac_ver", lambda: ("14.0", (), ""))
    monkeypatch.setattr(d, "find_spec", lambda _: True)
    assert d.preferences()["model"] == "1.7"
    with monkeypatch.context() as patch:
        patch.setattr(d.platform, "machine", lambda: "x86_64")
        assert d.preferences()["model"] == "base"
    with monkeypatch.context() as patch:
        patch.setattr(d.platform, "mac_ver", lambda: ("13.6", (), ""))
        assert d.preferences()["model"] == "base"
    with monkeypatch.context() as patch:
        patch.setattr(d, "find_spec", lambda _: None)
        assert d.preferences()["model"] == "base"
    d.configure({"model": "small"})
    assert d.preferences()["model"] == "small"


@pytest.mark.unit
def test_local_options_and_cache(isolated, monkeypatch):
    monkeypatch.setattr(d, "speech", lambda *_: True)
    model = Mock()
    model.transcribe.return_value = [SimpleNamespace(text="Um, call Ana")]
    factory = Mock(return_value=model)
    monkeypatch.setattr(d, "Model", factory)
    monkeypatch.setattr(d, "hf_hub_download", lambda *a, **kw: "model")
    d.configure({"model": "base", "words": ["Ana", "Ana"]})
    d.prepare()
    with d._lock:
        d.prepare()
    audio = np.zeros(32000, dtype="<i2")
    audio[8000:9000] = 512
    audio[23000:24000] = -512
    assert d.transcribe(audio.tobytes(), hints=["Bob"]) == "call Ana"
    decoded = model.transcribe.call_args.args[0]
    np.testing.assert_array_equal(decoded, audio[8000 - 2560 : 24000 + 3200] / 32768)
    assert model.transcribe.call_args.kwargs == {"language": "auto", "initial_prompt": "Ana, Bob"}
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
    model.generate.return_value = SimpleNamespace(text="Use Eleven Labs.")
    d.configure({"words": ["ElevenLabs"]})
    assert d.transcribe(b"xx", live=True) == "Use Eleven Labs."
    d.configure({"cleanup": "clean"})
    assert d.transcribe(b"xx", live=True, preview=True) == "Use Eleven Labs."
    assert model.generate.call_args.kwargs["hotwords"] == ["ElevenLabs"]
    commands = ["End voice", "Stop voice", "Exit Companion"]
    for live in (True, False):
        assert d.transcribe(b"xx", live=live) == "Use ElevenLabs."
        expected = ["ElevenLabs", *commands] if live else ["ElevenLabs"]
        assert model.generate.call_args.kwargs["hotwords"] == expected
    model.generate.return_value = SimpleNamespace(text="Text and voice.")
    assert d.transcribe(b"xx", live=True, hints=["End voice"]) == "Text and voice."
    assert model.generate.call_args.kwargs["hotwords"] == ["ElevenLabs", *commands]
    full = [f"Term {i}" for i in range(64)]
    d.configure({"words": full})
    d.transcribe(b"xx", live=True, hints=["Extra"])
    assert model.generate.call_args.kwargs["hotwords"] == [*full, *commands]
    d.configure({"language": "zh", "words": ["ElevenLabs"]})
    d.transcribe(b"xx", live=True)
    assert model.generate.call_args.kwargs["hotwords"] == ["ElevenLabs"]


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
    draft.fill("Open Maya Chen")
    expect(page.locator("#learnWord")).to_contain_text("Maya Chen")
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
    page.evaluate("window.reflexioInsert = async () => false")
    page.locator("#insertMode").click()
    expect(page.locator("#insertMode")).to_be_checked()
    assert page.evaluate("localStorage.insertDictation") == "on"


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
