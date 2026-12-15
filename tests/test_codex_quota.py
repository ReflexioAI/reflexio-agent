import time

import jwt
import pytest

from reflexio_agent.models import codex_quota as quota


@pytest.mark.unit
def test_weekly_quota_requires_same_account_and_workspace(monkeypatch):
    reset = int(time.time()) + 604800
    bucket = {"secondary": {"resetsAt": reset, "usedPercent": 0, "windowDurationMins": 10080}}
    report = {"accountId": "work", "rateLimitsByLimitId": {"codex": bucket}}
    account = {"email": "a@example.com", "planType": "team"}
    monkeypatch.setattr(quota, "host_reading", lambda refresh: (account, report))
    claims = {
        "sub": "a",
        "email_verified": True,
        "email": account["email"],
        "https://api.openai.com/auth": {"chatgpt_account_id": "work"},
    }
    grant = {"sub": "a", "id_token": jwt.encode(claims, "unused-for-test-signature" * 2)}
    assert quota.matching_usage(grant)["limits"] == [{"label": "Weekly", "reset": reset, "used": 0}]
    report["accountId"] = "other"
    assert not quota.matching_usage(grant)
    del report["accountId"]
    assert not quota.matching_usage(grant)
    report["accountId"] = "work"
    account["email"] = "another@example.com"
    assert not quota.matching_usage(grant)


@pytest.mark.unit
def test_provider_quota_excludes_expired_and_model_specific_windows():
    assert not quota.quota_windows({"rateLimits": {"primary": {"resetsAt": 1, "usedPercent": 10}}})
    assert not quota.quota_windows({"rateLimitsByLimitId": {"model": {"secondary": {}}}})


@pytest.mark.unit
def test_missing_cli_is_cached(monkeypatch):
    monkeypatch.setattr(quota, "_cache", {})
    calls = []

    async def missing():
        calls.append(1)
        raise FileNotFoundError

    monkeypatch.setattr(quota, "_read", missing)
    assert quota.host_reading() == ({}, {})
    assert quota.host_reading() == ({}, {})
    assert len(calls) == 1


@pytest.mark.unit
def test_signed_in_host_meter_is_included_by_default(tmp_path, monkeypatch):
    from reflexio_agent.configuration import settings, setup

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    monkeypatch.setattr(setup, "credential", lambda *args: None)
    monkeypatch.setattr(
        setup,
        "host_reading",
        lambda refresh: (
            {},
            {"rateLimits": {"primary": {"usedPercent": 15, "resetsAt": int(time.time()) + 7200}}},
        ),
    )
    host = setup.usage_report(settings())["providers"][-1]
    assert host["provider"] == "codex" and host["limits"][0]["used"] == 15
    monkeypatch.setattr(setup, "host_reading", lambda refresh: ({}, {}))
    assert all(
        entry["provider"] != "codex" for entry in setup.usage_report(settings())["providers"]
    )


@pytest.mark.integration
def test_cli_protocol_reads_quota_without_starting_a_turn(tmp_path, monkeypatch):
    import asyncio
    import os
    import sys

    from reflexio_agent import configuration

    # A Finder launch has neither the npm launcher nor its interpreter on PATH.
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr(configuration, "_HOST_BIN_DIRS", (str(tmp_path),))
    (tmp_path / "quota-runtime").symlink_to(sys.executable)
    cli = tmp_path / "codex"
    cli.write_text(
        "#!/usr/bin/env quota-runtime\n"
        """import json, sys
assert sys.argv[1:] == ["app-server", "--listen", "stdio://"]
def receive(method):
    msg = json.loads(input())
    assert msg["method"] == method
    return msg.get("id")
def reply(method, result):
    print(json.dumps({"id": receive(method), "result": result}), flush=True)
reply("initialize", {})
receive("initialized")
reply("account/read", {"account": {"type": "chatgpt"}})
print('{"method":"account/updated"}', flush=True)
reply("account/rateLimits/read", {"rateLimits": {"primary": {"usedPercent": 8}}})
sys.stdin.read()
"""
    )
    cli.chmod(0o755)
    account, report = asyncio.run(quota._read())
    assert os.environ["PATH"] == "/usr/bin:/bin"
    assert account["type"] == "chatgpt"
    assert quota.quota_windows(report) == [{"label": "Primary", "reset": None, "used": 8}]


@pytest.mark.unit
def test_details_keep_credit_and_model_data_out_of_account_summary():
    report = {
        "rateLimits": {"credits": {"balance": "5741", "hasCredits": True}},
        "rateLimitsByLimitId": {"reviews": {"primary": {"usedPercent": 81}}},
        "rateLimitResetCredits": {
            "availableCount": 1,
            "credits": [{"expiresAt": 2000000000, "status": "available", "id": "opaque"}],
        },
    }
    result = quota.provider_usage({"planType": "promax"}, report)
    assert result["limits"] == []
    details = result["details"]
    assert details["planType"] == "promax" and details["availableCount"] == 1
    assert details["resetCredits"] == [{"expiresAt": 2000000000, "status": "available"}]
    standard, reviews = details["groups"]
    assert reviews["limits"][0]["used"] == 81
    assert standard["credits"] == {"balance": "5741", "hasCredits": True}
