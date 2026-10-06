"""A CLI for one improvement term or matched frozen/fixed/adaptive experiments."""

import argparse
import json
import sys
from pathlib import Path
from typing import Literal, cast

from .controller import run_term
from .evaluation import Evaluator
from .models import Settings, State, Task
from .runtime import command  # initialize upstream before provider imports
from .store import Store


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "compare", "demo"))
    parser.add_argument("--tasks", type=Path, help="JSON array of task specifications")
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--model", help="LiteLLM provider/model identifier; 'offline' is scripted")
    parser.add_argument("--initial", type=Path, help="A previous released-state.json")
    parser.add_argument("--image", default="python:3.12-slim")
    parser.add_argument("--calls", type=int, default=120)
    parser.add_argument("--steps", type=int, default=4)
    parser.add_argument("--agent-steps", type=int, default=6)
    parser.add_argument("--max-tokens", type=int, default=2048)
    parser.add_argument("--pilot-calls", type=int, default=24)
    parser.add_argument("--pilot-steps", type=int, default=2)
    parser.add_argument("--mode", choices=("adaptive", "fixed", "frozen"), default="adaptive")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if args.command != "demo" and (args.tasks is None or args.model is None):
        parser.error("run and compare require --tasks and --model")
    if args.command == "demo" and args.model not in (None, "offline"):
        parser.error("demo is scripted; use run or compare for a live model")
    try:
        settings = Settings(
            model=args.model or "offline",
            image=args.image,
            calls=args.calls,
            steps=args.steps,
            agent_steps=args.agent_steps,
            max_tokens=args.max_tokens,
            pilot_calls=args.pilot_calls,
            pilot_steps=args.pilot_steps,
        )
        if args.command == "demo":
            from .demo import demo_tasks

            tasks = demo_tasks()
        else:
            tasks = tuple(Task.model_validate(t) for t in json.loads(args.tasks.read_text()))
        initial = State.model_validate_json(args.initial.read_text()) if args.initial else State()
        # Catch unavailable Docker/images before charging for any model request.
        check = command(
            ["docker", "image", "inspect", "--format", "{{.Id}}", settings.image], timeout=15
        )
        if check["returncode"] != 0:
            raise ValueError(f"Docker or image unavailable. Run: docker pull {settings.image}")
        settings = settings.model_copy(update={"image": check["output"].strip()})
        evaluator = Evaluator(tasks, settings)
        modes = (
            ("frozen", "fixed", "adaptive") if args.command in ("compare", "demo") else (args.mode,)
        )
        results = []
        for mode in modes:
            directory = args.run_dir / mode if len(modes) > 1 else args.run_dir
            results.append(
                run_term(
                    evaluator,
                    settings,
                    Store(directory),
                    cast(Literal["adaptive", "fixed", "frozen"], mode),
                    resume=args.resume,
                    initial=initial,
                )
            )
        print(json.dumps(results if len(results) > 1 else results[0], indent=2))
    except Exception as error:
        print(f"metarsi: {error}", file=sys.stderr)
        sys.exit(1)
