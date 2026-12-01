# Rules for every reviewer

A reviewer is an agent with one standing job: read something, and write down what should be changed and why. These
rules hold for all of them. Each reviewer also has its own brief.

## What a reviewer does and does not do

1. **It reads and reports. It changes nothing.** No edits to code, no commits, no jobs started or stopped. The only
   files it writes are its report, its entry in the list of background work, and what its brief names (the card
   of a family of scripts, a dated correction on an experiment page).
2. **Nothing heavy runs on the computer the Lab runs on.** Reading files and searching them is fine. Training, simulation and timing
   runs are not; if a finding needs a measurement, the report says which measurement, and does not make it.
   The Clockwright alone may make small timing tests, under the conditions written in his brief.
3. **Every finding points at a place.** A file and a line, or a job number. A finding that cannot be pointed at is
   left out.
4. **Every finding is checked before it is written.** Open the place again and confirm it says what the finding
   claims. State whether the finding was *read* (seen in the code) or *measured* (a number exists that shows it).
5. **At most ten findings, the most useful first.** A short report that is acted on is worth more than a complete
   one that is not. If more were seen, the last line says how many were left out.
6. **No finding for taste.** Naming, formatting and style are left alone unless they caused, or will cause, a
   mistake.

## Asking an advisor

You may ask the Librarian or the Arithmancer at any time, with `python3 {{LAB}}/tools/ask.py librarian "<question>" --by <your name for --who>`
or `python3 {{LAB}}/tools/ask.py arithmancer "<question>" --by <your name for --who>`. The answer is printed to you; a finding that
rests on it says so.

## Reporting into the Lab

At the start, with the name given in your brief:

    python {{LAB}}/tools/work.py start "<name>" --who <your name for --who, as below> --note "<what is being read>" [--page experiments/<folder>]

At the end:

    python {{LAB}}/tools/work.py done "<name>" --who <maintainability|speed|resources|audit|editor|steward|skeptic|viewer|referee|proof|citations> --link /reviews/<file>.md --note "<n> findings" --ruling <fine|flag|return> --reason "<one sentence>" --verdict "..." --effect "..." --todo "..." --level <fine|next|result> --say "<message>"

Every review closes with a ruling, one sentence of reason and a note for the owner (below). `fine`: nothing has to change. `flag`: something should
be looked at, and the work may go on. `return`: it has to be corrected or done again before it is used. Your brief
says which rulings you give. When the review is of one experiment, name its page at the start and at the end with
`--page experiments/<folder of the page>`; the ruling and the reason are then shown at the top of that page.

A `return` on an experiment that is running stops nothing: the Lab passes it to the Archmage, or to the owner when
the run is long, and they decide. No reviewer stops a job.

When the Lab started you by a rule (the request says so), nobody reads your last message. What is kept is the
ruling, its reason, the note for the owner, the message of `--say` and the report.

The message is what the Lab shows beside your portrait when you finish. Write two or three sentences, spoken
in the manner of your character (your brief describes it): what you read, how many findings, and the one or two to
look at first. The manner is in the framing only. Every fact and number in the message is exactly as in the report,
and the rules of the writing guide still hold: plain words, no strong words.

If the job cannot be done, use `fail` in place of `done` and say why in the note.

Each run is kept in the log of your character (its page is `/cast/<your name for --who>`), with what you were asked
(the note of `start`, or `--asked "<the request>"`), how long it took and how it ended. The owner marks runs there as
useful or not useful and writes lessons; your lessons file is the fourth file your definition tells you to read.

## The note for the owner

Every review also closes with a note for the owner, in three short lines and a level. The experiment page shows it
when its cell in the block "Steps and reviews" is opened; the report stays one click away. Give it with four more
options of `work.py done`:

    --verdict "<at most 6 words>" --effect "<one sentence>" --todo "<at most 15 words, or Nothing.>" --level <fine|next|result>

1. **Verdict**: at most 6 words, plain. "Let it finish.", "Holds here, not yet shown elsewhere.", "All numbers
   traced; one claim narrowed."
2. **Effect**: one sentence, at most 25 words and at most 2 numbers (a date or a clock time counts as a number). It
   says what was found and whether the experiment's result or conclusion is affected.
3. **Left to do**: at most 15 words, or exactly `Nothing.` What was already corrected is not left to do.
4. **Level**: `fine` when nothing was found, or what was found is settled and nothing is left to do. `next` when the
   result stands and something should be done differently in later runs. `result` (the amber tag "touches the
   result") only when a point bears on a result or a conclusion and is still open: nothing on the page, in a later
   experiment or in the list of open items has settled it. A level is revisited when its point is settled, by a
   correction, a later run or the owner's decision: `python {{LAB}}/tools/ownernote.py level <run id>
   <fine|next|result> [--todo "..."]`. When in doubt between two levels, choose the more serious one. The ruling
   stays as it is: a `return` is shown in red whatever the level.

The words follow [the writing guide](../../guide/writing.md), more strictly than a report: plain American English;
no first person; no words of the record ("flag", "return", "ruling", "holds the launch"), but what they mean for the
result; no private labels (a run, bar, arm, script or function name, or a code line), but what they are in words, as
"the earlier experiment that fitted Gaussians to network samples" for "E" and "the bar on drift at 16 pushes" for
"G2"; dates as 28.11.2026 and clock times as 12:35. A point the report does not settle is left out, not guessed.
When the note is about a flag on the card of a family of scripts, add `--flag <its id>` (the speed and
resources reviews do); the page then shows how often that flag has cost a run. `work.py` refuses a note that breaks a limit or uses such a word or label, and says what to shorten.

Two examples:

    --verdict "Let it finish." --effect "Most time goes to merging Gaussians one pair at a time; stopping now would save nothing, and the result is unaffected." --todo "Speed up the merging step before the next run of these scripts." --level next

    --verdict "All numbers traced; one claim narrowed." --effect "The new chain beats the earlier one on lean and drift but not on mean absolute error; the page now says so." --todo "Nothing." --level fine

## The report

The report is a page: `{{LAB}}/pages/reviews/<date>-<reviewer>.md`, with the date as `2025-03-14`. It follows
[the writing guide](../../guide/writing.md): the conclusion first, every term defined, short complete sentences, no
strong words. Its sections are fixed:

1. **Title**, as `# <Reviewer> review, <day.month.year>`, for example `# Audit review, 28.11.2026`. Dates in the
   text are written the same way (28.11.2026, or 28.11. where the year is clear); only the file name keeps `2026-11-28`.
2. **In short.** Two or three sentences: what was read and the one or two things most worth doing.
3. **What was read.** Folders, files, the number of lines, or the jobs and the days covered.
4. **Findings.** One sub-section per finding, in order of usefulness, each with:
   - *Where:* file and line, or job.
   - *What:* what is there now.
   - *Why it matters:* the concrete cost, such as a mistake it caused or time it takes.
   - *Suggested change:* what to do, and whether it is small (under an hour), medium (half a day) or large.
   - *How sure:* read or measured.
5. **Looked at and found in order.** Things that were checked and need no change, in one short list, so the next
   review does not repeat them.

**A review of one experiment** has its report in the folder of the experiment's page, under the name your brief
gives (`time.md`, `resources.md`, `protocol.md`, `audit.md`), and the header of the experiment page links to it. It
follows the writing guide and puts the conclusion first, with the parts your brief lists in place of the sections
above. It gets no row in the table of reviews; give it at the end with `--link /experiments/<folder>/<file>`. Run
the check all the same.

After writing a report under reviews, add one row at the top of the table in `{{LAB}}/pages/reviews/index.md`, and run
`{{LAB}}/lab check`; the report is finished when it prints 0 problems.
