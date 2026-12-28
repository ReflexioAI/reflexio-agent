"""The host can narrow discovery and learning independently of component storage."""

from dataclasses import dataclass
from functools import lru_cache

from reflexio_agent.components import FILES
from reflexio_agent.configuration import home, read_config

ALL = frozenset(FILES)

# Shared by independent reviewers. Ownership doesn't depend on installed features.
OWNERSHIP = (
    "Keep each distinct lesson with its own owner. Never substitute a different kind "
    "when its owner is unavailable. No change is valid. A report of what happened "
    "once, including a correction to that account or advice someone gave on that "
    "occasion, is reference material. It does not establish a lasting personal fact "
    "or teach a procedure for the agent. Preserve separate explicit future instructions."
)


@dataclass(frozen=True)
class ComponentAccess:
    use: frozenset[str] = ALL
    learn: frozenset[str] = ALL

    @classmethod
    def current(cls):
        # A turn checks this on every streaming callback. Keep only the
        # resulting mode sets and reparse on replacement, edit or removal.
        path = home() / "config.yaml"
        try:
            info = path.stat()
        except FileNotFoundError:
            return cls()
        return cls._load(path, info.st_ino, info.st_mtime_ns, info.st_ctime_ns)

    @classmethod
    @lru_cache(maxsize=8)
    def _load(cls, _path, _inode, _modified, _changed):
        modes = read_config().get("component_modes", {})
        if not isinstance(modes, dict):
            return cls(frozenset(), frozenset())
        return cls(
            frozenset(k for k in FILES if modes.get(k, "learn") in ("learn", "use")),
            frozenset(k for k in FILES if modes.get(k, "learn") == "learn"),
        )

    def within(self, ceiling):
        use = self.use & ceiling.use
        return ComponentAccess(use, use & self.learn & ceiling.learn)

    def authorize(self, tool, args):
        """Check model calls, including older aliases and calls from nested programs."""
        if (
            (tool == "delegate" and "subagents" not in self.use)
            or (tool == "workflow" and "workflows" not in self.use)
            or (tool == "read" and args["kind"] not in self.use)
            or (
                tool == "search" and args.get("kind") == "subagents" and "subagents" not in self.use
            )
            or (tool == "propose" and args["kind"] not in self.learn)
            or (tool == "save_tool" and "tools" not in self.learn)
            or (
                "tools" not in self.use
                and (
                    tool in {"build_tool", "use_tool", "remove_tool"}
                    or (
                        tool == "run_tool"
                        and (
                            "inputs" not in args
                            or "argv" in args
                            or args["name"] not in {"bash", "python"}
                        )
                    )
                )
            )
        ):
            raise ValueError(
                "This component operation is disabled. Do not substitute another kind."
            )

    def check(self):
        if self != self.within(self.current()):
            raise InterruptedError("Component settings changed. Start a new turn.")
