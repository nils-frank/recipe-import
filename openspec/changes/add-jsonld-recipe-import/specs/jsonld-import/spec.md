# Spec Delta

## Purpose

Imports a recipe that already exists as schema.org JSON-LD, shared as a file, as text or
behind a URL, straight into Mealie without a model call and without losing fields.

## ADDED Requirements

### Requirement: JSON-LD upload is recognised by its content

The upload endpoint SHALL treat an uploaded file as JSON-LD when its declared type is
`application/json` or `application/ld+json`, when its name ends in `.json`, or when its
bytes, after an optional byte order mark, surrounding whitespace and one surrounding
Markdown code fence, parse as a JSON object or array. Detection SHALL happen before the
file is rejected as an unknown type.

#### Scenario: JSON file from the Files app

- **WHEN** the shortcut uploads `gemuese-linsen-ragu.json` with type `application/json`
- **THEN** the service reads it as JSON-LD and does not answer with an unsupported type

#### Scenario: Copied text arrives as plain text

- **WHEN** the shortcut uploads text copied from a Claude artifact, with type `text/plain`
  and no `.json` name
- **THEN** the service recognises the JSON by its content and imports the recipe

#### Scenario: JSON wrapped in a code fence

- **WHEN** the uploaded text is a JSON object enclosed in a Markdown code fence such as
  three backticks followed by `json`
- **THEN** the fence is ignored and the object inside is imported

### Requirement: Exactly one recipe per JSON-LD import

The service SHALL locate the node whose `@type` is or contains `Recipe`, at the top level,
in a top level array or inside `@graph`. One JSON-LD upload SHALL NOT be combined with
other files in the same request. A document with no such node, or with more than one,
SHALL fail the import with a message naming the reason.

#### Scenario: Recipe inside @graph

- **WHEN** the document is an object whose `@graph` holds a `WebPage` and a `Recipe`
- **THEN** the `Recipe` node is imported

#### Scenario: JSON without a recipe

- **WHEN** the document is valid JSON with no node of type `Recipe`
- **THEN** the import fails and the push says the JSON holds no schema.org recipe

#### Scenario: Several recipes in one document

- **WHEN** the document holds two `Recipe` nodes
- **THEN** the import fails and the push asks for one recipe at a time

#### Scenario: JSON mixed with a photo

- **WHEN** one request uploads a JSON file and a JPEG
- **THEN** the import fails and the push asks to share them separately

### Requirement: Incomplete JSON-LD fails with the missing part named

A `Recipe` node SHALL be imported only when it has a non-empty name, at least one
ingredient and at least one instruction step, with steps given as text, as `HowToStep`
objects or inside `HowToSection` objects. Otherwise the import SHALL fail with a message
that names the missing part. Invalid JSON SHALL fail with a message saying the JSON is not
readable. No language model SHALL be called for a JSON-LD import, also not when it fails.

#### Scenario: Recipe without ingredients

- **WHEN** the `Recipe` node has a name and steps but no `recipeIngredient`
- **THEN** the import fails, the push names the missing ingredients, and no LLM call is made

#### Scenario: Broken JSON

- **WHEN** the uploaded `.json` file is cut off in the middle
- **THEN** the import fails with a message that the JSON could not be read

### Requirement: The JSON-LD recipe reaches Mealie as written

The recipe in Mealie SHALL carry the node's name, description, yield, ingredients, steps
with their `HowToStep` names, `prepTime`, `cookTime`, `totalTime` and `recipeNotes`, each
time shown once, as a duration Mealie formats itself. `keywords` and `recipeCategory`
SHALL NOT create tags or categories. The name SHALL be the node's `name` unchanged; the
renaming stage SHALL NOT run for a JSON-LD import.

#### Scenario: Fields beyond the service's own model survive

- **WHEN** a JSON-LD recipe with `prepTime` `PT20M`, `cookTime` `PT70M`, `HowToStep`
  names and `recipeNotes` is imported
- **THEN** the recipe in Mealie shows 20 minutes as preparation time and 1 hour 10
  minutes as cooking time, each once, plus each step's name and the notes

#### Scenario: Keywords do not create tags

- **WHEN** a JSON-LD recipe with `keywords` "vegetarisch, Pasta" is imported
- **THEN** the recipe carries only the `auto-import` tag and, if a picture was generated,
  the generated-picture tag

#### Scenario: Name is kept

- **WHEN** a JSON-LD recipe named "Gemüse-Linsen-Ragù für Lasagne" is imported
- **THEN** the recipe in Mealie and the push carry exactly that name

### Requirement: A URL serving JSON-LD is read as JSON-LD

When the import of a web address falls through to the service's own fetch, a response
whose type is JSON or whose body parses as JSON SHALL be read under the same rules as an
uploaded JSON-LD document instead of going to text extraction or a language model.

#### Scenario: Raw gist URL

- **WHEN** the shared URL returns a JSON-LD recipe with type `text/plain`
- **THEN** the recipe is imported from that JSON without an LLM call

### Requirement: Claude links are answered with the way in

A shared web address on `claude.ai` or `claude.site` SHALL NOT be fetched. The import
SHALL end with exactly one push that says such links cannot be read and tells the person to
copy the JSON in the artifact and share the text, or to download the `.json` file and share
that file.

#### Scenario: Public artifact link

- **WHEN** the shortcut shares `https://claude.ai/public/artifacts/<id>`
- **THEN** no request goes to `claude.ai` or to Mealie, the import is recorded as failed,
  and the push explains copying the JSON or sharing the `.json` file

### Requirement: JSON-LD imports keep the import guarantees

A JSON-LD import SHALL follow the rules of every other upload: the same token, size and
rate limits, the same duplicate detection over the uploaded bytes, the same `auto-import`
tag and success push, and parking for a later attempt when Mealie is unreachable.

#### Scenario: Same JSON shared twice

- **WHEN** the same JSON text is shared a second time after a successful import
- **THEN** no second recipe is created and the push links the existing one

#### Scenario: Mealie down during a JSON import

- **WHEN** Mealie cannot be reached while a JSON-LD recipe is written
- **THEN** the import is parked with the uploaded bytes and retried later, as for a photo
