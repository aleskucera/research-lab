# Findings

A finding is something we believe and that the paper will be about. Experiments have shown it well enough that we can build on it. Each finding is one statement of at most 40 words, which is also the title of its page. With it go a level, where it holds, the experiments it rests on, what could overturn it, what it builds on, its kind (positive or negative) and its role for the paper (claim, limit or background).

The list, `/findings/index.md`, groups the findings by their role for the paper. Statements that were taken back are folded. The earlier belief pages are folded under them and kept as they were. Each experiment page shows "Findings that rest on this".

## The levels

A level says how firmly the experiments show a statement. Each level has a mark.

- **Established** (filled circle): repeated across training runs or tracks, and nothing on record goes against it.
- **Supported** (half-filled circle): measured, but only under one condition or with an objection still open.
- **Tentative** (dashed circle): one run, or a reading that has not been tested.
- **Withdrawn** (slashed circle): a statement that was taken back. This includes narrowed and overtaken statements.

## Who confirms

Anyone may suggest a level, but only the owner confirms it. An agent, a Hand or the Archmage can suggest any level and writes who suggested it and when in `suggested:`. The owner confirms it with the button "Confirm the level" on the finding's page. The click must be the owner's own and uses the page's one-time token. The Lab keeps the confirmation in `findings.json`, beside `lines.json`, with the date and a fingerprint of the statement and the level.

Changing the statement or the level afterwards drops the confirmation. The page then says "changed since the owner confirmed it". The level "established" shows as settled only after the owner confirms it. Until then it reads "Established (suggested)".

## Withdrawn rather than edited

When a statement turns out to be wrong, it is taken back, not rewritten into a new claim. Set `status: withdrawn` (or `narrowed` or `overtaken`). Add `withdrawn:` with the date, and `withdrawn by:` with one line on what took it back. Keep the statement as it was, and write the sections "Where it was stated" and "Why it was taken back". The finding that replaces it names it in `takes back:`.

Correcting a number, adding an objection or narrowing where the statement holds counts as an edit. Changing what the statement claims means withdrawing it and writing a new finding.

## The file

A finding lives in `pages/findings/<slug>.md`. The slug is a short readable id, such as `direction-beats-sampling`, and never a number. The number shown on the page comes from the finding's place in `pages/findings/order.md`. That file holds a fenced block marked `order`, with lines `group: <name>` and one slug per line. It also holds the shared list "Words used on the finding pages", and each finding page shows the words from that list that it uses.

The finding block is a fenced block marked `finding`. Its fields:

- `short`: a short name for the panel and the path line.
- `level`: one of the levels above.
- `why`: one line giving the reason for the level.
- `suggested`: the date, then "by <who>".
- `kind`: positive or negative. A few words may follow.
- `paper`: claim, limit or background.
- `condition`: used when the claim holds only under a condition. It is shown next to the role and also in the list.
- `builds on` and `limits`: slugs of other findings.
- `takes back`: slugs of withdrawn statements.
- `figure`: a path under `pages` to an existing figure of the main experiment, then `|` and a caption. Write `none` rather than a placeholder.

Each relation is written only once, on the finding that builds on, limits or takes back the other one. The Lab shows the other side as "built on by", "limited by" and "taken back by".

Four sections follow, in this order:

1. **Where it holds**: prose.
2. **What it rests on**: a fenced block marked `rests`, with one line per experiment: `<folder> | <one short line of what it showed>`.
3. **What could overturn it**: a fenced block marked `objections`. An open objection is written `open: <text> | by: <who raised it>`. An answered one is written `answered: <text> | by: <who> | answer: [where](link)`. Once a test has been proposed, `| experiment: <folder>` is added to the line.
4. **For the paper**: prose.

On the page, each open objection has the button "Have this test planned". It puts an open item in front of the Archmage, who writes a proposal with bars, as for any experiment. Nothing runs until the owner approves it. Once the proposal exists, add `| experiment: <folder>` to the objection. The row then shows that experiment's state.

## An example

Here is a whole finding file on an invented subject, `pages/findings/cabinet-full-rise.md`. It shows the form only.

````
# Proofing in the warm cabinet makes the loaves rise fully in the bakery.

```finding
short: Cabinet proofing
level: tentative
why: One batch in the cabinet only.
suggested: 2027-02-10 by the Archmage
kind: positive
paper: claim
condition: one kind of flour; one oven
builds on: dough-cools-on-bench
figure: none
```

## Where it holds

In the bakery, with the one kind of flour we use and our one oven. The cabinet has
been tried on a single batch.

## What it rests on

```rests
2027-02-09-cabinet | one batch proofed in the cabinet rose fully
2027-02-04-warm-proof | the same dough rose fully at 26 degrees
```

## What could overturn it

```objections
open: One batch may have been lucky; a week of batches could differ | by: a reviewer | experiment: 2027-02-16-cabinet-week
open: The cabinet may not hold its heat in winter | by: the owner
answered: The flour, not the warmth, could explain the rise | by: a reviewer | answer: [flour temperature](../experiments/2027-02-06-flour-temperature/index.md)
```

## For the paper

A claim of the bakery chapter: the cabinet is the change that keeps the dough warm
in the bakery. It is stated for one batch, one flour and one oven until the week of
batches is scored.
````

## What the check says

`lab/run.sh --check` warns about a finding without counting it as a problem in these cases:

- a required field is missing;
- the level, kind or role is unknown;
- an experiment folder or a finding slug does not exist;
- the finding names no experiment;
- the statement is over 40 words;
- the page has more than about 350 words of text;
- the finding is not named in `order.md`.
