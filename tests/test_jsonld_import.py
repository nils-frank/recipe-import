"""Der JSON-LD-Weg im Zusammenspiel (add-jsonld-recipe-import, Aufgaben 3.3 und 4.1 bis
4.4): vom Upload oder der URL bis zur Push-Meldung, mit ersetzten Gegenstellen und ohne
Netzzugriff (DESIGN.md §12).
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta

import pytest
from fastapi import BackgroundTasks

import app as app_module
import config
import mealie_client
from conftest import FIXTURES_DIR
from schema import Recipe
from sources import SourceResult, jsonld

RAGU_BYTES = (FIXTURES_DIR / "jsonld_gemuese_linsen_ragu.json").read_bytes()
RAGU = json.loads(RAGU_BYTES)
RAGU_NAME = "Gemüse-Linsen-Ragù für Lasagne"

# Vor dem Ersetzen in conftest.py festgehalten: das Modul wird beim Sammeln importiert,
# die Fixture läuft erst je Test.
REAL_COMPLETE = mealie_client.complete


def _forbidden(*args, **kwargs):
    raise AssertionError("unerwarteter Aufruf einer Gegenstelle")


@pytest.fixture
def notes(monkeypatch):
    sent: list[tuple[str, str, str | None]] = []
    monkeypatch.setattr(
        app_module.ha_notify, "notify", lambda title, message, link=None: sent.append((title, message, link))
    )
    return sent


@pytest.fixture
def payload_dir(tmp_path, monkeypatch):
    directory = tmp_path / "queue"
    monkeypatch.setattr(config, "QUEUE_PAYLOAD_DIR", str(directory))
    return directory


@pytest.fixture
def tags(monkeypatch):
    seen: list[list[str]] = []
    monkeypatch.setattr(app_module.mealie_client, "set_tags", lambda slug, t: seen.append(list(t)))
    return seen


@pytest.fixture(autouse=True)
def no_upstream(monkeypatch):
    """Weder Sprachmodell noch Seitenabruf noch Namensstufe dürfen auf diesem Weg laufen.
    Die Namensstufe ist hier ausdrücklich eingeschaltet und verboten: so zeigt jeder Test,
    dass der JSON-LD-Weg sie gar nicht erst fragt."""
    monkeypatch.setattr(config, "NAMING_ENABLED", True)
    monkeypatch.setattr(app_module.naming, "make_name", _forbidden)
    monkeypatch.setattr(app_module, "extract_recipe", _forbidden)
    monkeypatch.setattr(app_module, "extract_recipe_from_images", _forbidden)
    monkeypatch.setattr(app_module.mealie_client, "import_url", _forbidden)
    monkeypatch.setattr(app_module.mealie_client, "create_from_jsonld", _forbidden)
    monkeypatch.setattr(app_module.mealie_client, "recipe_link", lambda slug: f"https://mealie/{slug}")
    monkeypatch.setattr(app_module.site, "fetch", _forbidden)
    monkeypatch.setattr(app_module.youtube, "fetch", _forbidden)


def _mealie_creates(monkeypatch, slug="gemuse-linsen-ragu-fur-lasagne"):
    created: list[dict] = []

    def create(data):
        created.append(data)
        return slug

    monkeypatch.setattr(app_module.mealie_client, "create_from_jsonld", create)
    return created


def _upload(data: bytes = RAGU_BYTES, name: str = "Text.txt", content_type: str = "text/plain"):
    return [app_module.document.Upload(filename=name, content_type=content_type, data=data)]


# --- Upload --------------------------------------------------------------------------


def test_copied_json_text_becomes_a_recipe(
    monkeypatch, isolated_store, notes, payload_dir, tags, mealie_complete_off
):
    created = _mealie_creates(monkeypatch)
    uploads = _upload()

    asyncio.run(app_module._process_file(uploads))

    assert len(created) == 1
    node = created[0]
    # Der Knoten selbst geht an Mealie, samt Schrittnamen - nicht `to_jsonld(recipe)`.
    assert node["recipeInstructions"][0]["name"] == "Pekannüsse rösten"
    assert node["name"] == RAGU_NAME
    # Zeiten und Notizen trägt `complete` nach, mit demselben Knoten.
    assert mealie_complete_off == [("gemuse-linsen-ragu-fur-lasagne", node)]
    # Keine Stichwörter als Tags.
    assert tags == [["auto-import"]]
    assert notes == [("Rezept angelegt", RAGU_NAME, "https://mealie/gemuse-linsen-ragu-fur-lasagne")]
    h = app_module.document.content_hash(uploads)
    assert isolated_store.find(h)["status"] == "done"


def test_same_json_twice_links_the_existing_recipe(monkeypatch, isolated_store, notes, payload_dir, tags):
    created = _mealie_creates(monkeypatch)

    asyncio.run(app_module._process_file(_upload()))
    asyncio.run(app_module._process_file(_upload(name="rezept.json", content_type="application/json")))

    assert len(created) == 1
    assert notes[-1][0] == "Rezept schon vorhanden"
    assert notes[-1][2] == "https://mealie/gemuse-linsen-ragu-fur-lasagne"


def test_incomplete_json_fails_with_its_reason(monkeypatch, isolated_store, notes, payload_dir):
    node = {k: v for k, v in RAGU.items() if k != "recipeIngredient"}
    uploads = _upload(json.dumps(node).encode("utf-8"))

    asyncio.run(app_module._process_file(uploads))

    h = app_module.document.content_hash(uploads)
    assert isolated_store.find(h)["status"] == "failed"
    assert notes == [("Import fehlgeschlagen", "Im JSON-Rezept fehlen die Zutaten (recipeIngredient).", None)]


def test_broken_json_file_fails_with_the_json_wording(monkeypatch, isolated_store, notes, payload_dir):
    asyncio.run(app_module._process_file(_upload(RAGU_BYTES[:300], "rezept.json", "application/json")))

    assert notes[0][0] == "Import fehlgeschlagen"
    assert notes[0][1].startswith("Das JSON ließ sich nicht lesen")


def test_unreachable_mealie_parks_the_json_with_its_bytes(
    monkeypatch, isolated_store, notes, payload_dir, tags
):
    def down(data):
        raise mealie_client.MealieUnavailableError("Connection refused")

    monkeypatch.setattr(app_module.mealie_client, "create_from_jsonld", down)
    uploads = _upload()
    h = app_module.document.content_hash(uploads)

    asyncio.run(app_module._process_file(uploads))

    row = isolated_store.find(h)
    assert row["status"] == "queued"
    assert (payload_dir / h).exists()
    assert notes == [("Import später", app_module._TRANSIENT_MESSAGES["MealieUnavailableError"], None)]

    created = _mealie_creates(monkeypatch)
    later = datetime.fromisoformat(row["due_at"]) + timedelta(seconds=1)
    asyncio.run(app_module._run_due_once(later))

    assert created[0]["name"] == RAGU_NAME
    assert isolated_store.find(h)["status"] == "done"
    assert not (payload_dir / h).exists()
    assert notes[-1][0] == "Rezept angelegt"


# --- Bildstufe -----------------------------------------------------------------------


@pytest.fixture
def image_on(monkeypatch):
    monkeypatch.setattr(config, "IMAGE_ENABLED", True)
    monkeypatch.setattr(app_module.mealie_client, "get_recipe", lambda slug: {"id": "r1", "slug": slug})
    generated: list[tuple[str, list[str]]] = []

    def generate(title, ingredients):
        generated.append((title, list(ingredients)))
        return b"bild"

    monkeypatch.setattr(app_module.image, "generate", generate)
    monkeypatch.setattr(app_module.mealie_client, "set_image", lambda slug, data: None)
    return generated


def test_json_recipe_that_brought_its_image_gets_no_generated_one(
    monkeypatch, isolated_store, notes, payload_dir, tags, image_on
):
    _mealie_creates(monkeypatch)
    monkeypatch.setattr(app_module.mealie_client, "has_image", lambda recipe: True)

    asyncio.run(app_module._process_file(_upload()))

    assert image_on == []
    assert tags == [["auto-import"]]


def test_json_recipe_without_image_gets_a_generated_one(
    monkeypatch, isolated_store, notes, payload_dir, tags, image_on
):
    _mealie_creates(monkeypatch)
    monkeypatch.setattr(app_module.mealie_client, "has_image", lambda recipe: False)

    asyncio.run(app_module._process_file(_upload()))

    assert image_on[0][0] == RAGU_NAME
    assert image_on[0][1][0] == "60 g Pekannüsse"
    assert tags == [["auto-import", app_module.IMAGE_TAG]]


# --- URL -----------------------------------------------------------------------------


URL = "https://gist.example/raw/ragu.json"


def test_url_serving_json_reaches_mealie_as_its_node(monkeypatch, isolated_store, notes, tags):
    monkeypatch.setattr(app_module.mealie_client, "import_url", lambda url: None)
    monkeypatch.setattr(app_module.site, "fetch", lambda url: jsonld.read(RAGU_BYTES, source_url=url))
    created = _mealie_creates(monkeypatch)

    asyncio.run(app_module._process_import(URL))

    assert created[0]["url"] == URL
    assert created[0]["prepTime"] == "PT20M"
    assert notes[-1] == (
        "Rezept angelegt", RAGU_NAME, "https://mealie/gemuse-linsen-ragu-fur-lasagne"
    )


def test_recipe_path_fills_the_time_mealie_drops(
    monkeypatch, isolated_store, notes, tags, mealie_complete_off
):
    """Kein JSON-LD-Weg: auch `to_jsonld(recipe)` verliert in Mealie `totalTime`, und
    dieselbe Nachlieferung trägt sie nach. Hier mit eingeschalteter, aber unauffälliger
    Namensstufe, weil sie auf diesem Weg weiterhin läuft."""
    monkeypatch.setattr(app_module.naming, "make_name", lambda *args: None)
    recipe = Recipe(
        name="Pfannkuchen", recipeIngredient=["Mehl"], recipeInstructions=["Backen"], totalTime="PT30M"
    )
    monkeypatch.setattr(app_module.mealie_client, "import_url", lambda url: None)
    scraped = SourceResult(recipe=recipe, text=None, title=None, stage="jsonld")
    monkeypatch.setattr(app_module.site, "fetch", lambda url: scraped)
    _mealie_creates(monkeypatch, "pfannkuchen")

    asyncio.run(app_module._process_import("https://example.com/pfannkuchen"))

    assert mealie_complete_off[0][0] == "pfannkuchen"
    assert mealie_complete_off[0][1]["totalTime"] == "PT30M"


# --- Claude-Links --------------------------------------------------------------------


class _FakeRequest:
    def __init__(self, body: dict):
        self._body = body

    async def json(self):
        return self._body


CLAUDE_URL = "https://claude.ai/public/artifacts/1723a618-5e15-412d-9daa-76cd7a2a0a00"


def test_claude_link_is_accepted_and_answered_with_the_way_in(monkeypatch, isolated_store, notes):
    """Angenommen mit 202, weil eine 400 niemand sähe: der Kurzbefehl wertet die Antwort
    nicht aus. Danach kein Abruf, weder bei Claude noch bei Mealie (no_upstream verbietet
    beides), und genau eine Meldung mit dem Ausweg."""
    monkeypatch.setattr(app_module.store, "recent_count", lambda seconds: 0)
    tasks = BackgroundTasks()

    result = asyncio.run(app_module.import_recipe(_FakeRequest({"url": CLAUDE_URL}), tasks))
    assert result == {"status": "accepted"}

    asyncio.run(app_module._process_import(CLAUDE_URL))

    h = app_module.url_hash(CLAUDE_URL)
    assert isolated_store.find(h)["status"] == "failed"
    assert notes == [("Import fehlgeschlagen", app_module.CLAUDE_LINK_MESSAGE, None)]
    assert "Kopieren" in app_module.CLAUDE_LINK_MESSAGE
    assert "JSON-Datei" in app_module.CLAUDE_LINK_MESSAGE


# --- mealie_client.complete ----------------------------------------------------------


class _Resp:
    def __init__(self, status_code: int, text: str = ""):
        self.status_code = status_code
        self.text = text


@pytest.fixture
def real_complete(monkeypatch):
    monkeypatch.setattr(mealie_client, "complete", REAL_COMPLETE)
    sent: list[dict] = []

    def patch(url, headers=None, json=None, timeout=None):
        sent.append({"url": url, "json": json})
        return _Resp(200)

    monkeypatch.setattr(mealie_client.requests, "patch", patch)
    return sent


def test_complete_writes_times_as_german_text_and_the_notes(real_complete):
    assert mealie_client.complete("ragu", RAGU) is True

    body = real_complete[0]["json"]
    assert real_complete[0]["url"].endswith("/api/recipes/ragu")
    assert body["prepTime"] == "20 Minuten"
    assert body["performTime"] == "1 Stunde 10 Minuten"
    assert body["totalTime"] == "1 Stunde 30 Minuten"
    assert body["notes"] == [{"title": mealie_client.NOTE_TITLE, "text": RAGU["recipeNotes"].strip()}]
    assert set(body) == {"prepTime", "performTime", "totalTime", "notes"}


def test_complete_sends_nothing_when_there_is_nothing_to_add(real_complete):
    assert mealie_client.complete("x", {"name": "Ohne Zeiten", "totalTime": "Pkaputt"}) is False
    assert real_complete == []


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("PT20M", "20 Minuten"),
        ("PT1M", "1 Minute"),
        ("PT1H10M", "1 Stunde 10 Minuten"),
        ("PT70M", "1 Stunde 10 Minuten"),
        ("PT2H", "2 Stunden"),
        ("P1DT2H", "1 Tag 2 Stunden"),
        ("pt15m", "15 Minuten"),
        ("PT45S", None),
        ("Pkaputt", None),
        ("20 Minuten", "20 Minuten"),
        ("", None),
        (None, None),
        (30, None),
    ],
)
def test_duration_text(value, expected):
    assert mealie_client.duration_text(value) == expected


@pytest.mark.parametrize("failure", ["status", "unreachable"])
def test_failing_complete_never_fails_the_import(monkeypatch, failure):
    monkeypatch.setattr(mealie_client, "complete", REAL_COMPLETE)

    def patch(url, headers=None, json=None, timeout=None):
        if failure == "unreachable":
            raise mealie_client.requests.ConnectionError("Connection refused")
        return _Resp(500, "kaputt")

    monkeypatch.setattr(mealie_client.requests, "patch", patch)

    assert mealie_client.complete("ragu", RAGU) is False


def test_failing_complete_leaves_the_import_done(monkeypatch, isolated_store, notes, payload_dir, tags):
    monkeypatch.setattr(mealie_client, "complete", REAL_COMPLETE)
    def timeout(*args, **kwargs):
        raise mealie_client.requests.Timeout()

    monkeypatch.setattr(mealie_client.requests, "patch", timeout)
    _mealie_creates(monkeypatch)
    uploads = _upload()

    asyncio.run(app_module._process_file(uploads))

    assert isolated_store.find(app_module.document.content_hash(uploads))["status"] == "done"
    assert notes[-1][0] == "Rezept angelegt"
