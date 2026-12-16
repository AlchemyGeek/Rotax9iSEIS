# Spec 18 — Records servers (what EIS expects of a maintenance-records MCP server)

**Status:** v0.2 — after MX's review (Dec 16 2026): OAuth only; owner-only access explicit (administrators' broader access not inherited); MX's actual record types named and no others invented; equipment versions are current, not a dated history; bounded pagination everywhere; records keep their dates, missing hours and attachment names. v0.1 — first numbered revision (Dec 14 2026); supersedes the companion page `mx-records-server.md`. Owned behaviour: what the Investigations guide (Spec 16 D21, §4.6) assumes of a records server present beside EIS in Claude Desktop. EIS never calls such a server; the owner's Claude does. SlingologyMX is the first; any application that follows this page works the same.

## Revision history

| Rev | Change |
|---|---|
| 0.2 | **MX's review applied** (Lovable/MX, relayed by the owner, Dec 16 2026). §1: OAuth only — no personal-token fallback (MX's import keys stay separate); MX's OAuth authorization server is to be enabled, the connection request preserved through sign-in and the disclaimer; owner-only access is an explicit check in the server, not inherited from the app's permissions (administrators see more in the app and must not through this connector). §2: `record_types` returns what MX stores — maintenance (inspections and oil changes are maintenance records), directives, compliance events, equipment with current software versions, oil analyses, counters, reminders, commitments, transactions, reserves — and the server invents no type it lacks (no flight, fuel-consumption, squawk, weight-and-balance or document-library type). Equipment holds the *current* software version only: dated evidence of what was installed comes from maintenance records, and Claude must not present today's version as proof for a past flight (§3). Every list, search and timeline is paginated with a bound; records keep their actual dates, hours may be missing, attachment names are returned and attachments are never downloaded. |
| 0.1 | **First numbered revision** (owner, Dec 14 2026). The self-describing shape: `aircraft_list`, `record_types`, `records_list`, `record_get`, `records_search`, `timeline`, `guide`; read-only; the signed-in owner only; ISO dates and hours at the time; errors in plain words. Carried over from `mx-records-server.md` v0.2 (same day), which now only points here. A Lovable prompt for the first implementation is in the project (`claude/mx-mcp-server-lovable-prompt.md`). |

## 0. Scope

What a records server must offer for EIS's guide to use it without the owner explaining it; what it need not do. Not an EIS component: no EIS code reads this page's tools. The acceptance for the EIS side is Spec 16 acceptance 27 (a stub server shaped like this page).

## 1. Principles

- **Read-only.** Claude reads records; it never creates, edits or deletes them through this server.
- **The owner's own account, OAuth only.** Claude Desktop connects through the application's OAuth
  authorization server (sign-in, then the application's disclaimer, with the connection request preserved
  through both); there is no token fallback, and any import keys the application has stay separate. The
  server exposes the signed-in owner's aircraft only — an explicit check in the server, not the application's
  permission model: a user who is an administrator in the application sees no more through this connector
  than any owner.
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
| `record_types` | `aircraft_id` | every type of record the application holds — for MX: maintenance, directives, compliance events, equipment (current software version), oil analyses, counters, reminders, commitments, transactions, reserves — each with `type` (stable key), `label`, `description`, `fields` (name, type, description), `count` |
| `records_list` | `aircraft_id`, `type`, `date_from?`, `date_to?`, `text?`, `limit?` (≤ 100), `offset?` | records of that type, newest first: `id`, `date` (ISO), `hours_airframe?`, `hours_engine?`, the type's fields; `total`, `next_offset` |
| `record_get` | `id` | the record in full, with the names of attachments |
| `records_search` | `aircraft_id`, `text`, `date_from?`, `date_to?`, `limit?` | matches across all types |
| `timeline` | `aircraft_id`, `date_from`, `date_to` | every record of every type in the range, newest first, `type` on each — the *what changed between these dates* call |
| `guide` | — | one short text: what the server is, read-only, the tools, the field conventions |

Every list — `records_list`, `records_search`, `timeline` — is paginated with a bound (`limit` ≤ 100, `offset`, `total`, `next_offset`); none returns everything. A record keeps its actual date; `hours_airframe` / `hours_engine` are absent when the application has none, never estimated; attachments are returned as names only and never downloaded. Errors in plain words.

## 3. What Claude will do with it

- *Before/after* a change: `timeline` or `records_search` ("SB-23", "governor") for the date, then EIS's
  slices split by that date.
- *What was installed when*: a dated **maintenance** record (software update, part replaced) — never the equipment record's current version, which says what is installed *now*.
- *Cite*: every fact used is written as *date · description (SlingologyMX record id)* into the notebook's
  *Scope* and *How this was done*, and one dated line into the aircraft's notes in EIS.

## 4. What the server need not do

No EIS-specific shapes, no flight ids, no engine data. No write tools. No prompts (EIS's own prompts cover
the investigation). A `guide`-style tool describing the fields is welcome but not required; the table above
is what EIS's guide assumes.
