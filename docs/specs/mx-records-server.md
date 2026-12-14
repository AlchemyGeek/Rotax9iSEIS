# What SlingologyEIS expects of a maintenance-records MCP server

**Status:** v0.1 — written for the authors of SlingologyMX's MCP server (Dec 14 2026); owned by Spec 16 D21.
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

| Tool | Arguments | Returns |
|---|---|---|
| `aircraft_list` | — | the owner's aircraft: `id`, `registration`, `make_model`, `engine_model`, `engine_serial`, `hours_total` (as of the last record) |
| `records_list` | `aircraft_id`, `date_from?`, `date_to?`, `system?` (free text: *propeller*, *fuel*, *avionics* …), `text?` (search in description and reference), `limit?` (≤ 100), `offset?` | records, newest first: `id`, `date` (ISO), `hours_airframe?`, `hours_engine?`, `system?`, `kind?` (*inspection*, *repair*, *replacement*, *software*, *bulletin*, *adjustment*, *other*), `description`, `reference?` (SB/SI number, part number, work order), `performed_by?`, `attachments?` (names only); `total`, `next_offset` |
| `record_get` | `id` | the record in full, including any longer text and the names of attachments |
| `equipment_list` | `aircraft_id` | installed items: `item` (*propeller*, *prop controller*, *EFIS*, *ECU*, …), `make_model`, `serial?`, `firmware?`, `installed_date?`, `installed_hours?`, `last_record_id?` |
| `squawks_list` *(optional)* | `aircraft_id`, `open_only?` | the owner's open and closed squawks: `id`, `date`, `status`, `description`, `closed_by_record_id?` |

Pagination as `limit`/`offset`; `total` on every list. Errors in plain words (*no aircraft with that id*,
*not signed in*).

## 3. What Claude will do with it

- *Before/after* a change: `records_list` around the date or by `text` ("SB-23", "governor"), then EIS's
  slices split by that date.
- *What was installed when*: `equipment_list` for the firmware or part at the time of a flight.
- *Cite*: every fact used is written as *date · description (SlingologyMX record id)* into the notebook's
  *Scope* and *How this was done*, and one dated line into the aircraft's notes in EIS.

## 4. What the server need not do

No EIS-specific shapes, no flight ids, no engine data. No write tools. No prompts (EIS's own prompts cover
the investigation). A `guide`-style tool describing the fields is welcome but not required; the table above
is what EIS's guide assumes.
