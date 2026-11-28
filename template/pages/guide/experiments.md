# Experiments

Every experiment follows the same protocol, and every experiment page has the same sections.

## The protocol

1. **Write the bars before the run.** A bar is a statement with a number that the result will either meet or miss.
   Write also how each outcome will be read, and the limits known in advance.
2. **Show the bars before launching.** Nothing scored is started before the bars have been seen.
3. **A crash check is allowed first.** A tiny run that only proves the code works. Its numbers are not used and no
   bar is changed after it.
4. **Declare the page ready, say what will run and how long it takes, and hand back.** The Lab starts the run. Do
   not hold the conversation while a job runs.
5. **Score against exactly those bars.** "Holds" or "fails" with the number. A bar is never reworded afterwards.
6. **Anything found outside the bars is labelled as such** and becomes a hypothesis for the next experiment.

## Starting an experiment

Whoever wrote the page declares it ready, from the top of the project, with the exact command that starts the run:

    python3 {{LAB}}/tools/experiment.py ready <folder of the page> --where <machine> --minutes <expected length> -- <the command that starts the run>

The command returns at once, and nobody waits. From there the Lab does the rest by rules:

1. **The Judge rules** "may launch" or "not yet" on the **Bars** and **Setup** sections as they are now. The Lab
   starts him by itself.
2. **The owner approves** the two sections with the button at the top of the page, where the start command is shown
   too. A page that repeats an earlier one, with the same bars and the same setup as the owner approved there, needs
   no new approval. A change to either section afterwards needs a new ruling and a new approval.
3. **Open flags are checked.** A flag is a known problem that a reviewer found in a similar script and wrote into
   the [card](../cards/index.md) of its family. The Lab looks for open flags in the new script in two ways: by use in
   the code (the script is the flagged file, or it runs the flagged function, directly or through what it calls; a
   flag that is only in a file the script imports is listed and holds nothing) and by a fast model that reads the
   script. A flag that applies and would save 10 minutes or more on this run holds the launch until it is marked
   fixed, or put off for this page with a reason:
   `python3 {{LAB}}/tools/experiment.py flag <id> fixed "<what was changed>"` or `flag <id> notnow "<reason>" --page <folder>`.
   A flag that would save less is shown and holds nothing. The machine request is compared with what the card says
   the family needs; a request of more than about twice as much is shown and holds nothing.
4. **The Lab starts the run.** When the three hold, the Lab runs the stored command itself, exactly as it was given,
   from the top of the project, and records the launch. Its output goes to `{{LAB}}/state/experiments/<folder>/run.log`.
5. **While it runs**, the Clockwright looks at every run at once: he estimates the end, finds where the time goes,
   and writes `time.md` in the experiment's folder. The Vaultwarden looks a few minutes in, compares what the run
   uses with what it asked for, and writes `resources.md`. Either may return a run when stopping, fixing and
   launching it again saves at least 10 minutes; otherwise they flag what they found for the next run. A return is
   a message and stops nothing: for a run under an hour the Archmage decides, for a longer one the owner. A run
   that is launched again keeps its bars: `python3 {{LAB}}/tools/experiment.py relaunch <folder> -- <command>`.
6. **After the run**, `experiment.py end <folder>` records its end (the Lab records it itself when `ready` was given
   `--until-exit`, for a command that runs as long as the experiment). The end starts a Hand by the rule "a run has
   ended", which scores the page by [its brief](briefs/scoring.md) and records `experiment.py score <folder>`; a run
   that ended with an error is reported, not scored. Scoring is against the bars as they were approved; `experiment.py approved <folder>`
   prints them. The Lab then starts the Judge, who checks the scoring against those bars, and the Tracker, who traces
   every number to its file. Until the Tracker has ruled, the page and every link to it carry the mark "not yet
   audited".

`experiment.py status <folder>` prints where the experiment stands and what is missing. A job that is started by
hand is recorded with `experiment.py launch <folder> --where <machine> --job <id> --minutes <expected length>`, run
right before the job; it refuses under the same three conditions. `--force "<reason>"` overrides them and is shown
on the page in amber.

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
  **Setup**, **Bars**, **Results**, **Scored**, **Reading**, **Limits**, **Record** (where the code, the logs and the
  full numbers are).
- The **Setup** section is a short list in a fixed form, one `key: value` per line, with at least these keys:
  `script`, `machine request`, `plans` or `cases` (how many), `seeds`, `training length`, `precision`. Other keys are
  allowed.
- A page that repeats an earlier experiment has the line `Repeats: <folder name of the earlier page>` under its
  title. A page is a record and is not rewritten, so a repeat is always a new page.
- Every page names its line of inquiry, the question it belongs to, in a row under its title (and under `Repeats:`):
  `Line: [<title of the line>](/line/<id>)`, as `python3 {{LAB}}/tools/line.py list` prints the open lines; rarely a
  second line in a row `Also: ...`. When no open line fits, the Archmage proposes a new one and the owner confirms it;
  the Lab then writes the row. The lines and their pages are in the left panel and on `/line/<id>`.
- `fig.py`: makes the figures. `data/`: the numbers they use. `fig/`: the figures.

The page is not rewritten after scoring. If later work changes what the result means, that goes on a
[findings](../findings/index.md) page, with a link back.

## Names

Dates are written year, month, day: `2025-03-14`. An experiment folder starts with its date, so the newest sorts first.
