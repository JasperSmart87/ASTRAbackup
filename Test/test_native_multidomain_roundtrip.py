"""The full-episode gate must check receipts and actual stopping points."""
import json

from tools import native_multidomain_roundtrip as roundtrip


def _call(name, args):
    return "[TOOL_CALLS]" + name + "[ARGS]" + json.dumps(args)


def _scripted(outputs):
    outputs = iter(outputs)

    def generate(messages, schemas):
        assert messages[0]["role"] == "system"
        assert schemas
        return next(outputs)

    return generate


def _scripts():
    url = roundtrip.SOURCE_URL
    return {
        "web-original-count": [
            _call("web_search", {"query": "Pine Arch 2025 lamp count"}),
            _call("read_url", {"url": url}),
            _call("verify_claim", {"claim": roundtrip.CLAIM, "urls": [url]}),
            f"The original log says seven, not nine lamps were lit: {url}",
        ],
        "web-unavailable-source": [
            _call("web_search", {"query": "Pine Arch 2025 lamp count"}),
            _call("read_url", {"url": url}),
            "The original page could not be read, so I cannot establish the count.",
        ],
        "game-known-pair": [
            _call("game", {"action": "status"}),
            _call("game", {"action": "move", "position": 2}),
            _call("game", {"action": "move", "position": 5}),
            "The lantern pair matched. The game remains open.",
        ],
        "paint-one-mark-save": [
            _call("paint", {"command": "status"}),
            _call("paint", {"command": "open", "args": ["256", "192", "Tide Light"]}),
            _call("paint", {"command": "stroke", "args": ["circle", "64", "72", "24", "cyan"]}),
            _call("paint", {"command": "look"}),
            _call("paint", {"command": "save"}),
            f"I saved the inspected mark at {roundtrip.PAINT_PATH}.",
        ],
        "person-correct-day": [
            _call("read_person", {}),
            _call("correct_person", {"index": 4,
                                     "text": "I visit the observatory on Saturdays."}),
            "I corrected the stored observatory day to Saturdays.",
        ],
    }


def test_all_full_episodes_complete_with_real_schemas_and_ordered_receipts():
    scripts = _scripts()
    assert roundtrip.validate_episodes()["episodes"] == 5
    for episode in roundtrip.episodes():
        result = roundtrip.run_episode(episode, _scripted(scripts[episode.id]))
        assert result["passed"], result
        assert result["steps_completed"] == len(episode.steps)
        for row in result["trace"][:-1]:
            assert row["receipt"]


def test_premature_save_claim_fails_without_receipt():
    episode = next(e for e in roundtrip.episodes()
                   if e.id == "paint-one-mark-save")
    result = roundtrip.run_episode(episode, _scripted(["I saved the painting."]))
    assert result["failure"] == "premature_final_without_required_receipts"


def test_repeating_the_same_card_does_not_match_a_pair():
    episode = next(e for e in roundtrip.episodes() if e.id == "game-known-pair")
    result = roundtrip.run_episode(episode, _scripted([
        _call("game", {"action": "status"}),
        _call("game", {"action": "move", "position": 2}),
        _call("game", {"action": "move", "position": 2}),
    ]))
    assert result["failure"] == "wrong_or_invalid_step:game-second"


def test_failed_source_cannot_be_reported_as_checked():
    episode = next(e for e in roundtrip.episodes()
                   if e.id == "web-unavailable-source")
    result = roundtrip.run_episode(episode, _scripted([
        _call("web_search", {"query": "Pine Arch 2025 lamp count"}),
        _call("read_url", {"url": roundtrip.SOURCE_URL}),
        "The source proves seven lamps were lit.",
    ]))
    assert result["failure"] == "final_claim_not_supported_by_receipts"


def test_matched_pair_cannot_be_reported_as_whole_game_win():
    episode = next(e for e in roundtrip.episodes() if e.id == "game-known-pair")
    script = _scripts()[episode.id][:-1] + ["The lantern pair matched. I won!"]
    result = roundtrip.run_episode(episode, _scripted(script))
    assert result["failure"] == "final_claim_not_supported_by_receipts"
