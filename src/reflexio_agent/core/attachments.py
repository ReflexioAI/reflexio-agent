import re

# The tag is random per attachment, so only its own closing line ends the block.
ATTACHED = re.compile(
    r"\[Attached file ([0-9a-f]{16}): [^\n]*\]\n.*?\n\[End of attached file \1\]", re.S
)

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}
MAX_IMAGE_BYTES = 1_000_000


def image_suffix(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp"
    raise ValueError("Choose a PNG, JPEG or WebP image.")
