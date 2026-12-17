# Spec 18 — Records servers (what makes a maintenance-records MCP server work with EIS)

**Status:** v0.3 — vendor-neutral (owner, Dec 17 2026): the guide depends on capabilities, not tool names; this page lists the properties any records server should have, with the SlingologyMX shape as the reference implementation rather than the contract; acceptance 28 (a server with other tool names drives the same investigation). v0.2 — after MX's review (Dec 16 2026): OAuth only; owner-only access explicit (administrators' broader access not inherited); MX's actual record types named and no others invented; equipment versions are current, not a dated history; bounded pagination everywhere; records keep their dates, missing hours and attachment names. v0.1 — first numbered revision (Dec 14 2026); supersedes the companion page `mx-records-server.md`. Owned behaviour: what the Investigations guide (Spec 16 D21, §4.6) assumes of a records server present beside EIS in Claude Desktop. EIS never calls such a server; the owner's Claude does. SlingologyMX is the first; any application that follows this page works the same.

## Revision history

| Rev | Change |
|---|---|
| 0.3 | **Vendor-neutral** (owner, Dec 17 2026). Reframed: §1 the properties that make *any* records server usable by EIS's guide (read-only, the owner's own account, ISO dates, hours at the time where known, stable ids, bounded lists, a self-description when possible, current values marked as current); §2 the SlingologyMX tool shape as the **reference implementation**, not a requirement — the guide (Spec 16 v1.29) reads a server's tool descriptions and uses whatever lists by date range, fetches by id and searches text; §4 what a third-party server need not do. Spec 16 acceptance 28: a stub with different tool names (`list_entries`, `get_entry`, no type description) drives the same *Before/after* run to the same notebook. |
| 0.2 | **MX's review applied** (Lovable/MX, relayed by the owner, Dec 16 2026). §1: OAuth only — no personal-token fallback (MX's import keys stay separate); MX's OAuth authorization server is to be enabled, the connection request preserved through sign-in and the disclaimer; owner-only access is an explicit check in the server, not inherited from the app's permissions (administrators see more in the app and must not through this connector). §2: `record_types` returns what MX stores — maintenance (inspections and oil changes are maintenance records), directives, compliance events, equipment with current software versions, oil analyses, counters, reminders, commitments, transactions, reserves — and the server invents no type it lacks (no flight, fuel-consumption, squawk, weight-and-balance or document-library type). Equipment holds the *current* software version only: dated evidence of what was installed comes from maintenance records, and Claude must not present today's version as proof for a past flight (§3). Every list, search and timeline is paginated with a bound; records keep their actual dates, hours may be missing, attachment names are returned and attachments are never downloaded. |
| 0.1 | **First numbered revision** (owner, Dec 14 2026). The self-describing shape: `aircraft_list`, `record_types`, `records_list`, `record_get`, `records_search`, `timeline`, `guide`; read-only; the signed-in owner only; ISO dates and hours at the time; errors in plain words. Carried over from `mx-records-server.md` v0.2 (same day), which now only points here. A Lovable prompt for the first implementation is in the project (`claude/mx-mcp-server-lovable-prompt.md`). |

## 0. Scope

What makes a records server — any maintenance, logbook, work-order or equipment application that ships an MCP server — usable by EIS's guide without the owner explaining it; what it need not do. §1 is the requirement; §2 is the shape SlingologyMX implements, which other servers may follow but need not: the guide does not depend on tool names. Not an EIS component: no EIS code reads this page's tools. The acceptance for the EIS side is Spec 16 acceptance 27 (a stub server shaped like this page).

## 1. Properties (what the guide relies on)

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
- **Stable ids.** Every record has an id that does not change, so a notebook's citation and a notes line
  can be followed back.
- **Capabilities, not names.** The guide looks for tools that list records by date range, fetch one by id,
  search text and, when offered, describe the record types — by reading the tool descriptions. Any names
  work; clear descriptions matter more than the names.

## 2. The reference shape (SlingologyMX)

This is the shape SlingologyMX implements. A third-party server may use other names and omit `record_types`; the properties in §1 are what count.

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

## 4. What a third-party server need not do

Nothing EIS-specific: no flight ids, no engine data, no EIS tool names. No write tools. No prompts (EIS's own prompts cover the investigation). A description of its record types and a `guide`-style tool are welcome and make Claude's first call surer, but §1's properties are the only requirement.
