"""Bundle the reviewed Screen Sharing client independently from the remote site."""

import gzip
import json
from pathlib import Path

root = Path(__file__).resolve().parent
assets = root.parent / "src/reflexio_agent/interfaces/assets/screen-sharing"
script = gzip.decompress((assets / "novnc.js.gz").read_bytes()).decode()
html = (
    (assets / "signin.html")
    .read_text()
    .replace("/* noVNC */", script.replace("</script", r"<\/script"))
)
# Only app-bundled strings may describe the credential request.
labels = [
    "Mac sign-in",
    "Mac account name",
    "Mac password",
    "Sign in",
    "Disconnect",
    "Use Password AutoFill or enter your Mac login. The lock screen may ask again. "
    "macOS may lock the Mac on disconnect or leave it unlocked.",
    "Remember on this iPhone",
    "Sign in with saved password",
    "Forget saved password",
    "Couldn’t forget the password.",
    "Password couldn’t be saved. Check your iPhone passcode settings.",
    "Continue without saving",
]
translations = {"en": labels}
for path in (assets.parent / "locales").glob("*.json"):
    if path.stem != "en":
        messages = json.loads(path.read_text())["messages"]
        translations[path.stem] = [messages[label] for label in labels]

settings = (
    "<style>[hidden]{display:none!important}</style>"
    '<meta name="viewport" content="width=device-width,initial-scale=1">'
    "<script>window.loginLabels=" + json.dumps(translations).replace("<", r"\u003c") + "</script>"
)
(root / "Reflexio/MacLogin.html").write_text(html.replace("<style>", settings + "<style>", 1))
