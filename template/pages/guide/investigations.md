# Investigations

An investigation is several experiments that lead to a conclusion. It has a short **name** ("The lean over long
plans") and a **main question**, one sentence with a question mark. The word "question" belongs to experiments: each
experiment's page keeps its own section "The question". In the code, in `lines.json`, in `line.py` and in the address
`/line/<id>` an investigation is still called a line.

## Its page

An investigation may have a page written by hand, `pages/investigations/<id>.md`, with `<id>` as `line.py list`
prints it. When the file exists, `/line/<id>` shows it, and the address of the file leads there too. Without it, the
Lab's generated page is shown as before. The page has a title (the investigation's name, as in `lines.json`), a line
`*Last revised <date>.*`, and these sections in this order:

1. **Main question**: the sentence, nothing else. The app shows it in large type under "Investigation · <name>".
2. **Short status**: the status in bold first, **Open.**, **Partly concluded.** or **Concluded.**, then at most 70
   words in plain sentences. The app heads the block "Short status" and adds how many experiments, the last scored and
   any not scored yet. Then a paragraph in italics: *Concluded when …*, what would count as an answer. (Until 1.12.2026
   this section was headed "The conclusion so far"; the check asks for the new heading.)
3. **Why we are looking into this**: at most 120 words and one figure. What we were doing when the problem came up,
   what we saw that was not right, and why it matters. The figure shows what we saw, drawn from data.
4. **What is going on**: at most 160 words and one or two figures. How the thing studied works, in a drawing, and
   what we now think goes wrong, kept apart from what is shown.
5. **How it went**: about 230 words, at most 280. A dated account, as a person would tell it: four to six dated
   entries in date order, each starting with its date in bold and a few words (**24.11. A drift, not a single
   push.**), then what we thought or tried, what we found, and where we were wrong and how that was found. Short
   paragraphs or a plain list, no table. It may also stand right after "Why we are looking into this".
6. **Narrowing down**: the map, a fenced block marked `map` (form below).
7. **What is missing, and how to close it**: a fenced block marked `checklist`, derived from the line *Concluded
   when …*, then a fenced block marked `options`, the ways forward (form below). The app shows each way forward
   under the item it aims at, so the section shows at a glance how far the investigation is and what would move it.
8. **Words used on this page**: as on an experiment page (`- **Term**: definition.`); folded, with pop-ups at the term.

The text between the title and the folds is about 750 words, at most 880, not counting the map and the captions; at
most 10 numbers in the running text (dates do not count); no formula, no bar labels, no file or code names. A figure
is included as on an experiment page: `<figure class="nb-fig" style="max-width:400px">`, a line `--8<-- "<path under
pages>"`, and a `<figcaption>` of at most 25 words that says what to look at. Figures are drawn by a script kept
beside the page (`investigations/fig_<id>.py`, SVGs under `investigations/fig/`), following [figures](figures.md); a
figure of an experiment may be included from its folder. The older section "Background" is no longer used: its content
goes into sections 3 and 4; the older sections "Still open" and "What next" are replaced by section 7 (a page still
written with them is shown as before), and so are the two sections "What is missing to conclude" and "What you can do
now" of the morning of 1.12.2026 (a page written with them is shown in the new layout); the check calls both outdated. Under the last section the app puts
the Lab's record of the investigation in one fold: its experiments with their states and audits, the open flags and
the discussions with the advisors.

## The end of the page: what is missing, and how to close it

The last section is for the owner to act on: what is not yet known, and under each missing piece what can be pressed
or opened to close it. No prose list of open points and no paragraph ending in "you decide".

**The checklist** says what the "Concluded when" line asks, item by item. One line per item, starting with
`done:` or `not yet:`, and after `|` a short note if needed; `accepted:` lines are limits accepted for now (a
reviewer's caveat that is a limit rather than a task, named by role), shown together in one smaller line after the
checklist. At most 30 words per line. When every item is done the status word is "Concluded", and the reverse.

**The options** are two to four ways forward. Each starts with `option: <title>` in everyday words; then one line
per field, a line indented by two spaces continuing the field: `recommended:` (one line of why, on exactly one
option), `do:` (one sentence on what we would do), `closes:` (the text of a checklist item, copied exactly, or
`none: …` when it widens the evidence), `cost:` (about how long, which machine, whether it needs training, from the
records of comparable runs; the part before the first semicolon is shown in the row, so put the gist first),
`if it works:` and `if not:` (one short line each), and `open:` (links to read before deciding). At most 30 words per
field. One option may be `kind: stop`, accepting the status as it is.

The app shows each option as a compact row under the item its `closes:` names: the title, the cost in a few words,
and on the right its action. The recommended one is marked and framed, and its button is filled. An option aimed at
an item already done stands under it with the lead-in "Firm it up:"; an item not yet done with no option aimed at it
says "Nothing aims at this yet." A click or a tap on a row (not on its button) opens the rest: what we would do, if it
works, if not, why it is recommended, the whole cost and the links.

The action is worked out by the app. An option without an experiment shows the owner's button **Have this
planned**: it puts an open item in front of the Archmage, who has a proposal with bars written as for any experiment;
the row then says when it was asked. Nothing is launched by the button. Once the proposal exists, its folder is added
to the option as `experiment: <folder>`, and the row shows that experiment's state with a link: proposal ready to
approve, running and when it ends, or scored.

While the investigation is only suggested, the section starts with one row holding the controls to confirm or decline
it, since nothing can be closed before that. Under the checklist, **Also waiting for you** is generated by the app
and shown only when something waits, one line each with its button: an experiment of the investigation that waits for
approval, experiments that ran before the owner saw their tests, open flags on its experiments (several in one line),
a run in progress, a result scored since the page was last revised. The options with `closes: none: …` follow, and
the stop option is the last line, "Or <its title>", with the button "Stop here" that closes the investigation (the
owner's click only, asked once more); opened, it shows its sentence and what stays open.

An example on an invented subject (the bakery below); both blocks stand in this order under the one heading
“What is missing, and how to close it”:

```checklist
done: We know why the bread is flat at home | the dough cools on the bench
done: A change keeps it warm at home | the oven with the light on
not yet: A change keeps it warm in the bakery | one batch with the cabinet only
accepted: one kind of flour; one oven
```

```options
option: Try the proofing cabinet for a week
recommended: It is the only change made for the bakery, and one batch looked right.
do: Proof every batch in the cabinet for a week and measure each loaf.
closes: A change keeps it warm in the bakery
cost: A week of normal baking; no new equipment.
if it works: Every loaf rises, and the cabinet stays.
if not: The cabinet is not enough; we try warmer water.
open: [The first batch](../experiments/2027-02-09-cabinet/index.md)

option: Keep the home fix and move on
kind: stop
do: Keep the home fix and bake as before in the bakery.
closes: none: the bakery item stays open
cost: None.
if it works: Time goes to the new recipes.
if not: Flat loaves come back in winter.
```

## The map

One row per round of the search. A row starts at the left margin with its number, what it asks and its dates; under
it, indented, one line per candidate (a chip): a mark, the label, an optional note of a few words, and the experiment
folders it rests on, the fields separated by `|`. The marks:

- `x` crossed out; `+` survived (it leads to the next row); `~` helps in part; `?` not settled; `>` next, or not
  looked at yet.

Where the investigation splits, a line `split: <what it asks> | <dates>` is followed by lanes, each a line
`lane solved: <name>` or `lane open: <name>` with its chips under it. An experiment of the investigation that sits on
no chip is listed as `off: <folder> | <why it is not on the map>`. Lines starting with `#` are comments.

A chip that names experiments opens, on a click or a tap, a panel under its row with each experiment's title, link,
state and the first sentence of the answer on its short page.

An example on an invented subject. It shows the form only; do not reuse its wording. The story sections, in brief:

> **Why we are looking into this.** For a week our loaves came out flat, though the recipe had not changed. A flat
> loaf cannot be sold. *Figure: the height of each loaf by day, with the usual height as a line.*
>
> **What is going on.** Yeast makes the gas that lifts the dough, and it works slowly when it is cold. We think the
> dough cools on the bench before it goes in. *Figure: a drawing of the dough's way through the kitchen.*
>
> **How it went.**
>
> **3.2. Not the yeast.** We blamed the yeast first and bought fresh; the loaves stayed flat.
>
> **4.2. The cold.** Proofed at 26 degrees, the same dough rose fully, so the kitchen was too cold.
>
> **6.2. The bench.** A thermometer showed the dough losing heat on the bench, which we had not thought to measure.

And its map:

```map
1. Why does the bread not rise? | 3.–5.2.
   x Old yeast | fresh yeast, same loaf | 2027-02-03-fresh-yeast
   + The kitchen is too cold | rises at 26 degrees | 2027-02-04-warm-proof
2. Which part of the cold? | 6.2.
   x The flour from the cellar | | 2027-02-06-flour-temperature
   + The dough cools on the bench | | 2027-02-06-bench-probe
split: What keeps it warm? | 7.–9.2.
lane solved: At home
   ~ A towel | half the rise | 2027-02-07-towel
   + The oven with the light on | full rise | 2027-02-08-oven-light
lane open: In the bakery
   ? A proofing cabinet | one batch only | 2027-02-09-cabinet
   > Warmer water | next
off: 2027-02-02-scale-check | checks the scale, asks nothing of the bread
```

## What the check says

`lab/run.sh --check` warns, without counting it as a problem, when an investigation page leaves this form: a section
missing or out of order, an outdated heading ("The conclusion so far", "Background", "Still open", "What next", "What
is missing to conclude", "What you can do now"), no status word, a section
over its words or figures, a caption over 25 words, more than 10 numbers, an experiment of the
investigation that is neither on the map nor in an `off:` line, a folder on the map that does not exist or is not of
this investigation, or an experiment scored after the page's "Last revised" date, so that the page may be behind. At
the end of the page it warns when the checklist is missing or a line of it is not in the form, when there is no
option, no recommended option or more than one, more than four options, a field over 30 words, an option whose
"closes" is no checklist item, an option naming a folder that does not exist or is not of this
investigation, and when every item is done but the status word is not "Concluded", or the reverse.
