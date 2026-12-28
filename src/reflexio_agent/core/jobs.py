"""Recover read-only provider work under the service's exclusive profile lock."""

import hashlib
import json
import logging
import os
import random
import threading
import time
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from uuid import UUID, uuid4

import httpx
from filelock import Timeout

from reflexio_agent import learning_evidence
from reflexio_agent.components.access import ComponentAccess
from reflexio_agent.configuration import home, settings, setup
from reflexio_agent.configuration.permissions import PermissionRules
from reflexio_agent.configuration.storage import internal
from reflexio_agent.core.sessions import Session, run_completed
from reflexio_agent.secrets import MissingCredential, NoKeychain

LOG = logging.getLogger(__name__)


def folder():
    return internal(home(), "learning") / "jobs"


def scope(config, policy):
    provider = config["provider"]
    return hashlib.sha256(
        json.dumps(
            [
                provider,
                config["base_url"],
                config.get("selected_accounts", {}).get(provider),
                config.get("chat_recall", True),
                policy,
            ]
        ).encode()
    ).hexdigest()


def retry(exc, attempts):
    delay = min(3600, 60 * 2 ** min(attempts, 6)) + random.uniform(0, 15)
    if isinstance(exc, httpx.HTTPStatusError):
        response = exc.response
        code = response.status_code
        if code in (401, 403):
            return "credentials", max(900, delay)
        if code not in (408, 429) and not 500 <= code < 600:
            return "failed", 0
        value = response.headers.get("Retry-After", "")
        if value:
            try:
                seconds = (
                    int(value)
                    if value.isdecimal()
                    else parsedate_to_datetime(value).timestamp() - time.time()
                )
                delay = max(delay, min(seconds, 31536000))
            except (ValueError, OverflowError, TypeError):
                pass
    elif isinstance(exc, (MissingCredential, NoKeychain)):
        return "credentials", max(900, delay)
    elif not isinstance(
        exc,
        (
            httpx.TransportError,
            TimeoutError,
            Timeout,
            ConnectionError,
            learning_evidence.ReviewBusy,
        ),
    ):
        return "failed", 0
    return "waiting", delay


def records(lane="*"):
    for path in folder().glob(f"{lane}/*.json"):
        try:
            data: dict = json.loads(path.read_text())
            if (
                not isinstance(data.get("attempts"), int)
                or not isinstance(
                    data.get("started" if path.parent.name == "notes" else "scope"),
                    (int, float) if path.parent.name == "notes" else str,
                )
                or (path.parent.name == "notes" and not isinstance(data.get("topic"), str))
            ):
                raise ValueError()
            if (
                path.parent.name == "notes"
                and data["state"] in {"writing", "uncertain"}
                and type(data.get("through")) is not int
            ):
                raise ValueError()
            if path.stem != data["run"] or data["state"] not in {
                "queued",
                "waiting",
                "credentials",
                "failed",
                "uncertain",
                "writing",
            }:
                raise ValueError()
            if path.parent.name == "memory" and (
                data.get("stage") not in {"memory", "tune"}
                or not isinstance(data.get("learn"), list)
                or not all(isinstance(k, str) for k in data["learn"])
                or type(data.get("calls")) is not int
                or type(data.get("shared")) is not bool
                or type(data.get("tune")) is not bool
            ):
                raise ValueError()
            UUID(data["session"])
            UUID(data["run"])
            if not isinstance(data["due"], (float, int)):
                raise ValueError()
        except FileNotFoundError:
            continue
        except (ValueError, TypeError, AttributeError, KeyError, OSError):
            data = {"state": "damaged"}
        yield path, data


def health():
    counts = {}
    for _, data in records():
        state = data["state"]
        if state in ("waiting", "credentials", "failed", "damaged", "uncertain"):
            counts[state] = counts.get(state, 0) + 1
    return counts


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Job:
    def __init__(self, path, data):
        self.path = path
        self.data = data
        self.session = Session(data["session"])

    def save(self, **changes):
        tmp = self.path.with_name(uuid4().hex)
        lane = self.path.parent
        if not lane.is_dir():
            lane.mkdir(parents=True, exist_ok=True)
            # Persist newly created ancestors up through the profile root.
            for parent in lane.parents:
                _sync_directory(parent)
                if parent == home():
                    break
        try:
            with tmp.open("x") as f:
                json.dump(self.data | changes, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
            self.data.update(changes)
            _sync_directory(lane)
        finally:
            tmp.unlink(missing_ok=True)

    def connection(self):
        config = settings()
        provider = self.data["provider"]
        if provider != config["provider"]:
            # A composer override can use another configured account. Resolve
            # its endpoint from current host settings, never from a queue file.
            config = settings(
                setup.selection(provider, allow_saved_endpoint=True), model_override=False
            )
        if (
            not learning_evidence.available(self.session.path)
            or self.session.cancelled(self.data["run"])
            or scope(config, PermissionRules(home()).review_policy()) != self.data["scope"]
        ):
            raise InterruptedError()
        config["model"] = self.data["model"]
        if self.data["effort"] is None:
            config.pop("effort", None)
        else:
            config["effort"] = self.data["effort"]
        return config

    def learning_access(self):
        # Recovery may only review the component kinds available to the original caller.
        kinds = frozenset(self.data["learn"])
        access = ComponentAccess(kinds, kinds)
        access.check()
        return access

    def check(self):
        self.connection()
        if self.data["stage"] in ("memory", "tune"):
            self.learning_access()

    @contextmanager
    def commit(self):
        with self.session.learning_commit():
            self.check()
            self.save(state="writing")
            yield
            # Tuning publishes individual no-change decisions with durable cursors.
            if self.data["stage"] == "tune":
                self.save(state="queued", due=time.time() + 61)

    def advance(self, calls):
        # The tuner suppresses duplicate attempts for 60 seconds. A restart
        # inside that window must wait, or it could skip the interrupted target.
        self.save(stage="tune", calls=calls, state="queued", attempts=0, due=time.time() + 61)


class Worker:
    """One serial lane. Only transient first-attempt context lives in memory."""

    def __init__(self, lane, secret):
        self.lane = lane
        self.secret = secret
        self.wake = threading.Event()
        self.stop = False
        self.thread = threading.Thread(target=self.loop, name=lane, daemon=True)
        self.initial = {}

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop = True
        self.wake.set()
        self.thread.join()

    def prepare(self, session, run, config, policy, callback, **options):
        path = folder() / self.lane / (run + ".json")
        self.initial[path] = (session, callback)
        try:
            Job(
                path,
                dict(
                    session=session.id,
                    run=run,
                    stage=self.lane,
                    provider=config["provider"],
                    model=config["model"],
                    effort=config.get("effort"),
                    scope=scope(config, policy),
                    attempts=0,
                    state="queued",
                    due=time.time(),
                    **options,
                ),
            ).save()
        except OSError:
            self.initial.pop(path, None)
            LOG.exception("Could not persist background work")
            session.add(run, "notice", "Could not queue background work.")

    def loop(self):
        while not self.stop:
            self.wake.clear()
            try:
                self.scan()
            except Exception:
                LOG.exception("Could not scan background work")
            if not self.stop:
                self.wake.wait(5)

    def scan(self):
        for path, data in sorted(records(self.lane), key=lambda item: item[1].get("due", 0)):
            if self.stop:
                return
            if data["state"] == "damaged":
                continue
            if not learning_evidence.available(home() / "sessions" / data["session"]):
                self.initial.pop(path, None)
                path.unlink(missing_ok=True)
                continue
            if data["state"] in ("uncertain", "failed") or data["due"] > time.time():
                continue
            try:
                job = Job(path, data)
            except FileNotFoundError:
                self.initial.pop(path, None)
                continue
            if data["state"] == "writing":
                job.save(state="uncertain")
                continue
            try:
                # A completed journal is immutable through its finish event. Reading
                # it under the run lock can reject the user's next message.
                rows = job.session.events()
                if not any(r["run"] == data["run"] and r["kind"] == "finished" for r in rows):
                    # Distinguish an abandoned turn from one still publishing.
                    with job.session.run_lock():
                        rows = job.session.events()
            except (Timeout, FileNotFoundError):
                continue
            except (ValueError, OSError):
                job.save(state="failed")
                self.initial.pop(path, None)
                continue
            job.session, callback = self.initial.pop(path, (job.session, None))
            try:
                job.check()
                if data["stage"] == "tune":
                    # The provider may have been interrupted long after advance().
                    # Respect the actual attempt time, including on repeated restarts.
                    last = next(
                        (
                            e
                            for e in reversed(rows)
                            if e["run"] == data["run"]
                            and e["kind"] in ("tuning_attempted", "tuning_checked")
                        ),
                        None,
                    )
                    if (
                        last
                        and last["kind"] == "tuning_attempted"
                        and last["time"] + 61 > time.time()
                    ):
                        job.save(state="waiting", due=last["time"] + 61)
                        continue
                end = next((e for e in rows if e["run"] == data["run"] and run_completed(e)), None)
                if end:
                    if callback:
                        callback(job)
                    else:
                        from reflexio_agent.core.engine import resume_job

                        resume_job(job, rows[: end["seq"]], self.secret)
            except InterruptedError:
                if data["state"] == "writing":
                    job.save(state="uncertain")
                    continue
            except Exception as exc:
                state, delay = retry(exc, data["attempts"])
                if data["state"] == "writing":
                    state = "uncertain"
                job.save(state=state, attempts=data["attempts"] + 1, due=time.time() + delay)
                LOG.info("Background %s %s (%s)", self.lane, state, type(exc).__name__)
                continue
            path.unlink(missing_ok=True)


def queue_note(session, run, topic_scope, started):
    try:
        Job(
            folder() / "notes" / (run + ".json"),
            dict(
                session=session.id,
                run=run,
                topic=topic_scope,
                started=started,
                attempts=0,
                due=0,
                state="queued",
            ),
        ).save()
    except OSError:
        LOG.exception("Could not persist note review")


def note_backlog(expected):
    backlog = {}
    for path, data in records("notes"):
        if data["state"] == "damaged":
            continue
        if data["topic"] != expected or not learning_evidence.available(
            home() / "sessions" / data["session"]
        ):
            path.unlink(missing_ok=True)
            continue
        backlog.setdefault(data["session"], [])
        if data["state"] != "failed":
            backlog[data["session"]].append(Job(path, data))
    for pending in backlog.values():
        # A stopped batch cannot suppress future turns in the same chat.
        through = max(
            (job.data["through"] for job in pending if job.data["state"] == "uncertain"), default=0
        )
        if through:
            covered = {
                row["run"] for row in pending[0].session.events()[:through] if run_completed(row)
            }
            pending[:] = [
                job
                for job in pending
                if job.data["state"] != "uncertain" and job.data["run"] not in covered
            ]
    return backlog
