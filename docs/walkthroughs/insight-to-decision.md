# From an insight to a decision

*Ten minutes. This follows one real case: the idle RPM dipping under the manual's 1,800 rpm minimum while taxiing, on almost half the flights, because of how this aircraft's idle is set — and what to do about it so it stops burying everything else.*

## 1. Notice the pattern

On the Flights page, many flights carry a *LIMIT* badge. Open one — here the long flight of 23 July — and the first insight reads:

> ⚠ [CAUTION] Idle RPM minimum: 5 events, worst 1730.0 rpm (min 1800.0 rpm), 5 min 32 s past the limit.

<figure class="screenshot" markdown>
![The insights column with the idle RPM limit insight on top](../img/decision-insights.png){ .screenshot }
<figcaption>The insights column: idle RPM below the minimum five times, all of them while taxiing.</figcaption>
</figure>

The Events table says where: every one of the five is in *TAXI*. The manual's idle minimum only counts once the engine is running (above 1,000 rpm), has reached idle on this flight, and stays under 1,800 rpm for 30 s — so these are real, sustained dips, not the engine settling after start.

A limit crossed once is worth a look. A limit crossed on 28 of 63 flights, always on the ground and by about the same margin, is a characteristic of this aircraft, and the question becomes: *do I understand it, and do I accept it?* In this case the idle is set a little low, the mechanic knows, and it will be adjusted at the next annual. That is a reason — and the app wants the reason written down.

!!! note "Why not fuel pressure?"
    Earlier versions of this walkthrough used fuel pressure between 46 and 51 psi. Since 1.2.0 the app reads both figures the manual gives for fuel pressure, and a reading between them is already shown at **info**, with both figures and the manual's words, not as an exceedance ([Operators Manual limits and events](../concepts/limits-and-events.md)). A filter is for an event past a limit that you understand — like this one.

## 2. Open the filter editor

Click **Filter this limit…** on the insight (or on an event's row in the Events table). The editor opens in place and starts by telling you what it knows:

> *On the 28 of your flights that went past this limit, it typically went 51.4 rpm past, at most 110.0 rpm.*

<figure class="screenshot" markdown>
![The filter editor with its three conditions, the note and the preview](../img/filter-editor.png){ .screenshot }
<figcaption>The filter editor: magnitude, duration, phases, the reason, and the preview.</figcaption>
</figure>

## 3. Choose what to tolerate

Three conditions, any one of which tolerates an event:

- **A little past the limit is fine, up to** — the app suggests the worst you have seen, 110 rpm, which with the 1,800 rpm minimum means readings down to 1,690 rpm. Set it to what you actually accept.
- **Brief events are fine, lasting up to** — leave unticked; these dips last minutes, not seconds.
- **Events in these phases are fine** — you could tick *TAXI*, since that is where every event is. The magnitude is the better choice here: with a phase, a dip to 1,400 rpm while taxiing would be tolerated too, and that is exactly the change you would want to see.

Write the reason in **Why is this fine on your aircraft?** It appears in the Journal and in any export you share. (For a *WARNING* limit the reason is required; for a *CAUTION*, like this one, it is still worth writing.)

## 4. Preview, then apply

Click **Preview**. The app counts the effect across the whole workspace before anything changes:

> *This would hide 47 events on 28 of 63 flights; no flight would show a breach.*

That last part is the check that the band is wide enough for the pattern you know, and no wider. Then **Apply to all flights** — and note the caption at the top of the editor: *All flights in this workspace — this limit*. A filter is a statement about your aircraft, not about one flight.

## 5. What changes

On every Flight view, those idle events collapse into one line — *5 Idle RPM minimum events within your filter: up to −110 rpm* — expandable if you want them. The insight drops to **INFO** and says the events are within your filter; the *LIMIT* badges those flights carried only for this reason disappear from the Flights page, and the insights that remain are the ones that are new.

<figure class="screenshot" markdown>
![The same insight after the filter: INFO, within your filter](../img/insight-after-filter.png){ .screenshot }
<figcaption>The same flight afterwards: the idle events are within your filter, labelled INFO.</figcaption>
</figure>

<figure class="screenshot" markdown>
![The Events table after the filter: the idle events collapsed into one line](../img/events-after-filter.png){ .screenshot }
<figcaption>The Events table: tolerated events collapse into one line; the fuel-pressure readings below it are info in their own right.</figcaption>
</figure>

What does **not** change: the Operators Manual limit still reads 1,800 rpm, the events are still detected and still appear on the Trends page's *Limit: rpm idle min* panel (now marked *filtered*), and the app has frozen a reference of your twenty most recent flights with this event.

## 6. What the app keeps watching

Open the **Journal**. The filter is listed on one line under *Limit filters*, with what it hides now — *47 events · 28 flights* — and opens to the band, the scope and your reason.

<figure class="screenshot" markdown>
![The Journal with the idle RPM filter expanded](../img/decision-journal.png){ .screenshot }
<figcaption>The Journal: the filter, what it is hiding, and why.</figcaption>
</figure>

**Manage limit filters →** (or *Open in limit filters*) shows its card with its status — *Stable* to begin with. From now on every new flight is compared with the frozen reference. If the idle starts dipping 200 rpm low instead of 50, or the dips become more frequent, the status changes to **Drifting**; an event the band does not cover shows as a **Breach**; after 50 engine hours it asks for a **Review**. Each of these is counted on the Journal badge in the top bar and announced in a banner on the Flights page, so a filter never becomes a blind spot. When the idle is adjusted at the annual, the card is also where you will see the events stop — and where you delete the filter.

<figure class="screenshot" markdown>
![The filter's card under Manage limit filters: its status, its two charts and its reference](../img/decision-filter-card.png){ .screenshot }
<figcaption>Journal → Manage limit filters: status, how far past the limit each flight went, time past the limit, and the frozen reference.</figcaption>
</figure>

The left chart is measured in how far past the limit each flight went; its right-hand axis gives the same points as the reading itself (*1,780 rpm*), and hovering a point on the right chart gives the time past the limit in seconds.

## The other decisions

The same shape — see the effect, state the scope, record it in the Journal — applies to the rest:

- **Edit trigger** on an insight, or **Edit rules…** on any topic card, opens the rule editor beside the card. Change how many flights a comparison needs or how strong a trend must be; a live preview counts how many flights would gain or lose an insight; *Apply to all flights*.
- **Exclude this flight from reference** on an insight, or the flight's header: give a reason and the flight stops shaping what others are compared against. *This flight only.*
- **Enable/disable** a topic in the rule editor: the card stays on every flight, collapsed, with *Enable*.

All of them are explained on [Your decisions](../concepts/your-decisions.md). **Next:** [Export and import](export-import.md).
