# Design

## Context

See proposal.md for the motivation. What the code does today:

- `POST /import/file` hands uploads to `document.read()`, which knows PDF and three image
  types and raises `UnsupportedFileError` for anything else. Its type comes from the
  declared content type, falling back to the file name only for
  `application/octet-stream`.
- `POST /import` goes through `mealie_client.import_url()` first, then `site.fetch()`,
  which runs `recipe-scrapers`, then `extruct` JSON-LD inside HTML, then `trafilatura` text
  for the LLM. `site.py` already holds the JSON-LD helpers this change needs
  (`_find_recipe_node`, `_instructions_of`, `_list_of_str`, `_text_of`).
- Every path that holds a `Recipe` ends in `_publish()`, which renames it
  (`naming.make_name`), writes `to_jsonld(recipe)` through
  `create_from_jsonld()` (`POST /api/recipes/create/html-or-json`), and assumes the new
  recipe has no image. `to_jsonld` knows eight fields; step names, `prepTime`, `cookTime`,
  `recipeCuisine`, `keywords` and `image` are lost on the way.
- The shortcut (homelab `setup-kurzbefehl.md`) branches on "URLs aus Eingabe abrufen".
  JSON text contains `"@context": "https://schema.org"`, so it would take the URL branch
  and send `https://schema.org` to the webhook. A `.json` file falls into the image
  branch and is converted to JPEG.
- `mealie_client.set_tags()` replaces the recipe's tags with the given list.

## Goals / Non-Goals

**Goals:**

- One JSON-LD reader for both entry points, so a file and a URL are judged by the same
  rules and the same messages.
- The original node is what Mealie receives; the service's `Recipe` model only validates.

**Non-Goals:**

- A second JSON entry point or endpoint. Text goes through the existing upload endpoint.
- Accepting other recipe formats (Mealie export, Paprika, Cooklang).
- Changing the renaming or picture behaviour of the other three paths.

## Decisions

### Text from the shortcut is uploaded as a file, not posted as JSON

The shortcut sends copied JSON text to `POST /import/file` in the `files` field, after
"Namen festlegen" to `rezept.json`. Alternatives considered:

- Through the Home Assistant webhook like a URL: the `rest_command` payload is a template
  `'{"url": "{{ url }}"}'`; a whole JSON document inside it needs escaping that Jinja does
  not do reliably, and the manual fallback `input_text` is capped at 255 characters.
- A new `POST /import/json` endpoint: a second token check, a second size limit and a
  second rate limit entry for something the upload endpoint already does, including
  duplicate detection over bytes and parking with stored bytes.

Because a Shortcuts text variable in a form field may arrive as `text/plain` and named
`Text.txt` regardless of "Namen festlegen", detection also sniffs the content (spec,
"JSON-LD upload is recognised by its content"). Sniffing only runs for types the service
would otherwise reject, so a PDF or JPEG is never parsed as JSON.

### `sources/jsonld.py` owns parsing, `site.py` and `document.py` call it

A new module with two entry points: `parse(data: bytes | str) -> JsonLdRecipe` and
`looks_like_json(data: bytes) -> bool`. `JsonLdRecipe` carries the original node (`dict`)
and the validated `Recipe` built from it. The helpers move out of `site.py`, which keeps
using them for JSON-LD embedded in HTML, so there is one interpretation of `HowToStep`,
`HowToSection` and `@graph`.

`SourceResult` gets an additive field `jsonld: dict | None = None`, like `images` before
it; only the new reader fills it. `stage="json"`.

Failure classes are subclasses of `SourceError` with the push text in their message, the
same way `NoRecipeFoundError` carries its wording, and `_describe_source_error` passes
them through verbatim: `InvalidJsonError`, `NoJsonRecipeError`, `IncompleteJsonRecipeError`.
The texts are listed in DESIGN.md §7 as part of the change.

Fence stripping handles exactly one leading line that starts with three backticks and a
trailing line of three backticks. Anything more forgiving (prose around the JSON) is out
of scope; it would be guessing.

### What Mealie keeps, measured on 2026-11-27 (Mealie v3.31.0)

The artifact's node, posted unchanged to `create/html-or-json` and read back:

| Field | After create | After `PATCH /api/recipes/{slug}` |
|---|---|---|
| name, description, 26 ingredients, 8 steps | kept | - |
| `HowToStep` `name` | kept, as the step's `summary` | - |
| `recipeYield` "6 Portionen" | `recipeServings` 6.0 | - |
| `prepTime`, `cookTime`, `totalTime` (ISO, list or text) | dropped, all three `None` | `prepTimeSeconds`, `performTimeSeconds`, `totalTimeSeconds` set |
| `recipeNotes` | dropped | `notes` `[{title, text}]` set |
| `recipeCategory`, `keywords`, `recipeCuisine` | dropped | not attempted, see below |
| `image` pointing to an unreachable host | create still `201`, no image | - |

The same loss applies to the existing paths: `to_jsonld` sends `totalTime`, and no recipe
of the 42 in Mealie carries any time. `create/url` on a URL serving the raw node answered
`400` for both `.json` and `.txt`, so `import_url` returns `None` and such a URL always
reaches the site branch below.

### `_publish()` takes the JSON-LD path when `jsonld` is set

When the source result carries `jsonld`:

1. no `naming.make_name()` call;
2. `create_from_jsonld(node)` with `@context` and `@type` filled in if missing, and `url`
   left as the node has it;
3. `mealie_client.complete(slug, node)`: one PATCH with the times (ISO 8601 durations as
   `*TimeSeconds`) and the notes Mealie dropped. A failure is logged and leaves the import
   successful, like a missing tag. The text fields `prepTime` and so on were tried first:
   Mealie then showed "1 Stunde, 30 Minuten 1 Stunde 30 Minuten", its own reading followed
   by the text. With only the seconds it shows "1 Stunde, 30 Minuten", checked in the
   browser on 2026-11-27. A time that is not an ISO duration is left out;
4. `get_recipe(slug)` once, and the picture stage decides via `mealie_client.has_image()`
   as on the scraped path. This replaces the "recipe path has no image" shortcut, which
   would be wrong for a node with `image`.

Step 3 also runs on the `Recipe` path for `totalTime`, which fixes the loss measured
above for the LLM, scraper and embedded JSON-LD paths with the same function.

Categories and keywords are not written. Mealie holds no category at all and only the
service's own tags; writing them would create a new organizer for every word an author
chose ("Bolognese", "rote Linsen") and is a decision about how the household organises
Mealie, not about importing.

Alternative considered: converting through `Recipe` and `to_jsonld` like the other paths.
It is less code, but drops the step names that Mealie does keep from the node. Extending
`Recipe` instead would change the LLM's structured output schema, which is a separate
decision with its own cost.

Skipping the renaming stage: the stage exists to clean names that a scraper or a model
produced (author suffixes, portal names, a missing heading on a photo). A JSON-LD document
was written as a recipe by someone, and its name is the one they chose.

### A JSON response on the site path

`site._fetch_html` returns the response instead of its text. `fetch()` checks, before
`recipe-scrapers`, whether the content type is JSON or the body passes `looks_like_json`;
if so it returns the reader's result. Errors from the reader propagate, so a URL serving
broken JSON fails with the JSON wording instead of falling to `trafilatura`.

Mealie's own `import_url` still runs first for every site URL. For a raw JSON URL it
answers `400` (measured, see above), so this branch is the normal path for such URLs.

### Claude links are a kind of their own

`classify()` returns `"claude"` for hosts `claude.ai`, `*.claude.ai` and `claude.site`.
`/import` accepts it with `202` like any URL, because a `400` reaches nobody: the shortcut
does not read the answer and the URL goes through Home Assistant. `_run_import` raises
`ClaudeLinkError` for this kind before any network call, and the push carries:

`Claude-Links kann ich nicht abrufen. Im Artefakt auf Kopieren tippen und den Text teilen, oder die JSON-Datei laden und teilen.`

The entry ends `failed`, so sharing the copied text afterwards is a fresh import with its
own hash.

### Shortcut

In the homelab `setup-kurzbefehl.md`:

- Share sheet types: add **Text**. When the shortcut runs without input, it takes the
  clipboard ("Wenn keine Eingabe: Zwischenablage abrufen"), so "Kopieren" in Claude then
  starting the shortcut is enough.
- New first branch, before "URLs aus Eingabe abrufen": if the input as text begins with
  `{` or `[`, or the file extension is `json`, upload it as `rezept.json` to
  `/import/file`. Then the existing URL / PDF / image branches.

Whether "Namen festlegen" survives into the multipart filename is checked on the device
(task 5.2); the service does not depend on it.

## Risks / Trade-offs

- [A later Mealie keeps the times itself and the PATCH writes them again] → harmless, the
  PATCH writes the same durations; the measurement table records the version it was taken
  against.
- [A node's `image` URL points to a host Mealie cannot reach] → the picture stage asks
  Mealie's media file, so a failed download simply leads to a generated picture.
- [Plain text that happens to be a JSON array of strings is uploaded] → it fails with
  "no schema.org recipe", which is the right answer for it.
- [Sharing the copied text from an app that adds a trailing note or link] → the JSON no
  longer parses and the push says so; the person can share the file instead.

## Migration Plan

Code change and image rebuild in the homelab repository, plus the shortcut edit on the
device. No data migration, no new configuration. Rollback is the previous image; the
extra shortcut branch then produces the old "Diese Datei kann ich nicht lesen" push, which
is harmless.
