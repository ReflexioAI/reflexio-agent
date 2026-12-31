"""Bounded parallel assignments. Only the coordinator waits for dependencies."""

import re
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from copy import copy
from threading import Lock
from uuid import uuid4

from reflexio_agent.subagents import assignment


def validate(tasks, catalog, remaining):
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 8:
        raise ValueError("Plan one to eight assignments.")
    plan = {}
    for item in tasks:
        if not isinstance(item, dict):
            raise ValueError("Expected an assignment object.")
        if "agent" in item or "repository" in item:
            raise ValueError("External specialists require an individual host review.")
        key = item["id"]
        if not re.fullmatch("[a-zA-Z0-9_-]{1,48}", key) or key in plan:
            raise ValueError("Use unique short assignment IDs.")
        if ("name" in item) == ("instructions" in item):
            raise ValueError("Supply either a saved name or inline instructions.")
        needs = item.get("after", [])
        if not isinstance(needs, list) or not all(isinstance(k, str) for k in needs):
            raise ValueError("Expected a list of dependency IDs.")
        calls = item.get("calls", 1)
        if type(calls) is not int or calls < 1:
            raise ValueError("Use a positive request budget.")
        instructions = (
            catalog.entries["subagents", item["name"]] if "name" in item else item["instructions"]
        )
        assignment(instructions, item["task"], inline=True)
        plan[key] = dict(item, after=needs, calls=calls, instructions=instructions)
    if sum(job["calls"] for job in plan.values()) >= remaining:
        raise ValueError(
            f"Allow at most {remaining - 1} worker calls. Reserve one for the final reply."
        )
    done = set()
    while len(done) < len(plan):
        ready = {k for k, j in plan.items() if set(j["after"]) <= done} - done
        if not ready:
            raise ValueError("Unknown or cyclic assignment dependencies.")
        done.update(ready)
    return plan


def execute(plan, requests, event, worker):
    # Each request object owns its preview, image and retry limit. Count actual
    # provider attempts in the parent, including failed attempts and retries.
    lock = Lock()
    results = {}
    pending = dict(plan)
    running = {}
    batch = uuid4().hex

    def progress(key, status):
        job = plan[key]
        event(
            "specialist",
            dict(batch=batch, id=key, name=job.get("name"), after=job["after"], status=status),
        )

    def record(kind, data):
        with lock:
            if kind == "request":
                requests.left -= 1
                data = dict(data, remaining=requests.left)
            return event(kind, data)

    def run(key, job, inputs):
        child = copy(requests)
        child.left = job["calls"]
        child.reserve = 0
        child.image = child.preview = None
        child.event = record
        requests.check()
        progress(key, "running")
        try:
            reply = worker(child, job, inputs)
            outcome = {"reply": reply}
        except InterruptedError:
            raise
        except Exception as error:  # One worker failure must not discard sibling answers.
            requests.check()
            outcome = {"error": str(error)[:300]}
        progress(key, "failed" if "error" in outcome else "completed")
        return outcome

    for key in plan:
        progress(key, "waiting")
    with ThreadPoolExecutor(max_workers=3) as pool:
        while pending or running:
            requests.check()
            for key, job in list(pending.items()):
                if len(running) >= 3 or not results.keys() >= set(job["after"]):
                    continue
                del pending[key]
                if any("error" in results[k] for k in job["after"]):
                    results[key] = {"error": "Dependency failed"}
                    progress(key, "skipped")
                    continue
                inputs = {k: results[k]["reply"] for k in job["after"]}
                running[pool.submit(run, key, job, inputs)] = key
            if running:
                for future in wait(running, return_when=FIRST_COMPLETED).done:
                    results[running.pop(future)] = future.result()
    return {k: results[k] for k in plan}
