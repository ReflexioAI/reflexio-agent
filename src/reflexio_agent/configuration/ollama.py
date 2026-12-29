"""Optional profile-local Ollama. Never run a user-supplied command or installer."""

import atexit
import hashlib
import platform
import shutil
import socket
import subprocess
import tarfile
import tempfile
import threading
import time
from pathlib import Path

import httpx
from filelock import FileLock, Timeout

from . import home
from .storage import internal

VERSION = "0.40.26"
HOST = "127.0.0.1"
PORT = 11439
ENDPOINT = f"http://{HOST}:{PORT}/v1"
# Release asset name, compressed bytes and GitHub release digest.
ASSETS = {
    ("Darwin", "arm64"): (
        "ollama-darwin.tgz",
        199141603,
        "9398294c675959cbe0e01aa87682dc01efd36a38d307eaa7ce1ba4bae040ab3c",
    ),
    ("Linux", "x86_64"): (
        "ollama-linux-amd64.tar.zst",
        1757318934,
        "af4d3fd9162092b20626fcf1c28903d45fffe4b32a58a10343121467122a802d",
    ),
    ("Linux", "aarch64"): (
        "ollama-linux-arm64.tar.zst",
        1822722683,
        "9be76f2e6c315b9d60b4a4bdcf6620e91bb742ab238f0daffb71a4c8e110aaaa",
    ),
}


def asset():
    item = ASSETS.get((platform.system(), platform.machine()))
    if not item:
        raise ValueError(
            "Use a running local server on this computer. Automatic installation is unavailable."
        )
    if item[0].endswith(".zst") and not shutil.which("zstd", path="/usr/bin:/bin"):
        raise ValueError(
            "This Linux host needs zstd to install Ollama. You can also connect a running server."
        )
    return item


def root():
    runtimes = internal(home(), "runtimes")
    path = runtimes / "ollama"
    if runtimes.is_symlink() or path.is_symlink():
        raise ValueError("Check the local runtime folder. Links are not supported.")
    return path


def release():
    return root() / VERSION


def cached(models):
    """Recognize our downloads with the private server stopped, without launching it."""
    base = root() / "models/manifests/registry.ollama.ai/library"
    result = {}
    for name in models:
        manifest = base.joinpath(*name.split(":"))
        if (
            manifest.is_file()
            and manifest.resolve() == manifest
            and manifest.stat().st_size <= 128_000
        ):
            result[name] = hashlib.sha256(manifest.read_bytes()).hexdigest()
    return result


def install(progress):
    name, size, expected = asset()
    path = root()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path) as temp:
        archive = Path(temp) / name
        url = f"https://github.com/ollama/ollama/releases/download/v{VERSION}/{name}"
        digest = hashlib.sha256()
        with (
            httpx.stream(
                "GET", url, follow_redirects=True, timeout=60, trust_env=False
            ) as response,
            archive.open("wb") as out,
        ):
            response.raise_for_status()
            for part in response.iter_bytes(256 * 1024):
                out.write(part)
                digest.update(part)
                progress("Downloading Ollama", out.tell(), size)
                if out.tell() > size:
                    break
        if archive.stat().st_size != size or digest.hexdigest() != expected:
            raise ValueError("The Ollama download could not be verified. Try again.")
        progress("Preparing Ollama")
        unpacked = Path(temp) / "runtime"
        unpacked.mkdir()
        if name.endswith(".tgz"):
            with tarfile.open(archive) as package:
                package.extractall(unpacked, filter="data")
        else:
            subprocess.run(
                ["/usr/bin/tar", "--zstd", "-xf", archive, "-C", unpacked],
                env={"PATH": "/usr/bin:/bin"},
                check=True,
                timeout=180,
            )
        progress("Starting Ollama")
        unpacked.rename(release())


def listening():
    with socket.socket() as probe:
        return probe.connect_ex((HOST, PORT)) == 0


_lock = threading.RLock()
_owned = None


@atexit.register
def close():
    """Release our child before service re-exec as well as on normal CLI exit."""
    with _lock:
        if _owned is not None:
            _owned[1]()


def start():
    """Reap a failed server before competing for the per-profile lock again."""
    with _lock:
        if _owned is not None and _owned[0].poll() is not None:
            close()
        return _start()


def _start():
    global _owned
    path = root()
    binary = release() / ("ollama" if platform.system() == "Darwin" else "bin/ollama")
    if release().is_symlink() or binary.is_symlink() or not binary.is_file():
        raise ValueError("The local runtime is missing. Open local AI setup again.")
    owner = FileLock(path / "server.lock", thread_local=False)
    try:
        owner.acquire(timeout=0)
    except Timeout:
        if listening():
            return
        raise ValueError("Ollama is starting. Try again shortly.") from None
    process = None

    def stop():
        global _owned
        with _lock:
            if not owner.is_locked:
                return
            try:
                if process is not None and process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
            finally:
                owner.release()
                if _owned is not None and _owned[1] is stop:
                    _owned = None

    try:
        if listening():
            raise ValueError("The private Ollama port is in use. Close the other server and retry.")
        process = subprocess.Popen(
            [binary, "serve"],
            cwd=path,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={
                "HOME": str(path),
                "PATH": "/usr/bin:/bin",
                "OLLAMA_HOST": f"{HOST}:{PORT}",
                "OLLAMA_NO_CLOUD": "1",
                "OLLAMA_CONTEXT_LENGTH": "8192",
                "OLLAMA_MODELS": str(path / "models"),
            },
        )
        for _ in range(100):
            if process.poll() is not None:
                break
            if listening():
                _owned = (process, stop)
                return stop
            time.sleep(0.1)
        raise ValueError("Ollama could not start. Check the local runtime and available memory.")
    except Exception:
        stop()
        raise
