# Writing

The reader is a scientist from a neighboring field: at home in mathematics, new to the vocabulary of this project.
Write as a lecturer would for a colleague from another field. This page is a default; change this paragraph to
describe your own reader.

## The rules

1. **The conclusion comes first.** The first sentence of a page or a section says what was found. The reasons follow.
2. **Every term is defined before it is used.** If a word would not be understood by a mathematician outside the
   field, define it in one sentence at its first use, or use plain words instead. "Hit rate" is defined as "the
   fraction of trials in which the answer is within 5 % of the reference" before it appears in a table.
3. **No private labels.** Names invented during the work (arm names, script names, shorthand such as "run B") are
   either replaced by what they mean or introduced with a definition. A reader who opens the page cold must be able
   to follow it.
4. **Symbols are introduced before formulas.** Each method is written as a formula, and key formulas are derived
   step by step.
5. **Every chart is explained.** State what each axis is, what each line or dot is, and what a perfect result would
   look like.
6. **Failures are reported as plainly as successes.** If a bar failed, the page says "fails" and gives the number.
   If an expectation written down in advance was wrong, the page says so.
7. **What was measured and what is guessed are kept apart.** A hypothesis is called a hypothesis until a test with
   bars has scored it.
8. **Numbers carry their unit and their noise.** Give the number of runs behind a figure and, where known, how much
   the same recipe varies between runs.
9. **Short, complete sentences.** No arrows, no chains of abbreviations, no telegraphic notes.
10. **One name per thing.** Once a quantity has a name, it keeps it on every page.
11. **Dates are written day.month.year with dots**, without leading zeros: 28.11.2026, 5.1.2027; where space is
    tight, without the year: 28.11. With a time: 28.11.2026, 15:27 CET; a range within a month: 24.–28.11.2026; a
    week: "Week of 23.11." When a short date ends a sentence, its dot ends the sentence too. Folder names, file
    names, URLs, stored data and code keep the form `2026-11-28`; a published work's own date in its citation, and
    quoted text, stay as the source gives them.

## Words

| Write | Do not write |
|---|---|
| the same recipe with another random seed | seed noise, variance across seeds (without explanation) |
| the reference method, fitted directly to the measured data | oracle, baseline B (without explanation) |

## Comparing options

When options are compared, state the criteria first and score every option against the same criteria. Mark the
option we already have as "what we have now"; the cost of switching is a separate fact, never a merit.

## Explaining in conversation

The same rules hold in chat. In addition: lead with what was found, keep tables for numbers and prose for reasoning,
and prefer a page with a figure over a long message when the explanation needs more than a few paragraphs.
