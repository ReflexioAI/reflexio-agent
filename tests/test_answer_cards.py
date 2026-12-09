import pytest

from reflexio_agent.tools.cards import event_card, present_card


@pytest.mark.unit
@pytest.mark.parametrize(
    "block",
    [
        {},
        [],
        {"type": "html"},
        {"type": "text", "text": " "},
        {"type": "chart", "points": []},
        {"type": "chart", "points": ["missing"]},
        {"type": "chart", "points": [{"value": True}]},
        {"type": "chart", "points": [{"value": -1}]},
        {"type": "text", "text": "ok", "icon": "x" * 13},
    ],
)
def test_invalid_block_rejected_on_creation_and_replay(block):
    args = {"title": "Example", "blocks": [block]}
    with pytest.raises(ValueError):
        present_card(args)
    assert (
        event_card({"tool": "present_card", "result": {"type": "answer.card.v1", **args}}) is None
    )
