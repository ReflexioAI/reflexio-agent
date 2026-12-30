"""Create one draft on the reviewed GitHub repository. No merge or updates."""

import re
from pathlib import Path

from reflexio_agent.tools.shell import command


def verify_origin(job):
    url = job.git("remote", "get-url", "origin", cwd=job.source)
    if url.removesuffix(".git") not in {
        f"https://github.com/{job.github}",
        f"git@github.com:{job.github}",
    }:
        raise ValueError("The repository must match its GitHub origin.")


def api(job, path, query, *options):
    job.check()
    result = command(
        [
            "gh",
            "api",
            "--hostname",
            "github.com",
            f"repos/{job.github}/{path}",
            "--jq",
            query,
            *options,
        ],
        env={"PATH": job.git_env["PATH"], "HOME": str(Path.home()), "GH_PROMPT_DISABLED": "1"},
        cwd=job.store,
        check=job.check,
        timeout=30,
    )
    if result["returncode"]:
        raise ValueError(
            "Could not verify GitHub. Check the host's gh sign-in and repository access."
        )
    return result["output"].strip()


def publish(job, report, diff):
    # Only target main at the same revision, never an arbitrary branch supplied
    # by the model. A lease with an empty expected value means create-only.
    def verify_base():
        verify_origin(job)
        if api(job, "git/ref/heads/main", ".object.sha") != job.base:
            raise ValueError("GitHub main changed. Start from the latest main.")

    verify_base()
    commit = report["commit"]
    tree = job.git("rev-parse", "HEAD^{tree}")
    branch = "reflexio/" + tree[:20]
    target = {
        "operation": "publish",
        "base": job.base,
        "commit": commit,
        "destination": f"https://github.com/{job.github}",
        "branch": branch,
        "base_branch": "main",
    }
    job.review(target, patch=diff)
    job.validate()
    verify_base()
    report["branch"] = branch
    job.progress("Publishing draft…")
    ref = f"refs/heads/{branch}"
    auth = ("-c", "credential.helper=!gh auth git-credential")
    url = target["destination"] + ".git"
    if job.git(*auth, "ls-remote", "--heads", url, ref, network=True):
        raise ValueError("This change already has a branch. Check its existing pull request.")
    job.validate()
    job.git(
        *auth,
        "push",
        f"--force-with-lease={ref}:",
        url,
        f"{commit}:{ref}",
        network=True,
    )
    if api(job, f"git/ref/heads/{branch}", ".object.sha") != commit:
        raise ValueError("Could not verify the new branch.")
    verify_base()
    job.validate()
    number = api(
        job,
        "pulls",
        ".number",
        "--method",
        "POST",
        "-f",
        "title=Review Reflexio assignment",
        "-f",
        f"head={branch}",
        "-f",
        "base=main",
        "-F",
        "draft=true",
        "-f",
        f"body=Independent check exit status before {report['before']}, after {report['after']}. "
        "Review the patch and CI before merging.",
    )
    if (
        not re.fullmatch("[1-9][0-9]*", number)
        or api(job, f"pulls/{number}", ".head.sha") != commit
    ):
        raise ValueError("Could not verify the draft pull request.")
    url = f"{target['destination']}/pull/{number}"
    report.update(draft=url, review=url + "/files", checks=url + "/checks")
