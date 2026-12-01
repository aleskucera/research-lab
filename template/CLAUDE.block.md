## The Research Lab

This project keeps its record in a Research Lab: the folder `{{LAB}}/`, shown by a local web app
(`{{LAB}}/lab serve`). These rules hold for every agent that works here.

**The Lab is the record.** Results, explanations and figures go into `{{LAB}}/pages/`, not into one-off files.
Before writing there, read the guide:

- `{{LAB}}/pages/guide/writing.md`: how text is written and things are explained (also in conversation).
- `{{LAB}}/pages/guide/figures.md` and `animations.md`: how plots and animations are made.
- `{{LAB}}/pages/guide/experiments.md`: the protocol (bars before the run, shown before launching, scored against
  exactly those bars), where jobs may run, and the fixed sections of an experiment page.

An experiment gets a page under `{{LAB}}/pages/experiments/`; what we currently believe is kept up to date under
`{{LAB}}/pages/findings/`; each working day gets a page under `{{LAB}}/pages/log/`; reviewers write their reports
under `{{LAB}}/pages/reviews/`. Run `{{LAB}}/lab check` before calling a page finished; it reports pages that do not
render and broken links.

**Who does what.** The main agent plans, decides and checks; it does not do the work itself. Work beyond a quick
look goes to a Hand (subagent type `hand`), several at once when the pieces are independent. Prose that the owner or
a reader of a paper will read is written by the Writer (`python {{LAB}}/tools/write.py`, following
`{{LAB}}/pages/guide/writer.md`); the project's cast file states which model it uses. Whoever places the text checks
every number against the source. The reviewers are
the subagent types `review-*`. Two advisors can be asked by anyone at any time:
`python {{LAB}}/tools/ask.py librarian "<question>"` (what is known, what a cited work says, whether an idea is new) and
`python {{LAB}}/tools/ask.py arithmancer "<question>"` (a derivation, a symbol). The cast is described in `{{LAB}}/pages/guide/cast.md`.

**Announce background work.** Work done in the background by an agent is announced with
`python {{LAB}}/tools/work.py start "<name>"` and closed with `done` or `fail`, so that it shows in the Lab's bar.

**Machines.** The machines of the project are listed in `{{LAB}}/lab.json`. When there are any, nothing heavy runs
on the computer the Lab runs on: launch the job on a machine, say what is running and when it ends, and hand back
instead of waiting.
