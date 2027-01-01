import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Protocol

from reflexio_agent.components.access import ComponentAccess

SPEECH_LINE_LIMIT = 160

if TYPE_CHECKING:
    from reflexio_agent.configuration.permissions import PermissionRules
    from reflexio_agent.secrets import ProviderRecovery
    from reflexio_agent.tools.device_alerts import Endpoint
    from reflexio_agent.tools.live_window import LiveTurn, VoiceFocus
    from reflexio_agent.tools.paired_chrome import Chrome
    from reflexio_agent.tools.terminal import Terminals


class FramePreview(Protocol):
    def __call__(
        self, app: str, operation: str, image: bytes, bounds: list[float] | None = None, /
    ) -> None: ...


class ActionDenied(ValueError):
    """Final policy or owner decision. Do not retry through another tool."""


class ActionRedirected(InterruptedError):
    """Interrupt the current action while leaving the turn open for a correction."""


class Steering:
    """One turn owns its corrections, including while an action is pending."""

    def __init__(self, clear_draft: Callable[[], None] | None = None):
        self.clear_draft = clear_draft
        self.lock = threading.Lock()
        self.run = ""
        self.pending: list[str] = []
        self.executing = False

    def check_action(self):
        # Keep the correction queued for the next decision. A previous step of
        # a multi-step tool may already have reached its destination.
        with self.lock:
            if self.executing and self.pending:
                raise ActionRedirected(
                    "The user changed direction. Verify any earlier effects before continuing."
                )

    def offer(self, run, text):
        with self.lock:
            if (
                not run
                or self.run != run
                or not 0 < len(text.strip()) <= 2000
                or len(self.pending) >= 4
            ):
                return False
            if self.clear_draft:
                self.clear_draft()
            self.pending.append(text.strip())
            return True

    def take(self, *, finishing=False, last=False):
        with self.lock:
            items, self.pending = self.pending, []
            if last or (finishing and not items):
                self.run = ""
            return items


@dataclass(frozen=True)
class Capabilities:
    """What the active client and host allow during one turn.

    Each interface builds this once per turn. The engine narrows it to what is available
    (an enabled Chrome pairing, a selected notes folder), and both the tool contract in the
    system prompt and the tool dispatch gates read it.
    """

    # The client renders fenced rich-html replies.
    html_preview: bool = False
    local_results: bool = False
    # Observations for the running chat only. Never included in model messages.
    show_frame: FramePreview | None = None
    # Report the outer action only. Child tools must not clear a parent's delegation.
    turn_activity: Callable[[str], None] | None = None
    workspace_interfaces: bool = False
    file_access: bool = False
    interface_commands: bool = False
    manage_tools: bool = False
    components: ComponentAccess = ComponentAccess()
    # Asks the user to approve browser origins, private handoffs and apps.
    remote_browser: bool = False
    control_signed_in: bool = False
    browser_offer: Callable[[str], bool] | None = None
    browser_engine: str = "chromium"
    browser_prompt: Callable[..., Any] | None = None
    # Host-owned task tabs. The engine resolves the active browser once per turn.
    paired_chrome: "Chrome | None" = None
    # Asks the user to approve command batches on the service computer.
    host_prompt: Callable[..., Any] | None = None
    # A model reviewer screens host command batches before asking the user.
    review_host: bool = False
    host_check: Callable[[], None] | None = None
    terminals: "Terminals | None" = None
    # The local chat can request host data through source-specific permissions.
    personal_access: bool = False
    # The model may open supported Mac apps.
    app_access: bool = False
    before_mac: Callable[[Callable[[], None]], bool] | None = None
    # The model may read and edit the notes folder selected in Settings.
    vault_access: bool = False
    # Bound by the local interface for one finalized utterance. Never delegated.
    voice_task: Callable[..., str] | None = None
    spoken_reply: bool = False
    # A local, voice-only turn. Restricts tools without granting any Mac access.
    companion: "PermissionRules | None" = None
    working_context: dict | None = None
    locked_voice: bool = False
    background_browser: bool = False
    continuity_check: Callable[[], None] | None = None
    voice_focus: "VoiceFocus | None" = None
    endpoint: "Endpoint | None" = None
    phone_time: str = ""
    # A foreground request to this turn's phone. No access to host personal data.
    phone_city: Callable[[Callable[[], None], str, str, bool], str] | None = None
    # Only the root turn's initial provider reads, before any model-directed tools.
    provider_wait: "ProviderRecovery | None" = None
    desktop_access: str = ""  # Human-only viewer status, never an agent tool.
    notifications: bool = False
    task_access: bool = False
    chat_recall: bool = False
    workspace_check: Callable[[], None] | None = None
    steering: Steering | None = None
    live: "LiveTurn | None" = None

    @property
    def can_take_over(self):
        return self.remote_browser and (not self.paired_chrome or self.control_signed_in)

    def delegated(self) -> "Capabilities":
        """Capabilities for a delegated subagent or workflow step.

        The child keeps the client's display formats, the browser it shares with the parent
        (origin prompts and paired Chrome) and the notes folder. It loses host commands,
        host review and app launching, whose approvals belong to the top-level turn.
        """
        return replace(
            self,
            turn_activity=None,
            host_prompt=None,
            terminals=None,
            review_host=False,
            host_check=None,
            app_access=False,
            before_mac=None,
            personal_access=False,
            voice_task=None,
            voice_focus=None,
            working_context=None,
            spoken_reply=False,
            endpoint=None,
            phone_time="",
            phone_city=None,
            notifications=False,
            desktop_access="",
            provider_wait=None,
            workspace_interfaces=False,
            file_access=False,
            interface_commands=False,
            manage_tools=False,
            task_access=False,
            chat_recall=False,
            steering=None,
            live=None,
        )


# The default for callers that grant nothing beyond the isolated workspace.
NO_CAPABILITIES = Capabilities()
