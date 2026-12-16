"""Cache-key and cacheability rules (no database)."""

from app.models.schemas import AnalyzeSiteResponse
from app.services import report_store as rs
from app.services.mock_data import mock_response


def test_cache_key_ignores_case_and_whitespace_but_not_inputs():
    base = rs.cache_key("100 Congress Ave,  Austin TX", "Coffee Shop", None, 500)
    assert base == rs.cache_key("100 congress ave, austin tx ", "coffee shop", None, 500)
    assert base != rs.cache_key("100 Congress Ave, Austin TX", "Coffee Shop", 4000, 500)
    assert base != rs.cache_key("100 Congress Ave, Austin TX", "Coffee Shop", None, 800)
    assert base != rs.cache_key("100 Congress Ave, Austin TX", "Bakery", None, 500)


def test_cache_key_changes_when_scoring_rules_change(monkeypatch):
    before = rs.cache_key("a", "b", None, 500)
    monkeypatch.setattr(rs, "scoring_version", lambda: "different-weights")
    assert rs.cache_key("a", "b", None, 500) != before


def test_location_key_groups_nearby_points():
    # Same grid cell (3 decimals ~ 110 m). Points straddling a cell edge do not group;
    # that is fine because one address always geocodes to the same point.
    assert rs.location_key(30.2641, -97.7431, "Coffee  Shop") == rs.location_key(30.2644, -97.7429, "coffee shop")
    assert rs.location_key(30.2645, -97.743, "x") != rs.location_key(30.2745, -97.743, "x")


def _complete() -> AnalyzeSiteResponse:
    r = mock_response("addr", "coffee", None, 500)
    r.data_sources = {"pois": "overpass", "demographics": "census_acs5"}
    return r


def test_only_complete_live_results_are_cacheable():
    assert rs.is_cacheable(_complete())

    mock = mock_response("addr", "coffee", None, 500)  # data_sources.mode == "mock"
    assert not rs.is_cacheable(mock)

    no_pois = _complete()
    no_pois.data_sources["pois"] = "unavailable"
    assert not rs.is_cacheable(no_pois)

    no_census = _complete()
    no_census.data_sources["demographics"] = None
    assert not rs.is_cacheable(no_census)
