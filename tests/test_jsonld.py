"""Tests fuer sources/jsonld.py (add-jsonld-recipe-import, Aufgabe 2.2): wo der
Rezeptknoten gefunden wird, was geprueft wird und welche Meldung bei welchem Mangel
herausgeht. Ohne Netzzugriff, die Fixture ist das Artefakt vom 2026-11-27.
"""
from __future__ import annotations

import json

import pytest

from conftest import FIXTURES_DIR
from sources import jsonld

RAGU_TEXT = (FIXTURES_DIR / "jsonld_gemuese_linsen_ragu.json").read_text(encoding="utf-8")
RAGU = json.loads(RAGU_TEXT)


def _minimal(**overrides) -> dict:
    node = {
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": "Pfannkuchen",
        "recipeIngredient": ["200 g Mehl", "2 Eier"],
        "recipeInstructions": ["Verrühren", "Backen"],
    }
    node.update(overrides)
    return {k: v for k, v in node.items() if v is not None}


def test_artifact_from_claude_is_read_completely():
    result = jsonld.read(RAGU_TEXT.encode("utf-8"))

    assert result.stage == "json"
    assert result.recipe.name == "Gemüse-Linsen-Ragù für Lasagne"
    assert len(result.recipe.recipeIngredient) == 26
    assert len(result.recipe.recipeInstructions) == 8
    assert result.recipe.totalTime == "PT90M"
    assert result.recipe.recipeYield == "6 Portionen"
    # Der Knoten geht unverändert weiter, samt Schrittnamen und Feldern, die `Recipe`
    # nicht kennt.
    assert result.jsonld["recipeInstructions"][0]["name"] == "Pekannüsse rösten"
    assert result.jsonld["recipeNotes"] == RAGU["recipeNotes"]


def test_top_level_list():
    result = jsonld.read(json.dumps([_minimal()]))

    assert result.recipe.name == "Pfannkuchen"


def test_recipe_inside_graph_gets_the_context():
    recipe = {k: v for k, v in _minimal().items() if k != "@context"}
    document = {"@context": "https://schema.org", "@graph": [{"@type": "WebPage", "name": "Seite"}, recipe]}
    result = jsonld.read(json.dumps(document))

    assert result.recipe.name == "Pfannkuchen"
    assert result.jsonld["@context"] == "https://schema.org"


def test_type_as_list():
    result = jsonld.read(json.dumps(_minimal(**{"@type": ["Recipe", "NewsArticle"]})))

    assert result.recipe.name == "Pfannkuchen"


def test_howto_sections_are_flattened():
    steps = [
        {"@type": "HowToSection", "name": "Teig", "itemListElement": [
            {"@type": "HowToStep", "text": "Mehl und Eier verrühren"},
        ]},
        {"@type": "HowToSection", "name": "Backen", "itemListElement": [
            {"@type": "HowToStep", "text": "In der Pfanne ausbacken"},
        ]},
    ]
    result = jsonld.read(json.dumps(_minimal(recipeInstructions=steps)))

    assert result.recipe.recipeInstructions == ["Mehl und Eier verrühren", "In der Pfanne ausbacken"]


def test_code_fence_and_byte_order_mark_are_ignored():
    fenced = "﻿```json\n" + json.dumps(_minimal()) + "\n```\n"
    result = jsonld.read(fenced.encode("utf-8"))

    assert result.recipe.name == "Pfannkuchen"
    assert jsonld.looks_like_json(fenced.encode("utf-8"))


def test_source_url_fills_a_missing_url_only():
    assert jsonld.read(json.dumps(_minimal()), source_url="https://a.example/r").jsonld["url"] == "https://a.example/r"
    own = jsonld.read(json.dumps(_minimal(url="https://b.example/r")), source_url="https://a.example/r")
    assert own.jsonld["url"] == "https://b.example/r"


def test_broken_json_names_the_position():
    with pytest.raises(jsonld.InvalidJsonError, match=r"Das JSON ließ sich nicht lesen \(Zeile 1, Spalte"):
        jsonld.read(RAGU_TEXT[:200].replace("\n", " "))


def test_not_utf8():
    with pytest.raises(jsonld.InvalidJsonError, match="nicht UTF-8"):
        jsonld.read(b'{"name": "K\xe4se"}')


def test_json_without_a_recipe():
    with pytest.raises(jsonld.NoJsonRecipeError, match=r"kein Rezept nach schema\.org"):
        jsonld.read(json.dumps({"@type": "WebPage", "name": "Seite"}))


def test_two_recipes():
    with pytest.raises(jsonld.NoJsonRecipeError, match=r"2 Rezepte\. Bitte eins nach dem anderen"):
        jsonld.read(json.dumps([_minimal(), _minimal(name="Waffeln")]))


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"name": "  "}, "Im JSON-Rezept fehlt der Name (name)."),
        ({"recipeIngredient": None}, "Im JSON-Rezept fehlen die Zutaten (recipeIngredient)."),
        ({"recipeInstructions": []}, "Im JSON-Rezept fehlen die Zubereitungsschritte (recipeInstructions)."),
        (
            {"recipeIngredient": [], "recipeInstructions": None},
            "Im JSON-Rezept fehlen die Zutaten (recipeIngredient) und "
            "die Zubereitungsschritte (recipeInstructions).",
        ),
    ],
)
def test_missing_parts_are_named(overrides, expected):
    with pytest.raises(jsonld.IncompleteJsonRecipeError) as exc_info:
        jsonld.read(json.dumps(_minimal(**overrides)))

    assert str(exc_info.value) == expected


@pytest.mark.parametrize(
    "data", [b"", b"500 g Mehl", b'"nur ein String"', b"42", b"<html></html>", b"{ kaputt"]
)
def test_looks_like_json_rejects_non_documents(data):
    assert not jsonld.looks_like_json(data)
