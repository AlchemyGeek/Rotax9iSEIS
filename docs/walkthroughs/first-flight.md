# Reading your first flight

*Five minutes. Open any flight from the Flights page — a longer one with a proper cruise is the most informative.*

## The header: facts, not judgements

The top line is the date, duration, engine hours and the airport the log was named after. Beneath it, **Flight facts**: fuel burned, cruise miles per gallon, cruise fuel flow, and whether the lane check covered both lanes. These are logbook numbers for your planning. They are never compared with anything and never raise an alert, because wind, weight and the power you chose dominate them.

*Contributes to reference* means this flight is part of what the app considers normal for your engine.

<figure class="screenshot" markdown>
![The Flight view: header, insights on the left, timeline on the right](../img/flight-view-top.png){ .screenshot }
<figcaption>Header with flight facts, this flight's insights, and the timeline with its phases.</figcaption>
</figure>

## The left column: what needs your attention

**Insights** lists anything the app found worth saying about this flight. A *LIMIT* badge means an Operators Manual limit was crossed; the line under it says which, how far and for how long. An *INFO* badge on the same card means readings sat between the two figures the manual gives for one parameter — on this flight, fuel pressure above the 46 psi normal maximum but below the 51 psi outer figure — and says so with both figures and the manual's words. A *WATCH* badge means a reading was unusual for your engine, or a trend has become clear. If the column is empty, nothing was flagged — the flight was ordinary.

Each insight offers the next step: *View evidence* jumps the chart to the moment; *Filter this limit…* and *Edit trigger* are decisions, covered in [the next walkthrough](insight-to-decision.md).

## The timeline: the flight as the engine saw it

The chart plots a handful of channels — the **Overview** preset shows RPM, airspeed, oil temperature and EGT spread — each scaled to its own range so that shapes line up. Real values with units appear at the cursor. The coloured bands behind the traces are the **phases of flight**, and the caption below lists how long each lasted. Switch presets (*Cylinders*, *Thermal*, *Power*, *Fuel system*, *Electrical*) or add a channel to see something else; zoom with **−** and **+**. Across a whole flight each point on the chart summarises several seconds; zoom in to ten minutes or less and the chart redraws that stretch from every reading in the log, so the value at the cursor is the value the engine reported at that second.

<figure class="screenshot" markdown>
![The timeline with phase bands](../img/flight-timeline-phases.png){ .screenshot }
<figcaption>Phases as coloured bands; durations in the caption.</figcaption>
</figure>

## The Events table: limits and alerts

Below the chart, every Operators Manual event on this flight, and every unexpected engine-computer alert, as one row each: the time, the phase, which limit, how long, by how much, and the level — *LIMIT* past a limit, *INFO* between a limit's two figures. Click a row to read it in a sentence, with the limit's help. *Chart* jumps to the moment; *All occurrences →* opens the [Events page](../concepts/events-page.md) at that limit, with every time it has happened across your flights. A row is a fact about the flight; what to do about it is yours to decide.

Two marks on the chart go with a limit event. The **triangle** is where it *started* — the first reading past the limit, the row's *Time* — so the reading there is close to the limit itself. The value the row reports, *worst 49.3 psi*, is the furthest the reading went during the event, which on a long event can be minutes later; selecting the event draws a **dashed line** at that moment, labelled with the value. An engine-computer alert has no value, so it has no worst line.

<figure class="screenshot" markdown>
![An event selected on the chart: the triangle at its start, a dashed line at its worst reading](../img/flight-event-worst.png){ .screenshot }
<figcaption>Fuel pressure selected: the triangles mark where each reading above 46 psi started, the dashed line where it reached its highest, 49.3 psi — between the manual's two figures, so shown at info.</figcaption>
</figure>

<figure class="screenshot" markdown>
![The Events table](../img/flight-events-table.png){ .screenshot }
<figcaption>One takeoff-RPM event past the limit, and seven fuel-pressure readings between the manual's two figures, at info.</figcaption>
</figure>

## The Analysis section: one card per topic

Each topic the app watches has a card. Most are **collapsed to one line** — this flight's number, your usual, the manual's limit:

> *Oil temperature peak · Peak 206°F. Your average: 200°F ± 12°F (49 flights). OM limit: 248°F.*

Read across the line and you have the whole picture for that topic. A card expands only when it has something to add. The **?** on each card explains what the topic measures and what a change can point to.

<figure class="screenshot" markdown>
![Topic cards, collapsed and expanded](../img/flight-topic-cards.png){ .screenshot }
<figcaption>Cards with nothing to add stay on one line.</figcaption>
</figure>

## Two notes you will see early on

*Still building your reference — N more flights* means there is not yet enough history to compare against; the number is shown, the judgement is withheld.

*Not yet validated on this engine* appears on a 915iS or 912iS: the topic works, but no data from such an engine has yet confirmed it behaves sensibly there.

## Reading habit

One unusual flight is a note to yourself. The same thing unusual on several flights is a pattern, and the place to see patterns is **Trends**, which is what the concept pages [Your reference](../concepts/your-reference.md) and [Trends](../concepts/trends.md) are about.

**Next:** [From an insight to a decision](insight-to-decision.md).
