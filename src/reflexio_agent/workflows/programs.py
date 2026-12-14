"""Explicit recovery of deterministic, read-only steps from a session journal."""

import hashlib
import json

from reflexio_agent.tools import program, vault


def validate(steps):
    for step in steps:
        if not isinstance(step, dict) or step.keys() != {"code", "expect"}:
            raise ValueError("Each program step needs code and expect.")
        program.validate(step["code"])
        if not isinstance(step["expect"], dict) or not step["expect"]:
            raise ValueError("Supply a nonempty object of expected result fields.")


def execute(env, name, steps, resume):
    def check_folder():
        if env.vault_root is not None and vault.selected() != env.vault_root:
            raise ValueError("The notes folder changed. Start a new turn.")

    # The same name can refer to a different revision or a different notes folder.
    scope = json.dumps([steps, str(env.vault_root)], sort_keys=True, allow_nan=False)
    revision = hashlib.sha256(scope.encode()).hexdigest()
    state: dict = dict(name=name, revision=revision, verified=0, previous=None)
    if resume:
        record = next(
            (
                e["data"]
                for e in reversed(env.session.events())
                if e["kind"] == "workflow_checkpoint" and e["data"]["name"] == name
            ),
            None,
        )
        if not record or record["revision"] != revision:
            raise ValueError("No matching workflow checkpoint in this session.")
        check_folder()
        state = record
    else:
        env.event("workflow_checkpoint", state.copy())
    start = state["verified"]
    for index in range(start, len(steps)):
        step = steps[index]
        env.event("step", f"{name} {index + 1}/{len(steps)}")
        result = program.run(step["code"], state["previous"], env.requests.check, env.execute)
        env.requests.check()
        check_folder()
        if not isinstance(result, dict) or any(
            key not in result
            or json.dumps(result[key], sort_keys=True) != json.dumps(value, sort_keys=True)
            for key, value in step["expect"].items()
        ):
            return {"error": f"Verification failed at step {index + 1}.", "verified": index}
        state = dict(state, verified=index + 1, previous=result)
        env.event("workflow_checkpoint", state)
    return {"verified": len(steps), "resumed_from": start, "output": state["previous"]}
