import time
from collections.abc import Callable
from concurrent.futures import Future, wait
from contextlib import suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import BoundedSemaphore, Event, Lock, Thread

import keyring
from keyring.errors import KeyringError, KeyringLocked

from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal

_NATIVE = {
    "keyring.backends." + name
    for name in ("macOS", "Windows", "SecretService", "kwallet", "libsecret")
}


class MissingCredential(ValueError):
    """The configured account needs to be connected again."""


class NoKeychain(RuntimeError):
    """No supported OS keychain was available to perform the operation."""


@dataclass
class ProviderRecovery:
    """One budget for a foreground turn, starting at the first request for help."""

    duration: float
    assist: Callable[[Callable[[], None], Callable[[], bool]], None]
    deadline: float | None = field(default=None, init=False)

    def remaining(self) -> float:
        if self.deadline is None:
            return float("inf")
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise NoKeychain("Provider access timed out. Check the Mac and try again.")
        return left

    def __call__(self, check, done):
        if self.deadline is None:
            self.deadline = time.monotonic() + self.duration

        def guarded():
            check()
            self.remaining()

        self.assist(guarded, done)


_ACCESS_TIMEOUT = 30
_access_slots = BoundedSemaphore(4)
_WAIT_NOTICE = 3
_wait_lock = Lock()
_waiting: dict[str, dict[Event, float]] = {}
_abandoned = ContextVar[Event | None]("abandoned_lookup", default=None)


def waiting_for_credentials(session_id: str) -> bool:
    with _wait_lock:
        cutoff = time.monotonic() - _WAIT_NOTICE
        return any(started <= cutoff for started in _waiting.get(session_id, {}).values())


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
    return provider_lookup(session_id, check, None, lookup, *args, **kwargs)


def provider_lookup[T, **P](
    session_id: str | None,
    check: Callable[[], None],
    assist: ProviderRecovery | None,
    lookup: Callable[P, T],
    /,
    *args: P.args,
    **kwargs: P.kwargs,
) -> T:
    """Keep the original read alive during a bounded, cancellable user intervention."""
    deadline = time.monotonic() + _ACCESS_TIMEOUT
    abandoned = Event()
    slots = _access_slots
    result: Future[T] = Future()

    def remaining():
        check()
        left = deadline - time.monotonic()
        if left <= 0:
            raise NoKeychain("Check the keychain prompt on the agent host and try again.")
        return min(0.1, left, assist.remaining() if assist else left)

    def read():
        try:
            _abandoned.set(abandoned)
            if assist:
                assist.remaining()
            result.set_result(lookup(*args, **kwargs))
        except BaseException as exc:
            result.set_exception(exc)
        finally:
            slots.release()

    # A native prompt cannot safely be killed. Bound outstanding lookups, including
    # abandoned ones, and never hand the worker a continuation of the user's turn.
    # A background refresh can share this session. Its completion must not
    # hide an older credential prompt or reset the intervention timer.
    started = time.monotonic()
    # Assisted lookups publish their own ticket. Never flash a destructive
    # cancellation fallback while the ticket is being registered.
    report = session_id if assist is None else None
    if report:
        with _wait_lock:
            _waiting.setdefault(report, {})[abandoned] = started
    try:
        while not slots.acquire(timeout=remaining()):
            pass
        try:
            Thread(target=read, name="provider-access", daemon=True).start()
        except RuntimeError:
            slots.release()
            raise
        while not wait([result], timeout=remaining()).done:
            if assist and session_id and time.monotonic() - started >= _WAIT_NOTICE:
                # The viewer may observe completion, never the value or the exception.
                assist(check, result.done)
                if not result.done():
                    raise InterruptedError("Provider access interrupted.")
                break
        check()
        if assist:
            assist.remaining()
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
        if report:
            with _wait_lock:
                del _waiting[report][abandoned]
                if not _waiting[report]:
                    del _waiting[report]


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
