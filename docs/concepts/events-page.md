# Events: every occurrence, across your flights

<div class="in-brief" markdown>
**In brief.** The **Events** page, between Flights and Trends, shows every occurrence of every Operators Manual limit and unexpected engine-computer alert across all your flights — one card per limit or alert, one point per occurrence, at the reading it reached, against engine hours, with the manual's figure drawn on the chart. It answers *where* each one happened and how often. It does not say whether anything is changing; that is [Trends](trends.md).
</div>

<figure class="screenshot" markdown>
![The Events page: cards grouped under WARNING, one point per occurrence against Tach time, the OM figure drawn as a line](../img/events-page.png){ .screenshot }
<figcaption>The Events page: one card per limit or alert, most severe first, each occurrence at its peak against engine hours.</figcaption>
</figure>

## What is on the page

Every **rule** that has happened at least once in the workspace gets a card. A rule is one limit at one level — so fuel pressure maximum has one card for readings between its two figures, at info, and would have a second for readings past the outer figure — or one engine-computer alert. A limit that has never been crossed is not listed.

The cards are grouped by severity, most severe first: **WARNING**, then **CAUTION**, then **info**, each group headed with how many rules it holds. Within a group, the rule that happened most often comes first. An engine-computer alert sits in the group of its own class on the panel — ENGINE ECU is a WARNING.

Each card's header gives the limit's name, its label as the Flight view shows it (*LIMIT*, or *INFO · normal range*; *CAS alert · WARNING* for an alert) and the counts in words — *106 occurrences on 58 of 61 flights · last 2026-11-04* — and, if you have a filter on it, the filter and how many occurrences it holds.

## Reading a card

- **A limit's card** is a chart. Each point is one occurrence: across, the engine hours (Tach time) when it started; up, the furthest the reading went — the highest for a maximum, the lowest for a minimum. The manual's figure is drawn as a labelled line; a limit with two figures has both. Every card shares the same engine-hours axis, so the cards line up one above the other.
- **An alert's card** is a strip of ticks on the same axis: an alert has no value, only a time.
- Under each card is the limit's help sentence — for a reading between two figures, the manual's own words about the outer figure.

Hover or tap a point for its date and time, the flight, the phase, how long it lasted and how far it went. **Click it** to open that flight at that event, as its *Chart* button on the Flight view would.

There is no average, reference band, trend line or verdict on this page. A cluster of points in one stretch of engine hours, or a rule that used to be rare and is now on every flight, is something to notice; whether the engine is *changing* is what Trends measures.

## Filters on this page

An occurrence a [filter](your-decisions.md) tolerates is drawn as a **ring** instead of a dot, and the filter's band edge is drawn as a further line. **Show filtered**, at the top right, hides them — it is on by default and remembered for the workspace. A card whose occurrences are all filtered stays listed, with one line saying so. Hiding them changes nothing else: the order of the cards stays the same, and the counts in the header still count every occurrence.

A flight you have excluded from your reference still shows its occurrences here: excluding a flight is a decision about what *usual* means, not about what happened on it.

## Ways in

- **Events** in the top bar.
- **All occurrences →** at the end of an event row's actions on the Flight view opens the page at that rule's card.
- **Every occurrence →** in the header of a limit or alert panel on Trends does the same.

<figure class="screenshot" markdown>
![The fuel-pressure card: rings for filtered occurrences between the two figures, the filter edge and the outer figure as lines](../img/events-card-filtered.png){ .screenshot }
<figcaption>A filtered rule: occurrences inside your filter drawn as rings, with your filter's edge and the manual's figures as lines.</figcaption>
</figure>

---

*Further reading: Spec 09 §12.5 and Spec 03 §5.11, in the [repository](../reference/further-reading.md).*
