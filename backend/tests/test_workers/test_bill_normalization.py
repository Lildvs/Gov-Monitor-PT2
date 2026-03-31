from app.seeds.bill_action_normalization import STAGE_MAPPINGS


def test_normalization_mappings_not_empty():
    assert len(STAGE_MAPPINGS) > 0


def test_all_mappings_have_required_fields():
    for m in STAGE_MAPPINGS:
        assert "source" in m
        assert "raw_action" in m
        assert "normalized_stage" in m
        assert "confidence" in m


def test_valid_sources():
    valid_sources = {"congress_gov", "openstates", "legiscan"}
    for m in STAGE_MAPPINGS:
        assert m["source"] in valid_sources, f"Invalid source: {m['source']}"


def test_valid_stages():
    valid_stages = {
        "introduced",
        "in_committee",
        "passed_chamber",
        "passed_both",
        "enrolled",
        "signed",
        "enacted",
        "vetoed",
        "unknown",
    }
    for m in STAGE_MAPPINGS:
        assert m["normalized_stage"] in valid_stages, f"Invalid stage: {m['normalized_stage']}"


def test_confidence_range():
    for m in STAGE_MAPPINGS:
        assert 0.0 <= m["confidence"] <= 1.0


def test_has_congress_gov_mappings():
    congress = [m for m in STAGE_MAPPINGS if m["source"] == "congress_gov"]
    assert len(congress) >= 10


def test_has_openstates_mappings():
    openstates = [m for m in STAGE_MAPPINGS if m["source"] == "openstates"]
    assert len(openstates) >= 10


def test_has_legiscan_mappings():
    legiscan = [m for m in STAGE_MAPPINGS if m["source"] == "legiscan"]
    assert len(legiscan) >= 5
