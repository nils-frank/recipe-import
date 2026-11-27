"""Rezeptquelle fuer ein Rezept, das schon als schema.org-JSON-LD vorliegt, siehe
openspec/changes/add-jsonld-recipe-import.

Zwei Wege fuehren hierher: eine hochgeladene Datei (`document.py`), auch kopierter Text
aus einem Claude-Artefakt, den der Kurzbefehl als Datei schickt, und eine URL, deren
Antwort JSON ist (`site.py`). Beide werden nach denselben Regeln gelesen und bekommen
dieselben Meldungen.

Anders als die uebrigen Quellen gibt dieses Modul neben dem `Recipe` den gefundenen
Knoten selbst zurueck (`SourceResult.jsonld`). Mealie bekommt diesen Knoten, nicht
`to_jsonld(recipe)`: so bleiben die Namen der `HowToStep`-Schritte erhalten, die Mealie
als Kurztitel des Schritts uebernimmt. Das `Recipe` dient nur der Pruefung und der
Bildstufe.

Bewusst ohne Sprachmodell, auch wenn das JSON unvollstaendig ist: ein JSON-LD-Rezept hat
jemand geschrieben, und ein Modell, das die Luecken fuellt, wuerde raten. Die Meldung nennt
stattdessen, was fehlt.

Auch die Hilfen fuer JSON-LD innerhalb einer HTML-Seite liegen hier (`find_recipe_nodes`,
`instructions_of`, `list_of_str`, `text_of`), damit `HowToStep`, `HowToSection` und
`@graph` an genau einer Stelle ausgelegt werden.

Dieses Modul ruft weder Mealie noch das LLM auf. Es liest nur.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from pydantic import ValidationError

from schema import Recipe
from sources import SourceError, SourceResult

log = logging.getLogger(__name__)

SCHEMA_ORG = "https://schema.org"

# Ein einziger umschliessender Markdown-Codeblock, wie er beim Kopieren aus einem Chat
# entsteht: ```json ... ```. Mehr Nachsicht (Fliesstext um das JSON herum) waere Raten.
_FENCE_RE = re.compile(r"\A```[A-Za-z0-9_+-]*[ \t]*\r?\n(?P<body>.*)\r?\n```\Z", re.DOTALL)


class JsonRecipeError(SourceError):
    """Oberklasse der JSON-LD-Fehlschlaege. Der Text ist die Push-Meldung und geht
    wörtlich an den Menschen, wie bei `NoRecipeFoundError` (app._describe_source_error)."""


class InvalidJsonError(JsonRecipeError):
    """Kein lesbares JSON."""


class NoJsonRecipeError(JsonRecipeError):
    """Lesbares JSON, aber kein oder mehr als ein Knoten vom Typ `Recipe`."""


class IncompleteJsonRecipeError(JsonRecipeError):
    """Ein `Recipe`-Knoten, dem Name, Zutaten oder Schritte fehlen."""


# --- Auslegung von JSON-LD-Knoten, gemeinsam mit site.py ------------------------------


def _is_recipe(node: dict) -> bool:
    types = node.get("@type")
    if isinstance(types, str):
        types = [types]
    return isinstance(types, list) and "Recipe" in types


def find_recipe_nodes(node: Any) -> list[dict]:
    """Alle Knoten mit `@type` Recipe, auch innerhalb von `@graph`-Bloecken und Listen,
    in Dokumentreihenfolge. Innerhalb eines Rezeptknotens wird nicht weiter gesucht."""
    found: list[dict] = []
    if isinstance(node, dict):
        if _is_recipe(node):
            return [node]
        graph = node.get("@graph")
        if isinstance(graph, list):
            for child in graph:
                found.extend(find_recipe_nodes(child))
    elif isinstance(node, list):
        for child in node:
            found.extend(find_recipe_nodes(child))
    return found


def text_of(value) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return value.get("name") or value.get("text")
    return None


def list_of_str(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [s for s in (text_of(v) for v in value) if s]
    return []


def instructions_of(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [line.strip() for line in value.split("\n") if line.strip()]
    if isinstance(value, list):
        steps: list[str] = []
        for item in value:
            if isinstance(item, str):
                steps.append(item)
            elif isinstance(item, dict):
                if item.get("@type") == "HowToSection":
                    steps.extend(instructions_of(item.get("itemListElement")))
                else:
                    text = item.get("text") or item.get("name")
                    if text:
                        steps.append(text)
        return steps
    return []


def _iso_duration(value) -> str | None:
    return value if isinstance(value, str) and value.startswith("P") else None


def _yield_of(value) -> str | None:
    if isinstance(value, list):
        value = value[0] if value else None
    return str(value) if value else None


def recipe_fields(node: dict) -> dict:
    """Die Felder, aus denen `Recipe` gebaut wird. Ein Ort fuer beide Wege, damit eine
    eingebettete und eine hochgeladene JSON-LD-Angabe gleich gelesen werden."""
    def cleaned(items: list[str]) -> list[str]:
        return [s.strip() for s in items if s.strip()]

    return {
        "name": (text_of(node.get("name")) or "").strip(),
        "recipeIngredient": cleaned(list_of_str(node.get("recipeIngredient"))),
        "recipeInstructions": cleaned(instructions_of(node.get("recipeInstructions"))),
        "recipeYield": _yield_of(node.get("recipeYield")),
        "totalTime": _iso_duration(node.get("totalTime")),
        "description": text_of(node.get("description")),
        "recipeCategory": list_of_str(node.get("recipeCategory")),
    }


# --- JSON als ganzes Dokument --------------------------------------------------------


def _decode(data: bytes | str) -> str:
    if isinstance(data, bytes):
        try:
            # utf-8-sig entfernt eine Byte-Order-Mark, wie sie manche Editoren schreiben.
            data = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise InvalidJsonError("Das JSON ließ sich nicht lesen: es ist nicht UTF-8-kodiert.") from exc
    text = data.lstrip("﻿").strip()
    match = _FENCE_RE.match(text)
    if match:
        text = match.group("body").strip()
    return text


def looks_like_json(data: bytes | str) -> bool:
    """True, wenn `data` ein JSON-Objekt oder eine JSON-Liste ist. Entscheidet allein am
    Inhalt, weil kopierter Text als `text/plain` und mit beliebigem Namen ankommt."""
    try:
        text = _decode(data)
    except InvalidJsonError:
        return False
    if not text.startswith(("{", "[")):
        return False
    try:
        return isinstance(json.loads(text), dict | list)
    except ValueError:
        return False


def _missing(fields: dict) -> list[str]:
    missing = []
    if not fields["name"]:
        missing.append("der Name (name)")
    if not fields["recipeIngredient"]:
        missing.append("die Zutaten (recipeIngredient)")
    if not fields["recipeInstructions"]:
        missing.append("die Zubereitungsschritte (recipeInstructions)")
    return missing


def _join(parts: list[str]) -> str:
    if len(parts) == 1:
        return parts[0]
    return ", ".join(parts[:-1]) + " und " + parts[-1]


def read(data: bytes | str, source_url: str | None = None) -> SourceResult:
    """Liest ein JSON-LD-Dokument mit genau einem Rezept.

    `source_url` ist die geteilte Adresse, wenn das JSON von einer URL kam; sie landet als
    `url` im Knoten, sofern er selbst keine nennt, und damit als Quelle in Mealie."""
    text = _decode(data)
    try:
        document = json.loads(text)
    except ValueError as exc:
        position = ""
        if isinstance(exc, json.JSONDecodeError):
            position = f" (Zeile {exc.lineno}, Spalte {exc.colno})"
        raise InvalidJsonError(f"Das JSON ließ sich nicht lesen{position}.") from exc

    nodes = find_recipe_nodes(document)
    if not nodes:
        raise NoJsonRecipeError('Im JSON steht kein Rezept nach schema.org ("@type": "Recipe").')
    if len(nodes) > 1:
        raise NoJsonRecipeError(
            f"Im JSON stehen {len(nodes)} Rezepte. Bitte eins nach dem anderen teilen."
        )

    node = dict(nodes[0])
    node.setdefault("@context", SCHEMA_ORG)
    if source_url and not isinstance(node.get("url"), str):
        node["url"] = source_url

    fields = recipe_fields(node)
    missing = _missing(fields)
    if missing:
        # "der Name" allein ist Einzahl, jede andere Kombination Mehrzahl.
        verb = "fehlt" if missing == ["der Name (name)"] else "fehlen"
        raise IncompleteJsonRecipeError(f"Im JSON-Rezept {verb} {_join(missing)}.")

    url = node.get("url") if isinstance(node.get("url"), str) else None
    try:
        recipe = Recipe(**fields, url=url)
    except ValidationError as exc:
        # Nach _missing() nicht mehr zu erwarten; falls doch, nennt die Meldung den Grund
        # statt ihn zu verschlucken.
        reason = exc.errors()[0]["msg"]
        raise IncompleteJsonRecipeError(f"Das JSON-Rezept ist unvollständig: {reason}") from exc

    log.info(
        "jsonld: Rezept %r gelesen (%d Zutaten, %d Schritte)",
        recipe.name, len(recipe.recipeIngredient), len(recipe.recipeInstructions),
    )
    return SourceResult(recipe=recipe, text=None, title=recipe.name, stage="json", jsonld=node)
