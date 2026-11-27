# Proposal

## Why

A recipe that already exists as structured data, for example a schema.org `Recipe` that
Claude wrote into an artifact, cannot be imported today. Shared as a file, the shortcut
treats it as an image and the service rejects the type. Shared as text, the shortcut finds
`https://schema.org` inside the JSON and sends that address as the recipe URL. Shared as a
`claude.ai/public/artifacts/...` link, the service fetches an empty application shell and
answers "Auf der Seite war kein Rezept zu finden." The data is complete and needs no
model call, yet every path either fails or would send it through the LLM.

## What Changes

- The upload endpoint accepts a schema.org `Recipe` in JSON-LD, whether the shortcut sends
  it as a `.json` file or as copied text. It is recognised by its content, not only by its
  declared type, because text from the clipboard arrives as `text/plain`.
- A JSON-LD recipe goes to Mealie as written, with no LLM call and no renaming: step
  titles, preparation and cooking times, cuisine and keywords survive instead of being cut
  down to the fields the service's own model knows.
- A URL whose response is a JSON-LD recipe (a raw gist, a file on a web server) is read the
  same way instead of being handed to the text extraction.
- A `claude.ai` link is answered with a push that says how to get the recipe in: copy the
  JSON in the artifact and share the text, or download the `.json` file and share that.
  Measured on 2026-11-27: the artifact's content comes from
  `claude.ai/api/published_artifacts/<id>`, which sits behind a Cloudflare managed
  challenge. `curl` and a headless Chrome both get `403`, and even a visible Chrome got the
  challenge on its second request. Neither the service nor the shortcut's "Inhalte von URL
  abrufen" runs the challenge, so fetching the link is deliberately not attempted.
- Malformed or incomplete JSON fails with a message that names what is missing, instead of
  "kein Rezept gefunden".

Deliberately not part of this change: fetching `claude.ai` links in any form (headless
browser, cookies, the shortcut running JavaScript in Safari), and an LLM fallback for JSON
that is not a valid recipe.

## Capabilities

### New Capabilities

- `jsonld-import`: importing a recipe that arrives as schema.org JSON-LD - as an uploaded
  file, as shared text or behind a URL - how it is recognised, what is validated, which
  fields reach Mealie, and how a `claude.ai` link is answered.

### Modified Capabilities

None. The picture stage already decides on what Mealie holds after the import
(`recipe-image`, "Picture only for recipes that have none"), so a JSON-LD recipe that
brings its own `image` is covered without a requirement change.

## Impact

- `src/sources/`: a JSON-LD reader shared by the upload path and the site path; the
  existing JSON-LD helpers in `site.py` move there instead of being duplicated.
- `src/sources/document.py`: JSON recognised next to PDF and images.
- `src/sources/site.py`: a JSON response is read as JSON-LD before the text extraction.
- `src/classify.py` and `src/app.py`: a `claude.ai` kind with its own push text; the
  publish step sends the original JSON-LD to Mealie and checks Mealie for an image instead
  of assuming there is none.
- `DESIGN.md` §5, §6, §7 and §9; `README.md` endpoint and flow description.
- Homelab repository: `setup-kurzbefehl.md` gets a JSON branch ahead of the URL branch,
  "Text" and "Dateien" as input types, and the clipboard as the input when the shortcut is
  started without one. No new environment variable, no compose change; the image is
  rebuilt.
