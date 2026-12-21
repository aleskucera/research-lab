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
7. **A repair (code fixed until it passes its bars) may need several attempts under the bars first approved.**
   Declare it with `--attempts` on `ready` (or `experiment.py attempts <folder>` while it runs); an attempt's end
   then starts no scoring. Start the next with `relaunch` (`ready` if the page changed); after the last,
   `experiment.py complete <folder>` starts the scoring. Every attempt stays in the record, never overwritten.

## Starting an experiment

Whoever wrote the page declares it ready, from the top of the project, with the exact command that starts the run:

    python3 {{LAB}}/tools/experiment.py ready <folder of the page> --where <machine> --minutes <expected length> -- <the command that starts the run>

The command returns at once, and nobody waits. From there the Lab does the rest by rules:

1. **The Judge rules first**, "may launch" or "not yet", on the **Bars** and **Setup** sections. The Lab starts him
   at `ready`, and again whenever either section changes and the page has been still for a minute. Each ruling lists
   blocking points, such as a bar that cannot be met or missed, and notes to fix, such as times or wording; notes
   block nothing and are checked by the Tracker after the run. One state line shows where the experiment stands, on
   the page's badge, in "Experiments in flight", in the "Now" tab and in `experiment.py status`: "being prepared",
   "waiting for the Judge", "the Hand is answering the Judge (round n of 3)", "waiting for your approval",
   "starting", "running until HH:MM", "ended, being scored", "scored" or "stuck: <one sentence>".
2. **On "not yet"**, the Lab starts a Hand with the blocking points. It fixes them truthfully against the records,
   changes no bar, declares the page ready again (`ready --again`) and waits up to 12 minutes for the ruling; it
   never approves and starts no job. Of the cost it may only lower the nodes, cores, graphics cards, memory or time
   limit, when the Judge asks for it, and it writes on the page what it changed and why. At most three rounds run per
   experiment and day. The experiment becomes stuck when the Judge says "not yet" after the third round, when a point
   can only be met by changing a bar, raising the cost or changing the machine or partition, or when a round ends
   with a bar changed or the cost changed in any way but down; the owner gets one item in one or two plain sentences. One fixer at a
   time: no round starts while another Hand sent about the same experiment waits or runs.
3. **The owner approves the bars and the cost, once**, only after "may launch" on the current text. The cost is the
   machine and minutes given to `ready` and what the Setup's machine lines ask for (machine, partition, nodes, cores,
   graphics cards, memory, time limit). A cost that only gets cheaper keeps the approval: the same machine and
   partition, and every quantity, the expected minutes included, the same or lower. A change to a bar, any quantity
   higher or unreadable, or another machine or partition cancels it; the page lists each change, old value then new. Other corrections of the Setup need a new ruling, not a new approval.
4. **Open flags are checked.** A flag is a known problem that a reviewer found in a similar script and wrote into
   the [card](../cards/index.md) of its family. The Lab looks for open flags in the new script in two ways: by use in
   the code (the script is the flagged file, or it runs the flagged function, directly or through what it calls; a
   flag that is only in a file the script imports is listed and holds nothing) and by a fast model that reads the
   script. A flag that applies and would save 10 minutes or more on this run holds the launch until it is marked
   fixed, or put off for this page with a reason:
   `python3 {{LAB}}/tools/experiment.py flag <id> fixed "<what was changed>"` or `flag <id> notnow "<reason>" --page <folder>`.
   A flag that would save less is shown and holds nothing. The machine request is compared with what the card says
   the family needs; a request of more than about twice as much is shown and holds nothing.
5. **The Lab starts the run.** When the three hold, the Lab runs the stored command itself, exactly as it was given,
   from the top of the project, and records the launch. Its output goes to `{{LAB}}/state/experiments/<folder>/run.log`.
6. **While it runs**, the Clockwright looks at every run at once: he estimates the end, finds where the time goes,
   and writes `time.md` in the experiment's folder. The Vaultwarden looks a few minutes in, compares what the run
   uses with what it asked for, and writes `resources.md`. Either may return a run when stopping, fixing and
   launching it again saves at least 10 minutes; otherwise they flag what they found for the next run. A return is
   a message and stops nothing: for a run under an hour the Archmage decides, for a longer one the owner. A run
   that is launched again keeps its bars: `python3 {{LAB}}/tools/experiment.py relaunch <folder> -- <command>`.
   A flag left for the next run is followed through. A later run of these scripts counts against it when its time or
   resources review names the flag by its id; each such run is taken to have lost the flag's saving per run. (A run
   whose review names a flag that was put off for that page makes the count uncertain, and then nothing is raised.)
   The flag is raised to the owner, under "Needs you", when the minutes lost by these runs reach the estimated cost of
   the fix (`flag add --fix <minutes>`), or, when no cost was estimated, at the second such run; after the owner puts
   it off, only runs launched after that decision count. On the flag's page the owner chooses "Fix before the next
   run" (the next launch of these scripts then waits until the flag is marked fixed, unless it is launched with
   `--force` and a reason, and an open item asks an agent to fix it) or "Put off", with a reason.
7. **After the run**, `experiment.py end <folder>` records its end (the Lab records it itself when `ready` was given
   `--until-exit`, for a command that runs as long as the experiment). The end starts a Hand by the rule "a run has
   ended", which scores the page by [its brief](briefs/scoring.md) and records `experiment.py score <folder>`; a run
   that ended with an error is reported, not scored. Scoring is against the bars as they were approved; `experiment.py approved <folder>`
   prints them. The Lab then starts the Judge, who checks the scoring against those bars, and the Tracker, who traces
   every number to its file. Until the Tracker has ruled, the page and every link to it carry the mark "not yet
   audited".

`experiment.py status <folder>` prints where the experiment stands and what is missing. A job that is started by
hand is recorded with `experiment.py launch <folder> --where <machine> --job <id> --minutes <expected length>`, run
right before the job; it refuses under the same three conditions. `--force "<reason>"` overrides them and is shown
on the page in amber. A page that was declared ready and is no longer wanted is taken out of the queue with
`python3 {{LAB}}/tools/experiment.py withdraw <folder> "<reason>"`; a later `ready` brings it back for a new ruling and a new approval.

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

- `index.md`: the full record, with these sections in this order: **Question**, **What was known**, **What was compared**,
  **Setup**, **Bars**, **Results**, **Scored**, **Reading**, **Limits**, **Record** (where the code, the logs and the
  full numbers are).
- The **Setup** section is a short list in a fixed form, one `key: value` per line, with at least these keys:
  `script`, `machine request`, `plans` or `cases` (how many), `seeds`, `training length`, `precision`. Other keys are
  allowed.
- A page that repeats an earlier experiment has the line `Repeats: <folder name of the earlier page>` under its
  title. A page is a record and is not rewritten, so a repeat is always a new page.
- Every page names its investigation (several experiments that lead to a conclusion, with a short name and a main
  question; see [investigations](investigations.md)) in a row under its title (and under `Repeats:`):
  `Line: [<name of the investigation>](/line/<id>)`, as `python3 {{LAB}}/tools/line.py list` prints the open ones; rarely
  a second one in a row `Also: ...`. The row keeps the name `Line:`, the old word in the code. When no open
  investigation fits, the Archmage suggests a new one and the owner confirms it; the Lab then writes the row. The
  investigations and their pages are in the left panel and on `/line/<id>`.
- `fig.py`: makes the figures. `data/`: the numbers they use. `fig/`: the figures.
- **The short page**, `short.md` beside the full record `index.md`, is the owner's page (a trial shape of 30.11.2026
  that the owner is still judging). It is written twice by the Writer: first as a proposal at planning, then rewritten
  as the result after scoring; every number in it is checked against the full record. `index.md` holds the exact bars
  and setup and is what is fingerprinted and approved. The proposal has the shape under "The short proposal" below.
  The result has these limits: about 700 words, at most 900; at most 10 numbers in the text; no formula; figures
  first, and they carry the numbers the text leaves out. Its fixed order: the question; the answer; the bars (shaped
  as below); what it means and what it does not show; what next; a link to the full record (`index.md`); the words
  used. The text follows "Telling it to the owner" in [the Writer's guide](writer.md). Whenever `short.md` exists, the
  experiment's address shows the header and "Steps and reviews", then the short page, then the full record in one
  closed fold that its link to `index.md` opens; while the page waits for approval, that fold sits inside the approval
  box, above its button. Without `short.md`, the full record as before. The bars, the setup, the approval, the scoring
  and the audit always use `index.md`. `{{LAB}}/lab check` only warns about a short page: a missing section, more than
  900 words (600 for a proposal, without captions and the list of words), or no count line at the end of the
  result's bars.
- Write each definition once, in a list at the end of the page under a heading that starts with "Words used": one
  item per term, the term in bold, a colon, then the definition. The app marks the first use of each term in every
  section with a dotted underline and shows its definition in a small pop-up when a reader hovers over it, moves to
  it with the keyboard, or taps it on a phone. The list is folded at the end of the page and opens when the page is
  printed. Authors add no other markup.

### The short proposal

The proposal is the first version of `short.md`, written by the Writer at planning once the bars and setup in
`index.md` are final; the author checks it against `index.md` before declaring the experiment ready. It was tried
once, on 1.12.2026, and the owner approved the run from it. Its parts, in this order:

1. **The question** (at most 110 words): what we found before, the doubt or gap this run settles, and why it matters
   now.
2. **What we will run** (at most 90 words, after a figure): a drawing that shows what is compared with what, so the
   reader sees what differs.
3. **What would count as an answer** (at most 150 words): the bars as questions, each in bold, then in plain words
   which outcome means yes and which means no. Anything between is "not settled", said once on top. "Can we trust
   the run?" comes first. Each question has at most one number, rounded, with its meaning. It ends with an italic
   line counting the tests written down, linked to the exact list in `index.md`.
4. **What each answer would change** (at most 110 words): what each main outcome means for the decision at hand, and
   which outcome we expect, if expectations were written down.
5. **Cost** (at most 50 words): how long, which machine, what it reuses, and what the Judge ruled.
6. A closing link to `index.md`: "The exact bars and setup you approve".
7. **Words used on this page**: the definitions.

Limits for the whole page:

- The text has about 450 words, at most 600, not counting figure captions and the list of words.
- Captions have at most 25 words each. Figures come first.
- The running text has at most 6 numbers, no bar labels and no formula.
- `{{LAB}}/lab check` warns above 600 words, counted the same way, and never fails.

Lessons from the trial:

- Every exact bar in `index.md` has a home under one question; when placing the page, the author lists in the report
  which bar went where.
- Conditions dropped for brevity, such as "in both random draws", stay exact in `index.md`; the short text does not
  contradict them.
- Figures show what is not yet known as empty or question-marked marks.
- The approval box follows the short text and holds the exact bars folded, above its button.

### The bars on the short page

The section asks the questions the bars were built to answer and answers each one. The bars themselves stay word
for word in `index.md` and are scored exactly as written; the short page only regroups them. Approval and scoring do
not change.

- **Each question in bold, in everyday words**, with no bar labels (no "G1"). Its answer starts with one word:
  Yes, No, Partly or Not settled. At most two short, plain sentences follow, with at most one number, and only if
  the answer rests on it. The words "held" and "missed" are not used in the answers.
- **A bar and its opposite are one question.** A "yes" bar and the "no" bar written against it get one answer.
- **Checks of the run itself come first, as one question**: "Can we trust this run?" This covers every bar that only
  checks the run (files match, a reference case is reproduced, the processes finished). If one of them missed, one
  sentence says so, and says what it affects and what it does not.
- **Three to five questions** is typical.
- **One figure, where the bars share a scale**: a single axis with the "yes" zone and the "no" line marked as
  approved, and one dot per thing tested, so the reader sees where each result fell. The caption, at most 25 words,
  says what to look at.
- **The count closes the section, in italics, and is never left out**: "*Eight tests were written down before the
  run: four held, four missed. The exact list is in [the full record](index.md).*"
- **Limits:** about 120 words, at most 160, not counting the caption. The page totals above still apply.

Why: "held" and "missed" describe the test, not the news. For a bar that says "no effect", a miss is good news, so
the reader had to flip the meaning line by line. A question split into a "yes" bar and a "no" bar (right for scoring,
since it leaves room for "partly") read as the same thing twice. Checks of the run had the same weight as the
findings. A bar written as a condition needs several terms before it means anything, and a list of them then needed
a paragraph to say what it meant.

An example, on an invented subject. It shows the shape only; do not reuse its wording.

> **Can we trust this run?** Yes. All joints came from one batch, and the old glue broke at the same load as last
> winter.
>
> **Does the new glue hold in the cold?** Partly. It held every joint down to −10 °C; colder than that, some joints
> came apart.
>
> **Is it weaker in warm weather?** No. At room temperature it held as well as the old glue.
>
> **Does a thicker layer help?** Not settled. The two thicknesses differed by less than single joints differ from
> each other.
>
> *Seven tests were written down before the run: four held, three missed. The exact list is in the full record.*

The page is not rewritten after scoring. If later work changes what the result means, that goes on a
[findings](../findings/index.md) page, with a link back.

## Names

In the text of a page, dates are written 28.11.2026, or 28.11. where the year is clear (see
[the writing guide](writing.md)). Folder and file names write them `2026-11-28`, so that the newest sorts first.
An experiment folder starts with its date in that form.
