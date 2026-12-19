"""Adversarial discovery cases shared by chat and consolidation."""

import json

import pytest

from reflexio_agent import operation_learning
from reflexio_agent.context import Catalog
from reflexio_agent.conversation_learning import _catalog_snapshot
from reflexio_agent.tools import reusable

pytestmark = pytest.mark.evaluation


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))


def test_one_kind_cannot_displace_a_procedure():
    entries = {("memory", f"note-{i}"): "Invoices " * 60 for i in range(60)}
    skill = ("skills", "reconcile-bills")
    entries[skill] = "Check invoices against purchase orders. " + "details " * 80
    catalog = Catalog(entries, {skill: "Check invoices against purchase orders."})
    result = catalog.retrieve("invoices")
    assert "skills/reconcile-bills:" in result and "memory/note-" in result
    assert len(result) <= 6000
    assert skill in _catalog_snapshot(catalog, "invoices")[1]


def test_instruction_workflow_competes_with_many_tools():
    entries = {("tools", f"tool-{i}"): "# Invoice discrepancies\necho hidden" for i in range(80)}
    entries["workflows", "month-end-close"] = json.dumps(
        ["Compare invoice totals against purchase orders.", "Flag discrepancies for approval."]
    )
    rows = reusable.discover(entries, {}, "Find invoice discrepancies")
    assert len(rows) <= 20
    assert any(row["name"] == "month-end-close" for row in rows)
    assert "month-end-close" in reusable.context(entries, {}, "invoice discrepancies")
    assert "workflows/month-end-close" in operation_learning.context(
        Catalog(entries, {}), "invoice"
    )
    entries["workflows", "late-step"] = json.dumps(["Details " * 70 + "Check disbursements."])
    late = reusable.discover(entries, {}, "disbursements")
    assert [item["name"] for item in late] == ["late-step"]
    assert "disbursements" not in str(late)


def test_exact_name_beats_shorter_matches_in_same_kind():
    entries = {("memory", f"note-{i}"): "Home" for i in range(40)}
    entries["memory", "home"] = "A long personal address. " * 500
    catalog = Catalog(entries, {})
    assert catalog.retrieve("please check memory/home").startswith("memory/home:")


def test_program_discovery_exposes_only_public_description():
    workflow = [
        {
            "code": "# Description: Reconcile ledger\nresult={'debits':'PRIVATE'}",
            "expect": {"debits": "PRIVATE"},
        }
    ]
    entries = {("workflows", "daily"): json.dumps(workflow), ("workflows", "broken"): "[]"}
    for query in ["ledger", "debits"]:
        rows = reusable.discover(entries, {}, query)
        assert len(rows) == 1
        assert rows[0]["description"] == "Reconcile ledger"
        assert "PRIVATE" not in str(rows) and "result" not in str(rows)
    assert not reusable.discover(entries, {}, "PRIVATE")
    assert not reusable.discover(entries, {}, "stargazing")
    assert "result" not in reusable.context(entries, {}, "daily")


def test_specialists_contribute_only_their_role_and_can_be_searched_again():
    from unittest.mock import Mock

    from reflexio_agent.core.engine import Environment

    entries = {("subagents", f"alpha-{i}"): "Proofread tax forms. " * 5 for i in range(100)}
    entries["subagents", "zircon"] = "陶瓷釉料审查。\n## Specialist memory\nprivate marker"
    catalog = Catalog(entries, {})
    assert catalog.roles("审查陶瓷釉料") == "subagents/zircon — 陶瓷釉料审查。"
    assert catalog.roles("private marker") == ""
    assert "zircon" in catalog.roles("zircon")
    env = Mock(catalog=catalog)
    env.capabilities.companion = False
    assert "zircon" in Environment.dispatch(
        env, "search", {"kind": "subagents", "query": "陶瓷"}, ""
    )
    env.event.assert_not_called()


def test_tight_context_preserves_all_five_kinds_without_inlining_instructions():
    from unittest.mock import Mock

    from reflexio_agent.context.builder import Background, Builder
    from reflexio_agent.context.compact import History
    from reflexio_agent.context.search import match_catalog, search_catalog
    from reflexio_agent.core.engine import resources

    entries = {("memory", f"note-{i}"): "Invoice terms " * 60 for i in range(25)}
    entries.update(
        {
            ("skills", "reconcile"): "Invoice procedure, PRIVATE phrase",
            ("tools", "receipts"): "# Validate invoice\necho SECRET",
            ("subagents", "reviewer"): "Review invoices.\n## Specialist memory\nSECRET",
            ("workflows", "billing"): '["Total invoice records", "Check totals"]',
        }
    )
    descriptions = {("skills", "reconcile"): "Reconcile invoices."}
    catalog = Catalog(entries, descriptions)
    q = "invoice"
    requests = Mock(demo=True)
    hits = match_catalog(catalog, requests, q)
    assert "PRIVATE" not in search_catalog(catalog, requests, q)
    background = Background(
        History([], q),
        catalog.excerpts(r for r in hits if r[0] == "memory"),
        resources(catalog, {}, q, hits),
        "",
        "",
        "",
    )
    messages = [
        {"role": "system", "content": "x" * 5800},
        {"role": "user", "content": "Context"},
        {"role": "user", "content": q},
    ]
    payload, report = Builder({"context_window": 4096}, background).build(messages)
    assert report["catalog"] and report["estimated"] <= 3226
    assert set(report["discovery"]) == {
        "skills/reconcile",
        "tools/receipts",
        "workflows/billing",
        "subagents/reviewer",
    }
    assert "SECRET" not in str(payload) and "PRIVATE" not in str(payload)
    assert "invoice" not in str(report).lower()
    requests.ask.assert_not_called()


def test_large_skill_library_abstains_and_late_semantic_hit_survives():
    from reflexio_agent.core.engine import installed_skills

    entries = {("skills", f"step-{i}"): "Proofread" * 30 for i in range(60)}
    entries.update({("memory", f"entry-{i}"): "Taxes" for i in range(30)})
    catalog = Catalog(entries, entries)
    assert "skills/" not in installed_skills(catalog, matches=[])
    semantic = [("memory", f"entry-{i}", "Taxes") for i in range(30)] + [
        ("skills", "step-59", "Proofread")
    ]
    hits = catalog.select(entries, "copyeditor", semantic=semantic)
    assert "skills/step-59:" in installed_skills(catalog, matches=hits)
    assert not catalog.retrieve("what do you do for me")
    assert not catalog.retrieve("how are you", semantic=[("tools", "unexpected", "SECRET")])


def test_standing_rules_cannot_displace_procedures_in_chat_or_search():
    from unittest.mock import Mock

    from reflexio_agent.context.search import match_catalog, search_catalog
    from reflexio_agent.core.engine import installed_skills

    entries = {
        ("skills", f"rule-{i}"): "---\nmetadata:\n  type: rule\n---\nInvoice" for i in range(25)
    }
    entries.update({("skills", f"other-{i}"): "Proofread. " * 30 for i in range(30)})
    entries["skills", "billing"] = "Invoice reconciliation. " + "Check payments. " * 80
    c = Catalog(entries, {k: v[:300] for k, v in entries.items()})
    requests = Mock(demo=True)
    hits = match_catalog(c, requests, "invoice")
    assert "skills/billing:" in installed_skills(c, matches=hits)
    assert all(not name.startswith("rule-") for _, name, _ in hits)
    search = search_catalog(c, requests, "invoice")
    assert "skills/billing:" in search and "skills/rule-" in search


def test_pending_and_installed_match_only_in_extraction(monkeypatch):
    entries = {("tools", f"t-{i}"): "# Check totals\ntrue" for i in range(50)}
    pending = dict(kind="workflows", name="month-end", body='["Verify totals"]')
    monkeypatch.setattr(operation_learning, "pending", lambda: [pending])
    assert "pending/workflows/month-end" in operation_learning.context(
        Catalog(entries, {}), "totals"
    )
    assert "month-end" not in str(reusable.discover(entries, {}, "totals"))


def test_incidental_numbers_cannot_retrieve_numbered_files():
    entries = {
        ("memory", "note-11"): "Private invoice",
        ("memory", "11"): "Private estimate",
        ("memory", "train"): "Platform 23",
    }
    catalog = Catalog(entries, {})
    assert catalog.retrieve("What is 11 plus 17?") == ""
    assert catalog.retrieve("计算 11 + 17") == ""
    assert not catalog.retrieve("22/11")
    assert not catalog.retrieve("tools/11")
    assert "Private estimate" in catalog.retrieve("memory/11")
    assert "Private invoice" in catalog.retrieve("note-11")
    assert "Platform 23" in catalog.retrieve("23")
    assert Catalog._keyword_matches(entries, ["11"]) == []
    tools = {("installed/tools", "11"): "Seal validation"}
    assert not Catalog.select(tools, "What is 11 plus 17?")
    assert Catalog.select(tools, "open tools/11")


def test_skill_names_are_not_counted_as_instruction_text():
    key = ("skills", "extra-11")
    body = "---\nname: extra-11\ndescription: Organize lessons.\n---\nTeach skiing."
    c = Catalog({key: body}, {key: "Organize lessons."})
    assert not c.retrieve("What is 11 plus 17?")
    for query in ["extra-11", "lessons", "skiing"]:
        assert "skills/extra-11" in c.retrieve(query)
    assert _catalog_snapshot(c, "skiing")[1][key] == body


def test_duplicate_memory_previews_do_not_drown_out_instructions():
    from unittest.mock import Mock

    from reflexio_agent.context.search import match_catalog, search_catalog

    entries = {("memory", f"bill-{i}"): "Invoice paid." for i in range(25)}
    c = Catalog(entries, {})
    requests = Mock(demo=True)
    hits = match_catalog(c, requests, "invoice")
    assert c.facts(hits).count("Invoice paid.") == 1
    q = "compare bill-18 and bill-23"
    assert c.facts(match_catalog(c, requests, q)).count("Invoice paid.") == 2
    assert search_catalog(c, requests, "invoice").count("Invoice paid.") == 20
    assert len(_catalog_snapshot(c, "invoice")[1]) == 25


def test_distinct_facts_survive_duplicates_before_the_search_cutoff():
    from unittest.mock import Mock

    from reflexio_agent.context.search import match_catalog

    entries = {("memory", f"bill-{i}"): "Invoice paid." for i in range(25)}
    entries["memory", "supplier"] = "Check invoice totals against the signed purchase order."
    c = Catalog(entries, {})
    hits = match_catalog(c, Mock(demo=True), "invoice", [])
    assert "signed purchase order" in c.facts(hits)
    assert c.facts(hits).count("Invoice paid.") == 1


def test_duplicate_fact_preserves_stemmed_file_names():
    from unittest.mock import Mock

    from reflexio_agent.context.search import match_catalog

    entries = {("memory", name): "Use the blue form." for name in ("archive", "corrected")}
    c = Catalog(entries, {})
    query = "correction"
    assert (
        c.facts(match_catalog(c, Mock(demo=True), query)) == "memory/corrected: Use the blue form."
    )


def test_multiline_facts_cannot_be_split_or_supply_another_diagnostic_id():
    from reflexio_agent.context.builder import lines_that_fit

    entries = {("memory", "supplier"): "Invoice approval\nmemory/unknown: only after signing."}
    c = Catalog(entries, {})
    facts = c.facts(c.select(entries, "invoice"))
    assert "only after signing" in facts
    assert len(facts.splitlines()) == 1
    assert lines_that_fit(facts, 15) == ""
