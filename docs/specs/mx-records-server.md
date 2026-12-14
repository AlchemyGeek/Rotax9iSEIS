# What SlingologyEIS expects of a maintenance-records MCP server

**Status:** v0.2 — self-describing shape (`record_types`, `timeline`), Dec 14 2026; v0.1 written for the authors of SlingologyMX's MCP server (Dec 14 2026); owned by Spec 16 D21. Once the server exists this page moves to MX's repository and EIS keeps a pointer.
This is not an EIS component: EIS never calls such a server. The owner's Claude does, in Claude Desktop,
beside EIS. This page says what EIS's guide assumes a records server offers, so that an investigation can
use it without the owner explaining it each time.

## 1. Principles

- **Read-only.** Claude reads records; it never creates, edits or deletes them through this server.
- **The owner's own account.** The server authenticates as the owner (Desktop's OAuth or a token the owner
  pastes into the server's configuration); it exposes one owner's aircraft, or asks which when there are several.
- **Facts with dates and hours.** Every record carries an ISO date and, where known, the airframe or engine
  hours at the time. Those two fields are how Claude lines records up against flights.
- **Plain fields, no interpretation.** The server returns what the record says, in the owner's words; EIS's
  guide tells Claude how to use it.

## 2. Tools

EIS does not assume a fixed list of record types. The server **describes its own**, and Claude reads that
description each conversation.

| Tool | Arguments | Returns |
|---|---|---|
| `aircraft_list` | — | the owner's aircraft: `id`, `registration`, `make_model`, `engine_model`, `engine_serial`, `hours_airframe`, `hours_engine` (latest known) |
| `record_types` | `aircraft_id` | every type of record held: `type` (stable key), `label`, `description`, `fields` (name, type, description), `count` — maintenance entries, inspections, bulletins and directives, equipment with serials and firmware, squawks, oil changes and analyses, consumption logs, documents on file, whatever the application stores |
| `records_list` | `aircraft_id`, `type`, `date_from?`, `date_to?`, `text?`, `limit?` (≤ 100), `offset?` | records of that type, newest first: `id`, `date` (ISO), `hours_airframe?`, `hours_engine?`, the type's fields; `total`, `next_offset` |
| `record_get` | `id` | the record in full, with the names of attachments |
| `records_search` | `aircraft_id`, `text`, `date_from?`, `date_to?`, `limit?` | matches across all types |
| `timeline` | `aircraft_id`, `date_from`, `date_to` | every record of every type in the range, newest first, `type` on each — the *what changed between these dates* call |
| `guide` | — | one short text: what the server is, read-only, the tools, the field conventions |

Pagination as `limit`/`offset`; `total` on every list; errors in plain words.

## 3. What Claude will do with it

- *Before/after* a change: `timeline` or `records_search` ("SB-23", "governor") for the date, then EIS's
  slices split by that date.
- *What was installed when*: the equipment type's records for the firmware or part at the time of a flight.
- *Cite*: every fact used is written as *date · description (SlingologyMX record id)* into the notebook's
  *Scope* and *How this was done*, and one dated line into the aircraft's notes in EIS.

## 4. What the server need not do

No EIS-specific shapes, no flight ids, no engine data. No write tools. No prompts (EIS's own prompts cover
the investigation). A `guide`-style tool describing the fields is welcome but not required; the table above
is what EIS's guide assumes.
