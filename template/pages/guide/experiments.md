# Experiments

Every experiment follows the same protocol, and every experiment page has the same sections.

## The protocol

1. **Write the bars before the run.** A bar is a statement with a number that the result will either meet or miss.
   Write also how each outcome will be read, and the limits known in advance.
2. **Show the bars before launching.** Nothing scored is started before the bars have been seen.
3. **A crash check is allowed first.** A tiny run that only proves the code works. Its numbers are not used and no
   bar is changed after it.
4. **Launch, say what is running and when it ends, and hand back.** Do not hold the conversation while a job runs.
5. **Score against exactly those bars.** "Holds" or "fails" with the number. A bar is never reworded afterwards.
6. **Anything found outside the bars is labelled as such** and becomes a hypothesis for the next experiment.

## Size

A first answer should come in minutes. Design the smallest run that answers the question, and only then the
thorough version.

## Where things run

When the project has machines, nothing heavy runs on the computer the Lab runs on: jobs go to the machines listed in
`{{LAB}}/lab.json`. On a machine shared with others, pin each job to its cores and leave room for the others. On a
cluster, compute nothing on the login node and stay under the GPU cap written in `lab.json`. Ask for the memory and
time a job needs, not more. Rules that are particular to your machines belong in this section.

## The page

Each experiment has a folder `experiments/<date>-<short-name>/` with:

- `index.md`: the page, with these sections in this order: **Question**, **What was known**, **What was compared**,
  **Bars**, **Results**, **Scored**, **Reading**, **Limits**, **Record** (where the code, the logs and the full
  numbers are).
- `fig.py`: makes the figures. `data/`: the numbers they use. `fig/`: the figures.

The page is not rewritten after scoring. If later work changes what the result means, that goes on a
[findings](../findings/index.md) page, with a link back.

## Names

Dates are written year, month, day: `2025-03-14`. An experiment folder starts with its date, so the newest sorts first.
