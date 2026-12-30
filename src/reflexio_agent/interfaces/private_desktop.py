"""Human-only desktop access. Frames and input stay out of agent sessions."""

import base64
import getpass
import hashlib
import secrets
import threading
import time
from dataclasses import dataclass, field

from reflexio_agent.interfaces import screen_sharing
from reflexio_agent.secrets import ProviderRecovery
from reflexio_agent.tools import mac_control, visual
from reflexio_agent.tools.live_window import inputs


def readiness():
    permissions = mac_control.access()
    for kind in ("accessibility", "capture"):
        if not permissions.get(kind):
            return kind
    return "locked" if mac_control.desktop_locked() else "ready"


class ControlStopped(InterruptedError):
    """Local activity or a change of display invalidated the remote view."""


class MacDisplay:
    """Use the same responsible process and privacy grants as Computer Use."""

    def __init__(self, *, all_displays=False):
        self.all_displays = all_displays
        self.mac = mac_control.Mac()
        self.q = self.mac.quartz
        self.layout = self.display()
        self.bounds = self.layout[0][1]
        for _, rect in self.layout[1:]:
            self.bounds = self.q.CGRectUnion(self.bounds, rect)
        self.last_input = inputs(self.mac)
        self.compact = False
        self.detail = False
        self.zoomed = False
        self.encoding: tuple[int, float] | None = None
        self.previous_digest: bytes | None = None

    def display(self):
        q = self.q
        main = q.CGMainDisplayID()
        ids = [main]
        if self.all_displays:
            error, active, count = q.CGGetActiveDisplayList(32, None, None)
            if error or not count or main not in active:
                raise ControlStopped("display")
            ids.extend(sorted(i for i in active if i != main))
        return [(i, q.CGDisplayBounds(i)) for i in ids]

    def check(self):
        if self.display() != self.layout:
            raise ControlStopped("display")
        if inputs(self.mac) != self.last_input:
            raise ControlStopped("local")

    def capture(self):
        q = self.q
        image = q.CGWindowListCreateImage(
            self.bounds,
            q.kCGWindowListOptionOnScreenOnly,
            q.kCGNullWindowID,
            q.kCGWindowImageBestResolution
            if self.zoomed and (not self.compact or self.detail)
            else q.kCGWindowImageNominalResolution,
        )
        if not image:
            raise InterruptedError
        return self.jpeg(image, len(self.layout))

    def render_shared(self, display):
        # These are Apple's session pixels. Never capture the console as a fallback.
        frame = display.snapshot()
        if not frame:
            # The last picture expired or was discarded during a pause.
            return 0.0, b""
        captured, pixels = frame
        q = self.q
        image = q.CGImageCreate(
            display.width,
            display.height,
            8,
            32,
            display.width * 4,
            q.CGColorSpaceCreateDeviceRGB(),
            q.kCGImageAlphaNoneSkipFirst | q.kCGBitmapByteOrder32Little,
            q.CGDataProviderCreateWithCFData(pixels),
            None,
            False,
            q.kCGRenderingIntentDefault,
        )
        return captured, self.jpeg(image, len(display.layout))

    def jpeg(self, image, displays):
        limit = (2048 if self.zoomed else 1440) if self.detail else 960
        # A combined desktop shares the frame budget. Keep the small
        # fallback for a slow link, and bound the extra cost on larger arrays.
        if displays > 1 and self.detail:
            limit *= 2
        quality = 0.88 if self.zoomed else 0.78 if self.detail else 0.64
        encoding = (limit if self.compact else 0, quality)
        # A change of bandwidth alone must not invalidate a queued tap.
        # Compare the same capture in both formats only at a transition.
        self.previous_digest = None
        if self.encoding and self.encoding != encoding:
            self.previous_digest = hashlib.sha256(self.encode(image, *self.encoding)).digest()
        self.encoding = encoding
        return self.encode(image, *encoding)

    def encode(self, image, limit, quality):
        q = self.q
        if limit:
            width, height = q.CGImageGetWidth(image), q.CGImageGetHeight(image)
            if max(width, height) > limit:
                scale = limit / max(width, height)
                w, h = max(1, round(width * scale)), max(1, round(height * scale))
                ctx = q.CGBitmapContextCreate(
                    None, w, h, 8, 0, q.CGColorSpaceCreateDeviceRGB(), q.kCGImageAlphaNoneSkipLast
                )
                q.CGContextSetInterpolationQuality(ctx, q.kCGInterpolationHigh)
                q.CGContextDrawImage(ctx, q.CGRectMake(0, 0, w, h), image)
                image = q.CGBitmapContextCreateImage(ctx)
        kit = self.mac.kit
        bitmap = kit.NSBitmapImageRep.alloc().initWithCGImage_(image)
        return bytes(
            bitmap.representationUsingType_properties_(
                kit.NSBitmapImageFileTypeJPEG,
                {kit.NSImageCompressionFactor: quality},
            )
        )

    def perform(self, command, *, check_edit=None):
        q = self.q
        kind = command["kind"]
        if kind in ("tap", "double", "scroll"):
            x, y = command["x"], command["y"]
            if not (0 <= x < 1 and 0 <= y < 1):
                raise ValueError
            rect = self.bounds
            point = (rect.origin.x + x * rect.size.width, rect.origin.y + y * rect.size.height)
            if len(self.layout) > 1 and not any(
                q.CGRectContainsPoint(bounds, point) for _, bounds in self.layout
            ):
                # Quartz would clamp a click in a gap to the nearest screen.
                return
            if kind == "scroll":
                delta = command["delta"]
                if type(delta) is not int or not -600 <= delta <= 600:
                    raise ValueError
                event = q.CGEventCreateScrollWheelEvent(None, q.kCGScrollEventUnitPixel, 1, delta)
                q.CGEventSetLocation(event, point)
                q.CGEventPost(q.kCGSessionEventTap, event)
            else:
                mouse = visual.mouse_events(q, q.kCGMouseButtonLeft, 0)
                for count in range(1, 3 if kind == "double" else 2):
                    mouse(q.kCGEventLeftMouseDown, point, count)
                    mouse(q.kCGEventLeftMouseUp, point, count)
        else:
            if kind == "text":
                keys = visual.keyboard({"op": "type", "text": command["text"]})
            elif kind in ("return", "tab", "backspace", "escape", "up", "down", "left", "right"):
                keys = visual.keyboard({"op": "key", "key": kind})
            else:
                raise ValueError
            # Validate the entire edit before posting any Quartz events.
            for index, (key, _, text) in enumerate(keys):
                if index:
                    self.check()
                    if check_edit:
                        check_edit()
                for down in (True, False):
                    event = q.CGEventCreateKeyboardEvent(None, key, down)
                    q.CGEventSetFlags(event, 0)
                    if text:
                        q.CGEventKeyboardSetUnicodeString(
                            event, len(text.encode("utf-16-le")) // 2, text
                        )
                    q.CGEventPost(q.kCGSessionEventTap, event)


@dataclass
class ProviderWait:
    """Ephemeral rendezvous with the original blocked worker. No credentials or frames."""

    viewer: str
    grant: str
    ticket: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    held: bool = False
    ready: bool = False
    resumed: bool = False


class PrivateDesktop:
    """One short lease, owned by one user-verified device. Never queue input."""

    duration = 300

    def __init__(self):
        self.lock = threading.RLock()
        self.waiting: dict[str, ProviderWait] = {}
        self.login: screen_sharing.SignIn | None = None
        self.shared = None
        self.close()

    def close(self):
        with self.lock:
            if self.shared:
                self.shared.close()
                self.shared = None
            if self.login:
                self.login.close()
                self.login = None
            self.paused = False
            self.awaiting_login = False
            self.saw_unlocked = False
            self.setup_topic = ""
            self.intervention: ProviderWait | None = None
            self.checkpoint = None
            self.lease = ""
            self.screen = None
            self.access = ""
            self.grant = ""
            self.digest = b""
            self.stable_since = 0
            self.sequence = 0
            self.last_poll = False
            self.retry_sequence = None
            self.frame_times: dict[int, float] = {}
            self.refresh_view, self.refresh_after = 0, 0.0

    def active(self, owner):
        with self.lock:
            if self.lease and (
                time.monotonic() >= self.expires or owner.desktop_grant(self.access) != self.grant
            ):
                self.close()
            if self.paused:
                # Observe a lock or local takeover even if the console is unlocked again
                # before the phone returns.
                try:
                    if self.screen is None or not self.can_pause(owner, readiness()):
                        raise InterruptedError
                    self.screen.check()
                except Exception:
                    self.close()
            return bool(self.lease)

    def provider_wait(self, owner, session, viewer, grant, notify):
        def assist(check, done):
            self._assist(owner, session, ProviderWait(viewer, grant), check, done, notify)

        return ProviderRecovery(self.duration, assist)

    def _assist(self, owner, session, pending, check, done, notify):
        with self.lock:
            self.waiting[session] = pending
        try:
            while True:
                check()
                with self.lock:
                    if not owner.keeps_desktop(pending.viewer, pending.grant):
                        raise InterruptedError("Desktop access revoked.")
                    pending.ready = done()
                    if pending.ready and (not pending.held or pending.resumed):
                        # A late start must never freeze a running turn.
                        self.waiting.pop(session)
                        return
                if notify:
                    # A slow push service must not delay Stop, revocation or Resume.
                    threading.Thread(target=notify, name="provider-alert", daemon=True).start()
                    notify = None
                time.sleep(0.1)
        finally:
            with self.lock:
                self.waiting.pop(session, None)
                if self.intervention is pending:
                    self.close()

    def pending_sessions(self, viewer):
        with self.lock:
            return [sid for sid, pending in self.waiting.items() if pending.viewer == viewer]

    def provider_status(self, session, viewer):
        """Anyone viewing the chat can see the wait. Only its sender gets a ticket."""
        with self.lock:
            pending = self.waiting.get(session)
            if not pending:
                return False, None
            return True, pending.ticket if pending.viewer == viewer else None

    def begin(
        self,
        owner,
        access,
        grant,
        *,
        chats=(),
        ticket=None,
        viewer=None,
        sign_in=False,
        setup_topic=None,
    ):
        with self.lock:
            # A lost start reply leaves the phone without a lease. Fresh passkey
            # verification may replace only its own still-unused connection.
            if self.active(owner) and (self.access != access or self.sequence):
                return {"state": "busy"}
            pending = None
            if chats or ticket is not None:
                pending = self.waiting.get(next(iter(chats))) if len(chats) == 1 else None
                if (
                    not pending
                    or pending.ticket != ticket
                    or pending.viewer != viewer
                    or pending.grant != grant
                    or pending.resumed
                ):
                    return {"state": "busy"}
            state = readiness()
            if not grant or owner.desktop_grant(access) != grant:
                raise PermissionError
            if sign_in:
                if not owner.allows_sign_in(access):
                    raise PermissionError
                if state != "locked" or mac_control.desktop_state() != "locked":
                    return {"state": "interrupted"}
            elif state != "ready":
                return {"state": state}
            self.close()
            # Keep provider handoffs and setup scoped to the main display.
            self.screen = MacDisplay(all_displays=not (pending or sign_in or setup_topic))
            self.awaiting_login = sign_in
            if not pending and setup_topic in (
                "calendar",
                "gmail",
                "google",
                "availability",
                "browser",
                "notes",
                "dictation",
            ):
                self.setup_topic = setup_topic
            self.intervention = pending
            if pending:
                pending.held = True
            self.access, self.grant = access, grant
            self.lease = secrets.token_urlsafe(32)
            self.deadline = time.monotonic() + self.duration
            # Slow uplinks can delay the initial response after verification.
            # Input stays disabled until the client has received a frame.
            self.expires = time.monotonic() + 30
            result: dict[str, str | int] = {"state": "connected", "lease": self.lease}
            if len(self.screen.layout) > 1:
                result["displays"] = len(self.screen.layout)
            return result

    def remember_reply(self, lease, receipt, result):
        # Only the latest setup reply or input acknowledgment. Never store request bodies,
        # credentials, input or pixels. Reads cannot renew the lease.
        with self.lock:
            if lease == self.lease and lease and isinstance(receipt, str) and len(receipt) == 36:
                self.checkpoint = (receipt, result)

    def progress(self, owner, access, receipt):
        with self.lock:
            if (
                self.active(owner)
                and access == self.access
                and self.checkpoint
                and receipt == self.checkpoint[0]
            ):
                return self.checkpoint[1]
            return {"state": "ended"}

    def open_login(self, owner, lease):
        """Wait for Apple outside both locks. Never attach to a replacement lease."""
        try:
            viewer = screen_sharing.viewer()
            account = getpass.getuser()
            login = screen_sharing.SignIn()
        except OSError as error:
            with self.lock:
                if lease != self.lease:
                    return {"state": "ended"}
                self.close()
            if isinstance(error, screen_sharing.ServiceUnavailable):
                return {"state": "sharing"}
            return {
                "state": "sharingTimeout" if isinstance(error, TimeoutError) else "sharingClosed"
            }
        with self.lock:
            if lease != self.lease or not self.active(owner):
                login.close()
                return {"state": "ended"}
            if not owner.allows_sign_in(self.access) or mac_control.desktop_state() != "locked":
                login.close()
                self.close()
                return {"state": "interrupted"}
            self.login = login
            return {
                "state": "connected",
                "lease": lease,
                "viewer": viewer,
                "pauseSetup": True,
                "account": account,
                "offer": login.offer,
            }

    def sign_in(self, owner, args, state):
        login = self.login
        if (
            not login
            or args["action"] != "sign-in"
            or type(args.get("sequence")) is not int
            or args["sequence"] != self.sequence
            or state not in ("ready", "locked")
            or mac_control.desktop_state() == "unavailable"
            or (not login.submitted and state != "locked")
        ):
            raise InterruptedError
        self.sequence += 1
        self.expires = min(self.deadline, time.monotonic() + 12)
        if not login.submitted and "response" not in args:
            return {"state": "waiting", "sequence": self.sequence}
        try:
            if "response" in args:
                login.submit(args["response"])
                self.login_deadline = time.monotonic() + 25
            accepted = login.poll()
            if accepted and not self.shared:
                self.shared = login.open_display()
                self.login_deadline = time.monotonic() + 12
            ready = self.shared and self.shared.snapshot() is not None
        except OSError:
            partial = self.shared and self.shared.partial
            self.close()
            return {"state": "displayIncomplete" if partial else "sharingClosed"}
        if accepted is False:
            self.close()
            return {"state": "rejected"}
        if not self.active(owner):
            raise InterruptedError
        if time.monotonic() >= self.login_deadline:
            partial = self.shared and self.shared.partial
            self.close()
            if partial:
                return {"state": "displayIncomplete"}
            return {"state": "displayTimeout" if accepted else "signInTimeout"}
        # A Screen Sharing session can show a different display from the local console.
        if ready:
            self.saw_unlocked = state == "ready"
            self.awaiting_login = False
            return {"state": "connected", "sequence": self.sequence}
        return {"state": "opening" if accepted else "verifying", "sequence": self.sequence}

    def can_pause(self, owner, state):
        if self.awaiting_login:
            return (
                self.login is not None
                and not self.login.submitted
                and owner.allows_sign_in(self.access)
                and state == "locked"
                and mac_control.desktop_state() == "locked"
            )
        return self.display_allowed(state)

    def phone_login(self, owner, access, lease):
        """The isolated iPhone client reads the offer from the active host lease."""
        with self.lock:
            if (
                not self.active(owner)
                or self.access != access
                or self.lease != lease
                or self.paused
                or not self.awaiting_login
                or not self.login
                or not self.can_pause(owner, readiness())
            ):
                return {"state": "ended"}
            return {
                "account": getpass.getuser(),
                "offer": self.login.offer,
                "scope": hashlib.sha256(self.grant.encode()).hexdigest(),
            }

    def display_allowed(self, state):
        if not self.shared:
            return state == "ready"
        if state == "ready":
            self.saw_unlocked = True
        elif state != "locked" or self.saw_unlocked:
            return False
        return mac_control.desktop_state() != "unavailable"

    def unchanged_for_tap(self, owner, screen, original):
        # Compare the same display at the last negotiated resolution. Never
        # substitute console pixels for an authenticated Screen Sharing view.
        if not self.last_poll or time.monotonic() - original > 8:
            return False
        if self.shared:
            captured, image = screen.render_shared(self.shared)
        else:
            captured = time.monotonic()
            image = screen.capture()
        matches = bool(image) and hashlib.sha256(image).digest() == self.digest
        screen.check()
        if not self.active(owner) or not self.display_allowed(readiness()):
            raise InterruptedError
        now = time.monotonic()
        return matches and now - captured <= 3 and now - original <= 8

    def update(self, owner, access, args, *, busy=False):
        with self.lock:
            if not self.active(owner) or access != self.access or args.get("lease") != self.lease:
                return {"state": "ended"}
            self.checkpoint = None
            if args["action"] == "end":
                self.close()
                return {"state": "ended"}
            try:
                screen = self.screen
                if not screen:
                    raise InterruptedError
                state = readiness()
                action = args["action"]
                if self.paused:
                    if action != "wake":
                        return {"state": "paused"}
                    if busy:
                        return {"state": "busy"}
                    self.paused = False
                    self.expires = min(self.deadline, time.monotonic() + 12)
                    if self.shared:
                        self.refresh_after = time.monotonic()
                        self.shared.set_paused(False)
                    return {"state": "connected"}
                if action == "pause":
                    seconds = args.get("seconds")
                    if type(seconds) is not int or seconds not in (10, 60, 180, 300):
                        raise ValueError
                    if self.intervention or (not self.awaiting_login and not self.frame_times):
                        raise InterruptedError
                    screen.check()
                    if not self.can_pause(owner, state):
                        raise InterruptedError
                    self.paused = True
                    self.frame_times.clear()
                    self.digest = b""
                    if self.shared:
                        self.shared.set_paused(True)
                    self.expires = min(self.deadline, time.monotonic() + seconds)
                    return {"state": "paused", "remaining": max(0, self.expires - time.monotonic())}
                if self.awaiting_login:
                    screen.check()
                    result = self.sign_in(owner, args, state)
                    self.remember_reply(args["lease"], args.get("receipt"), result)
                    return result
                if not self.display_allowed(state):
                    self.close()
                    return {"state": state if state != "ready" else "interrupted"}
                screen.check()
                # A lost read may have reached the Mac. Allow one missing reply
                # only for a fresh, input-free capture after another read.
                sequence = args.get("sequence")
                refresh = args.get("refresh") is True
                if type(sequence) is not int or action not in ("frame", "input", "resume"):
                    raise ValueError
                if refresh and ("input" in args or action != "frame"):
                    raise ValueError
                if sequence != self.sequence and not (
                    refresh and self.last_poll and sequence == self.retry_sequence
                ):
                    raise ValueError
                if action == "resume":
                    pending = self.intervention
                    if (
                        not pending
                        or not pending.ready
                        or not sequence
                        or not self.last_poll
                        or time.monotonic() - self.last_frame > 3
                        or "input" in args
                    ):
                        raise ValueError
                    self.close()
                    pending.resumed = True
                    return {"state": "resumed"}
                if action == "input" and not args.get("input"):
                    raise ValueError
                if command := args.get("input"):
                    # Input acknowledgments advance the sequence but never the original
                    # picture's deadline. Older combined requests target the last frame.
                    target = args.get("frame") if action == "input" else sequence
                    captured = self.frame_times.get(target) if type(target) is int else None
                    if captured is None:
                        raise InterruptedError
                    rejection = None
                    # Preserve ordinary low-latency interaction (including
                    # moving pictures). Extra time requires a stable target.
                    if time.monotonic() - captured > 3 and not (
                        action == "input"
                        and args.get("verifyTap") is True
                        and command.get("kind") in ("tap", "double")
                        and target >= self.stable_since
                        and self.unchanged_for_tap(owner, screen, captured)
                    ):
                        rejection = "stale"
                    elif command.get("kind") == "text":
                        # Browser and host Unicode versions can differ. Reject before dispatch.
                        text = command.get("text")
                        if isinstance(text, str) and not text.isprintable():
                            rejection = "unsupportedText"
                    if rejection:
                        # Only a known, undelivered input can be discarded safely.
                        # Consume its sequence and require a new picture even if unchanged.
                        if action != "input" or args.get("reportStale") is not True:
                            raise InterruptedError
                        self.sequence += 1
                        self.last_poll = False
                        self.frame_times.clear()
                        self.digest = b""
                        # Older viewers recognize only the stale/undelivered response.
                        result = {"state": "stale", "sequence": self.sequence}
                        if rejection != "stale":
                            result["reason"] = rejection
                        return result
                    if self.shared:
                        self.shared.perform(command)
                    elif command.get("kind") == "text":
                        # An edit may span several key pairs. If the user revokes
                        # access partway through, delivery is uncertain. Never
                        # acknowledge this as a completely unsent edit.
                        edit_deadline = captured + 3

                        def check_edit():
                            if (
                                not self.active(owner)
                                or not self.display_allowed(readiness())
                                or time.monotonic() > edit_deadline
                            ):
                                raise InterruptedError

                        screen.perform(command, check_edit=check_edit)
                    else:
                        screen.perform(command)
                    # A later picture cannot validate a pre-input gesture,
                    # even if the same pixels return after the action.
                    self.stable_since = self.sequence + 1
                    if action == "input":
                        # Acknowledge input independently of JPEG capture. It never grants more
                        # time to act on an old frame. Require a new frame before Resume.
                        self.sequence += 1
                        self.last_poll = False
                        result = {"state": "connected", "sequence": self.sequence}
                        self.remember_reply(self.lease, args.get("receipt"), result)
                        return result
                sampled = time.monotonic()
                screen.compact = args.get("compact") is True
                screen.detail = args.get("detail") is True
                screen.zoomed = args.get("zoomed") is True
                if self.shared:
                    # Only a viewer requesting a post-switch capture can retry
                    # this state. Keep the same boundary throughout its retries.
                    view = args.get("freshView")
                    if refresh and type(view) is int and view > self.refresh_view:
                        self.refresh_view, self.refresh_after = view, time.monotonic()
                    captured, image = screen.render_shared(self.shared)
                    if not image and "input" not in args:
                        return {"state": "refreshing"}
                    if self.refresh_after and captured <= self.refresh_after:
                        return {"state": "refreshing"}
                    self.refresh_after = 0.0
                else:
                    captured = time.monotonic()
                    image = screen.capture()
                screen.check()
                if not image or not self.active(owner) or not self.display_allowed(readiness()):
                    raise InterruptedError
                self.sequence += 1
                self.last_poll = "input" not in args
                self.retry_sequence = sequence
                self.last_frame = captured
                # Retain timestamps, never frames, through the input and transit
                # windows. Keeping an old timestamp does not renew its deadline.
                self.frame_times = {
                    n: stamp for n, stamp in self.frame_times.items() if captured - stamp <= 12
                }
                self.frame_times[self.sequence] = captured
                self.expires = min(self.deadline, time.monotonic() + 12)
                digest = hashlib.sha256(image).digest()
                if digest != self.digest and self.digest != screen.previous_digest:
                    self.stable_since = self.sequence
                frame = image if refresh or digest != self.digest else b""
                if args.get("binary") is not True:
                    frame = base64.b64encode(frame).decode()
                self.digest = digest
                return {
                    "state": "connected",
                    "sequence": self.sequence,
                    "image": frame,
                    # The viewer already counts the entire request, including JPEG encoding.
                    # Include only time the shared picture predates this read.
                    "ageMs": max(0, int((sampled - captured) * 1000)),
                    "remaining": max(0, self.deadline - sampled),
                    "ready": bool(self.intervention and self.intervention.ready),
                }
            except ControlStopped as stopped:
                self.close()
                return {"state": str(stopped)}
            except Exception:
                # Delivery may be uncertain. End rather than re-issue the gesture.
                self.close()
                return {"state": "interrupted"}
