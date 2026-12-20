import time
from collections.abc import Callable
from concurrent.futures import Future, wait
from contextlib import suppress
from contextvars import ContextVar
from threading import BoundedSemaphore, Event, Thread

import keyring
from keyring.errors import KeyringError, KeyringLocked

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal

_NATIVE = {
    "keyring.backends." + name
    for name in ("macOS", "Windows", "SecretService", "kwallet", "libsecret")
}


class NoKeychain(RuntimeError):
    """No supported OS keychain was available to perform the operation."""


_ACCESS_TIMEOUT = 30
_access_slots = BoundedSemaphore(4)
_waiting: dict[str, float] = {}
_abandoned = ContextVar[Event | None]("abandoned_lookup", default=None)


def waiting_for_credentials(session_id: str) -> bool:
    started = _waiting.get(session_id)
    return started is not None and time.monotonic() - started >= 3


def check_credential_wait():
    """Skip a queued read or refresh if its caller has already left."""
    abandoned = _abandoned.get()
    if abandoned is not None and abandoned.is_set():
        raise InterruptedError("Run cancelled")


def wait_for_credentials[T, **P](
    session_id: str | None,
    check: Callable[[], None],
    lookup: Callable[P, T],
    /,
    *args: P.args,
    **kwargs: P.kwargs,
) -> T:
    """Let a turn stop even if the OS is waiting for someone at the host."""
    deadline = time.monotonic() + _ACCESS_TIMEOUT
    abandoned = Event()
    slots = _access_slots
    result: Future[T] = Future()

    def remaining():
        check()
        left = deadline - time.monotonic()
        if left <= 0:
            raise NoKeychain("Check the keychain prompt on the agent host and try again.")
        return min(0.1, left)

    def read():
        try:
            _abandoned.set(abandoned)
            result.set_result(lookup(*args, **kwargs))
        except BaseException as exc:
            result.set_exception(exc)
        finally:
            slots.release()

    # A native prompt cannot safely be killed. Bound outstanding lookups, including
    # abandoned ones, and never hand the worker a continuation of the user's turn.
    if session_id:
        _waiting[session_id] = time.monotonic()
    try:
        while not slots.acquire(timeout=remaining()):
            pass
        try:
            Thread(target=read, name="provider-access", daemon=True).start()
        except RuntimeError:
            slots.release()
            raise
        while not wait([result], timeout=remaining()).done:
            pass
        check()
        try:
            return result.result()
        except KeyringLocked:
            raise NoKeychain(
                "Keychain access was denied. Check the agent host and try again."
            ) from None
        except KeyringError:
            raise NoKeychain("Check the keychain prompt on the agent host and try again.") from None
    finally:
        abandoned.set()
        if session_id:
            _waiting.pop(session_id, None)


def credential(action: str, account: str, value: str = "") -> str:
    selected = keyring.get_keyring()
    for backend in getattr(selected, "backends", [selected]):
        if type(backend).__module__ not in _NATIVE:
            continue
        if action == "set":
            if not value:
                raise ValueError("Enter a nonempty key")
            backend.set_password("reflexio-agent", account, value)
        elif action == "delete":
            backend.delete_password("reflexio-agent", account)
        else:
            return backend.get_password("reflexio-agent", account) or ""
        with suppress(OSError):
            internal(home(), "credentials.changed").touch()
        return ""
    raise NoKeychain("Unlock or configure the operating system credential store.")
