"""Tests für sources/site.py: die drei Extraktionsstufen an aufgezeichneten Fixtures
(DESIGN.md §12, Punkt 3). `requests.get` wird durch die Fixture ersetzt, kein Netzzugriff.

Fixtures, einmalig live aufgezeichnet (siehe recipe-import/tests/fixtures/):

- `site_scrapers_emmikochteinfach.html`: von `recipe-scrapers` unterstützte Domain.
- `site_jsonld_backenmachtgluecklich.html`: Domain ohne `recipe-scrapers`-Unterstützung,
  aber mit eingebettetem JSON-LD vom Typ Recipe (im `@graph`-Block).
- `site_text_wikipedia.html`: weder von `recipe-scrapers` unterstützt noch mit
  JSON-LD vom Typ Recipe - Fliesstext-Fallback über `trafilatura`.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from sources import jsonld, site

FIXTURES = Path(__file__).parent / "fixtures"


class _FakeResponse:
    def __init__(self, text: str, content_type: str = "text/html; charset=utf-8"):
        self.text = text
        self.content = text.encode("utf-8")
        self.status_code = 200
        self.headers = {"Content-Type": content_type}

    def raise_for_status(self) -> None:
        pass


def _serve_fixture(monkeypatch, fixture_name: str, content_type: str = "text/html; charset=utf-8") -> None:
    html = (FIXTURES / fixture_name).read_text(encoding="utf-8")

    def fake_get(url, headers=None, timeout=None):
        return _FakeResponse(html, content_type)

    monkeypatch.setattr(site.requests, "get", fake_get)


def test_scrapers_stage_hits_at_its_fixture(monkeypatch):
    _serve_fixture(monkeypatch, "site_scrapers_emmikochteinfach.html")
    result = site.fetch("https://emmikochteinfach.de/basilikum-pesto/")

    assert result.stage == "scrapers"
    assert result.text is None
    assert result.recipe is not None
    assert result.recipe.name
    assert result.recipe.recipeIngredient
    assert result.recipe.recipeInstructions


def test_jsonld_stage_hits_at_its_fixture(monkeypatch):
    _serve_fixture(monkeypatch, "site_jsonld_backenmachtgluecklich.html")
    result = site.fetch("https://www.backenmachtgluecklich.de/rezepte/apfelkuchen-mit-quark.html")

    assert result.stage == "jsonld"
    assert result.text is None
    assert result.recipe is not None
    assert result.recipe.recipeIngredient
    assert result.recipe.recipeInstructions


def test_text_stage_hits_at_its_fixture(monkeypatch):
    _serve_fixture(monkeypatch, "site_text_wikipedia.html")
    result = site.fetch("https://de.wikipedia.org/wiki/Spaghetti_Carbonara")

    assert result.stage == "text"
    assert result.recipe is None
    assert result.text is not None
    assert "Carbonara" in result.text


# --- JSON-LD hinter einer URL (add-jsonld-recipe-import, Aufgabe 3.2) ----------------


def _must_not_run(*args, **kwargs):
    raise AssertionError("diese Stufe darf bei einer JSON-Antwort nicht laufen")


def test_raw_json_url_is_read_as_jsonld(monkeypatch):
    """Eine Rohdatei (Gist, Webserver) kommt oft als `text/plain`: erkannt wird sie am
    Inhalt, und keine der drei HTML-Stufen laeuft."""
    _serve_fixture(monkeypatch, "jsonld_gemuese_linsen_ragu.json", "text/plain; charset=utf-8")
    monkeypatch.setattr(site, "scrape_html", _must_not_run)
    monkeypatch.setattr(site.trafilatura, "extract", _must_not_run)

    result = site.fetch("https://gist.example/raw/ragu.json")

    assert result.stage == "json"
    assert result.recipe.name == "Gemüse-Linsen-Ragù für Lasagne"
    assert result.jsonld["prepTime"] == "PT20M"
    assert result.jsonld["url"] == "https://gist.example/raw/ragu.json"


def test_broken_json_url_fails_with_the_json_wording(monkeypatch):
    def fake_get(url, headers=None, timeout=None):
        return _FakeResponse('{"@type": "Recipe", "name": ', "application/json")

    monkeypatch.setattr(site.requests, "get", fake_get)
    monkeypatch.setattr(site.trafilatura, "extract", _must_not_run)

    with pytest.raises(jsonld.InvalidJsonError, match="Das JSON ließ sich nicht lesen"):
        site.fetch("https://example.com/rezept.json")
