"""Host-initiated contribution review. A release never supplies its own acceptance criteria."""

import json
import re
import tempfile
from pathlib import Path

import httpx
from filelock import FileLock

from reflexio_agent.components import packages
from reflexio_agent.components.access import ComponentAccess
from reflexio_agent.configuration import home
from reflexio_agent.configuration.storage import internal
from reflexio_agent.tools.shell import shell


def run(code, cases):
    # Only synthetic or anonymized integer references enter the isolated process.
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder) / "work"
        work.mkdir()
        (work / "extension.py").write_text(code)
        (work / "input.json").write_text(json.dumps(cases))
        result = shell(work, "python -I -B extension.py < input.json")
        if result["returncode"] or result["exception_info"] or result.get("truncated"):
            raise ValueError("Extension failed in isolation.")
        answers = json.loads(result["output"])
    if (
        not isinstance(answers, list)
        or len(answers) != len(cases)
        or any(
            not isinstance(ids, list)
            or len(ids) > 20
            or any(type(i) is not int or not 0 <= i < len(case["edges"]) for i in ids)
            for case, ids in zip(cases, answers, strict=True)
        )
    ):
        raise ValueError("Invalid extension references.")
    return answers


def compare(item, baseline, cases) -> dict:
    if not cases or not isinstance(cases, list) or len(cases) > 100:
        raise ValueError("Provide independent checks.")
    if baseline and (
        item["name"] != baseline["name"]
        or item.get("parent") != packages.fingerprint(baseline)
        or item["revision"] <= baseline["revision"]
    ):
        raise ValueError("Unrelated baseline.")

    def score(release):
        inputs = [c["input"] for c in cases]
        if "retriever" in release["parts"]:
            outputs = run(release["parts"]["retriever"], inputs)
        else:
            outputs = []
            for path in inputs:
                value = release["parts"]
                for key in path:
                    value = value.get(key) if isinstance(value, dict) else None
                outputs.append(value)
        return [value == c["expected"] for value, c in zip(outputs, cases, strict=True)]

    passed = score(item)
    prior = score(baseline) if baseline else []
    return dict(
        candidate=packages.fingerprint(item),
        checks=packages.fingerprint(cases),
        passed=passed,
        previous=prior,
        improved=all(passed) and bool(prior) and not all(prior),
    )


def recall(name, query, expected):
    from reflexio_agent.context import Catalog

    def references():
        access = ComponentAccess.current()
        if "memory" not in access.use:
            raise ValueError("Memory is disabled.")
        entries = Catalog.load(("memory",)).entries
        names = [key[1] for key in entries]
        selected = [key[1] for key in Catalog.select(entries, query) if key[0] == "memory"][:5]
        return entries, names, selected

    def current():
        release = packages.active(packages.state()).get(name)
        if (
            not release
            or packages.fingerprint(release) != expected
            or "retriever" not in release["parts"]
        ):
            raise ValueError("Review the active extension first.")
        return release["parts"]["retriever"]

    code = current()
    entries, names, selected = references()
    index = {n: i for i, n in enumerate(names)}
    edges = [
        [
            index[ref]
            for ref in re.findall(r"\[\[([a-z0-9-]+)\]\]", entries["memory", n])
            if ref in index
        ]
        for n in names
    ]
    related = []
    try:
        results = run(code, [dict(seeds=[index[n] for n in selected], edges=edges)])
        related = [names[i] for i in results[0] if names[i] not in selected]
    except (ValueError, OSError):
        return dict(matches=references()[2], related=[], fallback=True)
    current()
    if entries != references()[0]:
        raise ValueError("Memory changed. Retry the query.")
    return dict(matches=selected, related=list(dict.fromkeys(related)), fallback=False)


def review_catalog(data, expected):
    if (
        not isinstance(data, dict)
        or data.keys() != {"releases", "revoked"}
        or packages.fingerprint(data) != expected
        or not isinstance(data["releases"], list)
        or not isinstance(data["revoked"], list)
        or not all(isinstance(h, str) and re.fullmatch("[0-9a-f]{64}", h) for h in data["revoked"])
    ):
        raise ValueError("Verify the catalog against the curator's digest.")
    catalog = {}
    for release in data["releases"]:
        item = packages.validate(release)
        if item["name"] in catalog:
            raise ValueError("Duplicate catalog entry.")
        catalog[item["name"]] = item
    with FileLock(internal(home(), "changes.lock")):
        old = packages.state()
        new = json.loads(json.dumps(old))
        new["catalog"] = catalog
        new["blocked"] = sorted(set(old["blocked"]) | set(data["revoked"]))
        # Disabling a dependency also suspends consumers. Never auto-enable them.
        while True:
            running = packages.active(new)
            blocked = [
                name
                for name, item in running.items()
                if packages.fingerprint(item) in new["blocked"]
                or item.get("requires", {}).keys() - running.keys()
            ]
            if not blocked:
                break
            for name in blocked:
                new["installed"][name]["enabled"] = False
        packages.publish(old, new)
        return packages.listing(new)


def download(url, expected):
    """Fetch only a user-specified, pinned public catalog. Do not follow redirects."""
    address = httpx.URL(url)
    if (
        address.scheme != "https"
        or not address.host
        or address.userinfo
        or address.query
        or address.fragment
        or not re.fullmatch("[0-9a-f]{64}", expected or "")
    ):
        raise ValueError("Provide a public HTTPS catalog URL and a trusted digest.")
    content = bytearray()
    try:
        with httpx.stream(
            "GET", address, trust_env=False, timeout=15, headers={"Accept-Encoding": "identity"}
        ) as response:
            if (
                response.status_code != 200
                or response.headers.get("content-encoding", "identity") != "identity"
            ):
                raise ValueError("Expected a direct uncompressed catalog download.")
            for block in response.iter_raw():
                if len(content) + len(block) > 8_000_000:
                    raise ValueError("Catalog exceeds 8 MB.")
                content.extend(block)
    except httpx.HTTPError as exc:
        raise ValueError("Could not download the catalog.") from exc
    return review_catalog(json.loads(content), expected)


def main(args) -> dict:
    action = args.operation
    if action == "list":
        return packages.listing(packages.state())
    if not args.subject:
        raise ValueError("Specify a package file or installed name.")
    path = Path(args.subject)
    if action == "catalog":
        if args.subject.startswith("https://"):
            return download(args.subject, args.digest)
        if not path.is_file() or path.stat().st_size > 8_000_000:
            raise ValueError("Choose a catalog under 8 MB.")
        data = json.loads(path.read_text())
        if not args.digest:
            return dict(digest=packages.fingerprint(data), catalog=data)
        return review_catalog(data, args.digest)
    if action == "export":
        release = packages.active(packages.state()).get(args.subject)
        if not release or packages.fingerprint(release) != args.digest:
            raise ValueError("Review the active release before export.")
        return packages.validate(release)
    if action == "recall":
        return recall(args.subject, args.query, args.digest)
    if action in ("inspect", "install", "evaluate", "promote"):
        item = packages.read(path)
        if action == "inspect":
            return dict(**packages.describe(item), release=item)
        if action in ("evaluate", "promote"):
            if not args.cases or packages.fingerprint(item) != args.digest:
                raise ValueError("Supply reviewed digest and independent case file.")
            baseline = packages.read(args.baseline) if args.baseline else None
            if baseline and packages.fingerprint(baseline) != args.previous:
                raise ValueError("Review the baseline digest.")
            result = compare(item, baseline, json.loads(args.cases.read_text()))
            if action == "evaluate":
                return result
            # Prepare a candidate catalog for independent human review, never publish.
            if not all(result["passed"]) or (baseline and not result["improved"]):
                raise ValueError("The candidate did not pass or improve on the baseline.")
            if not baseline and (item.get("parent") or item["revision"] != 1):
                raise ValueError("Supply the reviewed baseline for an update.")
            return dict(releases=[item], revoked=[])
        return packages.mutate(action, item["name"], args.digest, item)
    return packages.mutate(action, args.subject, args.digest, previous=args.previous)
