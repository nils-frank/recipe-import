# Tasks

## 1. Measure Mealie first

- [x] 1.1 Post the `Recipe` node of the artifact `gemuese-linsen-ragu.json` unchanged to
  the live Mealie's `POST /api/recipes/create/html-or-json`, read the created recipe back
  and record in design.md which of step names, `prepTime`, `cookTime`, `recipeCuisine`,
  `keywords` (as tags or not) and `image` survive; delete the test recipe afterwards and
  verify with a `GET` that it answers `404`
- [x] 1.2 Post the same node with an `image` URL that cannot be reached and verify the
  create still answers `201`; record the result next to 1.1
- [x] 1.3 Record whether Mealie's `create/url` imports a URL that serves the node as raw
  JSON, or gives up or creates a placeholder; this decides whether the site branch in 3.2
  is the normal path for such URLs or only the fallback

## 2. JSON-LD reader

- [x] 2.1 Add `src/sources/jsonld.py` with `looks_like_json`, `parse` and the three
  failure classes from design.md, moving `_find_recipe_node`, `_instructions_of`,
  `_list_of_str` and `_text_of` out of `site.py` (which then imports them); verify
  `tests/test_site.py` still passes unchanged
- [x] 2.2 Cover the reader with tests: top level node, array, `@graph`, `HowToSection`,
  code fence, byte order mark, no recipe, two recipes, missing name / ingredients / steps,
  broken JSON; verify each failure message names its reason (`pytest tests/test_jsonld.py`)
- [x] 2.3 Add the field `jsonld` to `SourceResult` with a default of `None` and verify the
  suite passes unchanged

## 3. Entry points

- [x] 3.1 Teach `document.read()` JSON by declared type, `.json` name or content sniffing
  for otherwise rejected types, rejecting JSON mixed with other files and more than one
  JSON file; verify with tests for `application/json`, `text/plain` without name, and
  JSON plus JPEG
- [x] 3.2 Make `site.fetch()` read a JSON response through the reader before
  `recipe-scrapers`; verify with a stubbed `text/plain` response carrying a node and with
  a broken JSON response that fails with the JSON wording instead of reaching trafilatura
- [x] 3.3 Add the `claude` kind to `classify()` and `ClaudeLinkError` in `_run_import`,
  with the push text from design.md; verify a test shares a `claude.ai/public/artifacts`
  link and sees `202`, no Mealie or HTTP call, a `failed` entry and that push

## 4. Publish path

- [x] 4.1 Add `mealie_client.complete(slug, node)`, one PATCH writing
  `prepTimeSeconds`, `performTimeSeconds` and `totalTimeSeconds` and `recipeNotes` as
  `notes`, never raising into the import; verify with tests for ISO durations (`PT20M`,
  `PT1H10M`, `PT70M`, `P1DT2H`), for a non-ISO value being left out, and for a failing
  PATCH leaving the import `done`
- [x] 4.2 In `_publish()`, when `jsonld` is set: no renaming, the original node to
  `create_from_jsonld`, `complete`, one `get_recipe` and the picture decision through
  `has_image`; on the `Recipe` path call `complete` with `to_jsonld(recipe)`; verify with
  tests that the node reaching the Mealie stub keeps step names, that `naming.make_name`
  is not called, that a recipe Mealie reports with an image gets no generated picture, and
  that keywords produce no extra tag
- [x] 4.3 Map the JSON failure classes in `_describe_source_error` verbatim and verify an
  upload of incomplete JSON fails with its message and makes no LLM call
- [x] 4.4 Verify through the existing queue tests' pattern that a JSON upload hitting an
  unreachable Mealie is parked with its bytes and finishes on retry, and that the same
  bytes twice give "Rezept schon vorhanden"

## 5. Documentation and shortcut

- [ ] 5.1 Update `DESIGN.md` §5 (JSON flow), §6 (`jsonld.py`, `document.py`, `classify`),
  §7 (the new messages) and §9 (shortcut branch), and `README.md`; verify no section still
  says uploads are only PDF and images
- [ ] 5.2 In the homelab repository, update `setup-kurzbefehl.md` with the Text input type,
  the clipboard fallback and the JSON branch ahead of the URL branch, as its own commit
  there

## 6. Verification

- [ ] 6.1 Run `pytest -q` and `ruff check .` and verify both pass
- [ ] 6.2 Run `openspec validate add-jsonld-recipe-import --strict` and verify it passes
- [x] 6.3 Run the changed code in a one-off container on the host against the live
  Mealie, with the push replaced and the picture stage off, upload the artifact's JSON as
  `text/plain`, and verify in the browser that the recipe shows its step names, each time
  once and the note; share the artifact link and verify the push text; delete the recipe
  afterwards

## Workflow follow-up

- Deploy through the homelab repository (image rebuild) and edit the shortcut on the
  device, then share the copied artifact JSON from the iPhone.
- Archive the change.
