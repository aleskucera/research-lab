# Research Lab

Research Lab is a small local web app that keeps the working record of one research project in Markdown pages, a dashboard, and a cast of AI agents shown as characters. It also watches Linux machines with GPUs and Slurm clusters over SSH and shows the agents’ background work. One running instance serves exactly one project, with all project data in a “Lab folder” inside the project’s own Git repository; there is no build step, and a page is rendered when opened.

## Requirements

- Linux or macOS.
- `uv` to run the app and fetch its single Python package, the Markdown reader `markdown==3.7`.
- `git`.
- Optional: Claude Code, the `claude` command, signed in. It is needed for the Archmage chat, the three advisors (the Librarian, the Arithmancer and the Duelist) and the Librarian's Searchers, the Hands, and the reviewers, including the reviewers that the Lab starts by itself for an experiment.
- Optional: Codex, the `codex` command, signed in with a ChatGPT plan using `codex login`. It is needed for the Herald, the owl and the Writer when they use ChatGPT, and for the second model when it is ChatGPT: the second look for open flags before a launch (without it, flags are looked for in the code only) and the second derivation of equations. A project can run without Codex; see “Running without Codex”.
- Optional: SSH access by key to the machines to watch, using aliases from `~/.ssh/config`; no password prompt is possible.
- Optional: a Chromium browser on the command line, with which the Lab takes the Painter's pictures of pages; `pdftoppm` (poppler) for the pages of a watched PDF; ImageMagick, to cut tall pictures into pieces and to make your own portraits.
- Without the optional parts, the Lab still runs. Without Codex, the owl (when she uses ChatGPT) says so in her chat, the Herald (when she uses ChatGPT) passes every message on unjudged (marked “not judged”), and the Writer tool, when it uses ChatGPT, ends with a message. Without Claude Code, the Archmage chat and the advisors' chats say so. A machine that does not answer is shown as not reachable.

## Quick start

```sh
git clone <address of this repository> research-lab
research-lab/lab init ~/projects/myproject --name "My project"
$EDITOR ~/projects/myproject/lab/lab.json
cd ~/projects/myproject && lab/lab serve
```

Then open http://127.0.0.1:8000.

`lab init <project root> [--dir lab] [--name "..."] [--force]` creates the Lab folder (default name `lab`; use `--dir docs/lab` for another location) from `template/`. It creates `lab.json`, `cast.json`, starter pages, the guide, the briefs, empty lessons files, and small wrappers `lab/lab` and `lab/tools/*.py`. It installs agent definitions into `.claude/agents/`, adds a marked block with the Lab’s rules to `CLAUDE.md` (creating the file if it is missing), and adds `lab/state/` to `.gitignore`. The project root should be the top of the project’s Git repository.

It is safe to run `lab init` again: a file that differs from the template is never overwritten unless `--force` is given; skipped files are listed.

`lab/lab serve` is the same as `research-lab/lab serve <project>/lab`. `--port N` overrides the port. The app's script and style sheet are read once when the server starts, so a running Lab keeps working while the app's files are edited; `--dev` (or `LAB_DEV=1`) reads them from disk at every request instead, for work on the app. The environment variable `LAB_DIR` can name the Lab folder instead of the argument.

Example `lab.json`:

```json
{
 "project": "My project",
 "port": 8000,
 "machines": [
  {"name": "gpubox", "label": "GPU box", "kind": "box", "ssh": ["gpubox", "gpubox-vpn"]},
  {"name": "cluster", "kind": "slurm", "ssh": ["cluster"], "partitions": ["gpu", "gpulong"], "gpu_cap": 4}
 ],
 "private_words": [],
 "watch": []
}
```

The `project` field is the name shown in the bar next to “Research Lab”. `port` sets the port. `machines` may be empty, in which case the Lab shows no machines. Each machine has a `name` and may have a `label`, a short text shown in the app that defaults to the name. The `kind` is `box` for a Linux machine with `nvidia-smi`, or `slurm` for a Slurm cluster queried with `squeue`, `sinfo`, and `sacct` on its login node. The `ssh` aliases are tried in order. For Slurm, `partitions` specifies which partitions to report (all are reported if the field is left out), and the optional `gpu_cap` sets the most GPUs you may use at once. `private_words` and `watch` are described under “private_words and watch in lab.json”. `colors` chooses the color scheme of the app: `"current"` (Current neutral, the default), `"slate"` (Night slate), `"oak"` (Lamp and oak) or `"desk"` (Lit desk, a light page in a dark frame). `lab.json` is read again when it changes; only a new port needs a restart.

### Running without Codex

Set `"family": "claude"` for the Writer, the Herald and the owl in `cast.json`, with a Claude model in their `settings`, and add the second model to `lab.json`:

```json
"second_model": {"family": "claude", "model": "claude-opus-5-6"}
```

The second model makes the two calls that belong to no character: the reading check for open flags before a launch, and the second derivation of the equations of a report file. Without the key it is ChatGPT through Codex. `model` may be left out; it is then `claude-opus-5-6` for Claude, and the default of Codex for ChatGPT. The Herald's family also decides who writes the morning briefing. `lab doctor` then shows Codex as “not used”.

## The screen

The top bar shows “Research Lab” and the project name, and a character with an exclamation mark when something needs you: with more than one item it opens the list, each with what it is, when, where it leads, and Dismiss (which takes it off the list and decides nothing). An item that did not finish also has “Have it finished”: the app writes a message from what the Lab recorded (the work entry, its page, the rule run and its log, the job and its report, or the cluster job) and sends it to the Archmage as yours, at once or after his current turn. The item then leaves the list and is kept for a day in the folded group “Handed to the Archmage” (in `state/needs.json`); it cannot be handed twice, and a request from an agent of the Lab is refused. Two open items for the same approval show as one, the newest. An item that waited for a launch clears when the experiment is launched by any route, a failed run that was started again clears when the second run succeeds, and items older than a day are folded. The Herald's news are grouped by question or experiment and by hour, newest first, with “Mark all read”. It shows the faces of agents that are working now, with a thin progress bar and a count of jobs on the machines, and tells you when the next job ends. Then come five portraits: the Herald for news and machine state, the Archmage for chat with the main agent, the Librarian and the Arithmancer (two of the three advisors, each with a state line and a quiet count of things to discuss; the Duelist is not in the bar), and the owl for questions about a page. A selected passage offers four choices under it: “Ask the owl”, “Discuss with the Arithmancer”, “Ask the Librarian”, and “Test this with the Duelist”.

The left panel is a map of the project, for finding and returning to pages; what needs you stays in the bar. From the top:

- **Search pages** (keys `/` and `f`): keeps the rows of every tab whose title contains what you type; Enter, or the last row “Search inside all pages for …”, searches the text of every page;
- a row of tabs, the chosen one joined to the card under it: **Now** (at most five experiments in flight today: declared ready, waiting for your approval, running, scored today and not yet audited; the tab is there only when there is one), **Investigations**, **Experiments** (by day, newest first, with a link to the day's diary), **Findings** and **Library**. The badge on Investigations counts the suggested investigations waiting for you;
- the **Investigations** tab: one entry per investigation, with nothing to unfold. Each entry shows the investigation's color square (hollow while suggested, gray when closed), its name, and a line with its status, its number of experiments and, if any, how many things wait for you. Entries with something waiting come first, then open, suggested and closed ones. A click opens the investigation's page, whose map leads to the experiments; the current page's investigation is highlighted. One row, “Not in an investigation yet”, leads to the experiments outside any;
- at the bottom, always in view, **Settings**: the cast, the rules and guide, reviews and cards, open items and the other pages of the Lab.

The tab that opens is the one of the page you read (on an experiment page, Investigations or Experiments, whichever you used last); `?tab=<name>` chooses one and `?find=<text>` opens the search with that text.

Each experiment has a mark of one shape per state: a filled diamond for waiting for your approval, an open diamond for declared ready, a half-filled circle for running, a ring with a dot for ran and not scored, a dot for scored, a circle with a check for audited, a triangle for problems found by the audit, a cross for a failed start command, a dashed ring for not started. A small dot after the title means the page changed since you last opened it in this browser (a review ruled, a correction was added, it was scored); a red dot means a reviewer ruled `flag` or `return` since. A folded group shows the strongest mark of what it holds. In the Experiments tab, the day of the page you read is open; the others stay as you folded them. Folds and what you have opened are kept in the browser's local storage.

While a drawer is wider than narrow, and on a narrow screen, the panel folds to a strip of icons (the search, the tabs, the settings); it opens over the page when you point at it or click a mark.

Every drawer has three sizes, stepped through by its button and by Alt+W: narrow, half the window (the page stays beside it, and can be scrolled and selected), and full (Escape goes back to the size before). In full, an advisor's threads have a column of their own and the conversation keeps a readable line length. Each drawer remembers its size in the browser; the Arithmancer starts at half, the others narrow. Each chat also has an address of its own, `/chat/archmage`, `/chat/owl`, `/chat/<advisor id>` and `/chat/<advisor id>/<thread>`, which shows it as a page for a second tab or monitor and stays live; “Own tab ↗” in the drawer's header opens it. The owl's conversation belongs to one tab, so a new tab starts it empty.

Formulas are written as `\( ... \)` and `\[ ... \]` in pages and in chats; the server keeps them through Markdown and KaTeX renders them.

A page may end with a list under a heading that starts with “Words used” (one item per term: the term in bold, a colon, the definition). The server folds the list into “Words used on this page · N”, and the app marks the first use of each term in every section with a dotted underline; hovering, moving to it with the keyboard, or tapping it shows the definition in a small pop-up. Headings, links, code, formulas, figures and captions are not marked.

Home has three sections. “Where things stand” and “Needs your attention” are read from `lab/pages/index.md`; “What changed recently” shows the newest eight rows of the table in `lab/pages/experiments/index.md`. Under “Needs your attention” one quiet line names what the Archmage suggested about questions and is not yet confirmed.

`/cast` shows all characters by tier (the main agent, the advisors, the workers, the reviewers, the voices) and who calls whom. `/cast/<id>` shows one character: what it does now, cost (runs, time, tokens, dollars where known), history with “useful / not useful” verdicts, lessons, instruction, settings, and, for a reviewer or a Hand, a “Summon” box. An advisor's page also lists your threads with the advisor, the things the advisor wants to discuss, and the consultations others asked for.

`/machines` shows every machine on one page and jobs that finished on a cluster today. A job is flagged when it used less than about a third of what it asked for.

A message box rises from the bottom when the Herald judges a message worth interrupting for.

Under each reply in the Archmage chat, one line unfolds into what happened in that turn: what he read, each step the Lab refused, each helper he sent with how it ended and why it was started. A red shield with a count on his portrait marks refused steps in the running turn or the latest reply. A working face in the bar has a corner mark: “A” when the Archmage sent it, “§” when a rule started it.

The Archmage sends work longer than about a minute to the Lab as a job: `python3 lab/tools/send.py hand "<name>" '<brief>'` (options `--model`, `--task`, `--minutes`; default limit 60 minutes) returns a job id, and the Archmage's turn ends. `send.py continue <job id> '<message>'` resumes the same Hand, `send.py list` lists jobs, and `send.py status <job id>` shows a finished job's report. The Lab runs each job as a Hand of its own, up to 4 at once; more wait their turn. Each job has the same guard as a Hand started inside a turn: any git step that commits, pushes, stages or throws work away is refused. In the chat, a box above the message field shows each job with a Stop button (press twice), and a message written during a turn waits, with a Remove button, until it ends. When a job ends, the Lab wakes the Archmage with the Hand's final report. Jobs are kept in `state/rules.json` (kind "job"), their events in `state/jobs/<id>.jsonl` and their reports in `state/jobs/<id>.md`.

Each experiment page starts with the state of the experiment (bars written, Judge: may launch, seen by you, running, scored, audited), the stored start command, the open flags that apply to its script, a note when it asks for more than the card of its family says is needed, the estimated end of a running run, and a run that a reviewer returned, in amber, with who returned it and why. Below are its reviews with their rulings and links to the reports in the experiment's folder (`time.md`, `resources.md`, `protocol.md`, `audit.md`). When a launch waits for you, the page shows the bars and the setup or what changed in them, the command that will run, and the button “I have seen these: start it”.

A link to an experiment page, on any page, carries a small mark: a check when the Tracker audited it and ruled `fine`, “not yet audited” when it was scored and not audited, and “audit found problems” when she ruled `flag` or `return`. Pages scored before the Lab kept a record of runs carry no mark.

## An experiment, from page to audit

The Lab starts the reviewers of an experiment by itself, by rules, without a turn of the chat. In the bar, a face that a rule started carries a gold “§”, and the rule is named.

1. A Hand writes the page with its Bars and Setup sections and declares it ready with the command that starts the run: `python lab/tools/experiment.py ready <folder> --where <machine> --minutes <expected length> -- <command>`. The command returns at once.
2. The Judge rules first, on the Bars and Setup sections as they are now. Each ruling lists blocking points, which hold the launch, and notes to fix, which do not. On "not yet", the rule "the Judge ruled not yet" sends a Hand that fixes the blocking points without changing a bar and runs `ready --again`. It may lower the nodes, cores, graphics cards, memory or time limit when the Judge asks for it, and writes on the page what it changed and why; it stops as "stuck" for any raise, another machine or partition, or a change of a bar. At most three rounds per experiment and day; after the third, a further "not yet" makes the experiment "stuck", with one item for you. One fixer at a time: no round starts while a Hand sent with `send.py hand --page <folder>` about the same experiment waits or runs.
3. At `ready`, the Lab looks for open flags of similar scripts in two ways: by use in the code (the script is the flagged file, or it runs the flagged function, directly or through what it calls; `tools/callgraph.py` follows the calls) and by one fast call of the second model (`second_model` in `lab.json`) that reads the script. A flag that is only in a file the script imports, and not in the code it runs, is listed as such and holds nothing; so is one where the calls cannot be followed ("could not tell"). A flag that applies and would save 10 minutes or more holds the launch until `experiment.py flag <id> fixed "<what changed>"` or `experiment.py flag <id> notnow "<reason>" --page <folder>`. The machine request is compared with the card of the script's family; more than about twice what the card says is shown and holds nothing.
4. You are asked only after the Judge has ruled "may launch" on the current text. Then the approve control appears and one item "ready for your approval" is raised. Until then the page says "waiting for the Judge". You approve the bars and the cost, once. The cost is the machine and the expected minutes given to `ready`, plus what the Setup's machine lines ask for: the machine named first, partition, nodes, cores, graphics cards, memory and time limit. These are read from the first sentence of each line, leaving out remarks in parentheses. A request that only gets cheaper keeps the approval: the same machine and partition, and every quantity (nodes, cores, graphics cards, memory, time limit, expected minutes) the same or lower, each read as one number on both sides; `experiment.py status` then says what went down, for example "memory 64 → 16 GB; the approval of 17.12.2026 still covers it". A change to a bar, any quantity higher or not read on either side, or another machine or partition cancels the approval. The page then lists exactly what changed, old value then new value, and one item "approval cancelled" says so. Other corrections of the Setup or of the page need a new ruling from the Judge, not a new approval. If your approval is the last thing missing, pressing the button starts it. Only your own click approves: the endpoint refuses a request from any process the Lab started or that carries the Lab's agent environment (read from `/proc` by the port of the request, on Linux), and one without the one-time token that the server writes only into the page it serves to a browser. The only other route is the override, `experiment.py launch <folder> --force "<reason>"`, which is recorded and shown on the page in amber; when a start command is stored, the Lab then starts that command itself, exactly as at its own launch.
5. The rule “an experiment is running” queues the Clockwright at once and the Vaultwarden about three minutes later (or after a tenth of the expected length, when that is longer). The Clockwright records an estimate of the end, which “next ends” in the bar then uses, and writes `time.md`; the Vaultwarden writes `resources.md`. Both keep the card of the family up to date.
6. If either rules `return`, nothing is stopped. For a run expected to take under an hour, the Lab starts a turn of the Archmage with the reason and the estimated saving, marked as started by a rule; for a longer run, or one of unknown length, it waits for you. A run that is launched again with `experiment.py relaunch <folder> -- <command>` keeps its bars and its approval.
7. When a run ends (its start command exits under `--until-exit`, or `experiment.py end <folder>` is called), the rule “a run has ended” starts a Hand on the strongest model with the brief `lab/pages/guide/briefs/scoring.md`, which you can edit: it fetches the results named in the Record section, fills Results by computation, scores each bar “holds”, “fails” or “not decidable” with its number, writes the Reading with the Writer, never touches Bars, Setup or the expectations, and records `experiment.py score <folder>`. A run that ended with an error is reported, not scored. The rule “after scoring” then queues the Judge, who compares the scored bars with the bars as stored at your approval, and the Tracker, who traces every number to its file.

A rule run is one run of Claude Code for one reviewer (`claude -p <request> --agent review-<id>`), in the project's top folder, in the permission mode `auto`, with the model set on the reviewer's page. At most three run at once and the rest wait; the queue is `lab/state/rules.json` and survives a restart of the server: a run is its own process, and the check before each of its steps runs a copy of `app/guard.py` made when the server starts, with a Python that outlives the server. A run that passes its time limit (15 to 25 minutes, by reviewer; 60 for the scoring Hand) is stopped and recorded as “ran out of time”. A run that ends without a ruling is started once more; why it failed is written in words on the entry, and the output of recent failed runs is kept in `lab/state/rules/<id>.failed.jsonl`. Each is logged on the reviewer's page with its time, tokens, and cost.

## Open items, the morning briefing and the daily log

The Chatelaine keeps `lab/pages/open-items.md`: a short text, then one block per item in a fixed form (id, what, where, raised, next, who, line, state; see the top of `tools/chatelaine.py`). The Lab shows it grouped by question and by who must act. She looks each morning (`chatelaine_morning` in `lab.json`, default 07:00; a Lab started later looks at the start) and when asked (the button on her page, or `lab/tools/chatelaine.py ask`), as a rule run that may write only her page and the section “Needs your attention” of the home page. Items open for more than seven days are put to you once a day on `/open-items/old`: do it now (a request in the Archmage's chat), drop it, or keep it until a date. After her look the Herald writes the morning briefing (`/briefing`, the first page you see that day; kept by date in `lab/state/briefings/`), organized by question; without Codex a plain list is shown and says so. In the evening (`chatelaine_evening`, default 19:00) the facts of the day are gathered from the records into `lab/state/chatelaine/facts-<date>.md`, and the Writer writes `lab/pages/log/<date>.md` from them; a log page written by hand is kept and the text is added under “Added by the Lab”.

## Investigations

An investigation is several experiments that lead to a conclusion: a short name ("The lean over long plans") and a main question with a question mark; it is how experiments are remembered. It was called a "question" until 1.12.2026, and "question" now belongs to experiments only. (The code, `lab/lines.json`, `line.py`, its `--question` option, the `Line:` row and the address `/line/<id>` still call it a line.) Each investigation has an id, a title (its name), its question in one or two sentences, a state (proposed, open or closed, shown as suggested, confirmed or closed), the findings page that holds its current answer, and dates. They are kept in one file, `lab/lines.json`, in Git; a new project has none.

Every experiment page names its investigation in a row under its title, `Line: [<title>](/line/<id>)`, and rarely a second one in a row `Also: ...`. A line above an experiment's title links to its investigation and, where the experiment sits on that investigation's map, to its round or lane, then names its chip, with arrows at the right to the previous and next experiment in map order; the row is what counts.

The Archmage suggests, you decide. `python3 lab/tools/line.py propose "<title>" --question "..."` suggests a new investigation, `line.py assign <experiment folder> <question id> [--also <question id>]` suggests a page for one, `line.py close-proposal <question id> "<reason>"` suggests closing one, `line.py merge <id to keep> <id to fold in> --why "..."` folds one suggested investigation into another (both must still be suggested; the old address leads to the merged page) (in these commands “question” still names the investigation), and `line.py list` prints them. The tool writes only `lab/lines.json`; the Archmage may run it in his chat. Each suggestion appears in the panel marked “Suggested” and as the quiet line on Home.

`/line/<id>` shows an investigation. When it has a page written by hand, `lab/pages/investigations/<id>.md` (the form is in the guide, `investigations.md`), that page comes first: the name, the main question in large type, the conclusion so far with its status, a short background, the map of how it narrowed down (a row per round; chips crossed out, survived, not settled or next; a chip opens its experiments with the first sentence of each answer), what is still open and what next; everything below is then in one fold, “All experiments and flags of this investigation”, and `lab/run.sh --check` warns where the page leaves its form, misses an experiment of the investigation, or is older than a scoring. Without such a page it shows: its question in full; what we currently believe (the lead of its findings page, with a link); its experiments as a table (what each asked, how it ended, its state, its audit); what is open (experiments in flight, open flags on its experiments, the items of `pages/open-items.md` that link to one of its pages); the threads with the advisors opened from one of its pages; and the Duelist's reports that name one of its pages. On a suggested question the buttons are **Confirm** (it becomes confirmed, and the Lab writes the `Line:` rows into its pages) and **Decline** (it disappears, and its pages go back to “not in an investigation yet”); on a suggestion to close, **Close this investigation** and **Keep it open**; on a page suggested for a confirmed investigation, **Confirm** and **Decline** beside it. You can also rename an investigation and change its question, move a page under another investigation, and close or open one again there. `/line/` lists every investigation.

## Cards

A card is kept per family of similar scripts, under `lab/pages/cards/<family>.md`, with `<family>.json` beside it for what a program reads. The reviewers write the text (where the time goes, what was tried); the Lab adds three tables under it: the flags of the family with their state, what its runs need, and its runs with the expected and the actual length. A flag has an id, a state (`open`, `fixed`, or `not now` with a reason), what it is, where it was seen, one sentence on how to recognize it elsewhere, and the saving per run. The json file is written only through `experiment.py` (`flag add`, `flag <id> fixed|notnow`, `needs`, `family`).

## Commits

The `/commit` page lets the owner review a proposed commit and choose what to include. It shows the repository, branch, short commit hash, changed files, and diffs. Files that are large, untracked in a new folder, or appear to contain results or data start unticked. The owner can edit the commit message and select files. When the owner presses Commit, the Lab stages only the ticked files and uses the message shown on the page. The Lab adds no line to that message. The page offers a separate push button after a commit, when the commit has not reached its upstream branch.

A worker can prepare a proposal with `commit.py`. This stores the proposal and asks the Builder to review its code files. The Builder records findings for the owner; he does not make the commit. On a day with no proposal, the Lab can run the Builder in the evening if code changed that day. An agent the Lab starts cannot run the Git steps that commit, push, or stage files.

Each experiment launch stores a record of the command, working folder, machine, time, commit and branch, uncommitted files, and a diff in `lab/state`. It also records package versions and the experiment’s approved Setup, or the Setup shown on the page if no approval was stored.

## The advisors

The Librarian, the Arithmancer and the Duelist are advisors: they can be consulted at any time, talked with over several messages, and keep work that grows over time. The Librarian keeps the Library, the Arithmancer the notation page, and the Duelist the list of proposed runs. They also serve as reviewers: the Librarian checks citations, the Arithmancer checks proofs, and the Duelist tests conclusions. A reviewer is started to check and report, then is done.

The bar shows the Librarian and Arithmancer (not the Duelist, who is reached from her page and from a selection) with a short state line and a count of open things to discuss. Click a portrait to open its drawer. The drawer has a box for a new thread, the list of things to discuss, and the owner’s threads, newest first; archived threads are folded away. Each thread has its own conversation and can be renamed, archived, or restored. Selecting text on any page offers choices to ask the owl, discuss it with the Arithmancer, ask the Librarian, or test it with the Duelist. The advisor choices open a new thread with the selection quoted and the page named.

You can ask an advisor from anywhere with `python3 lab/tools/ask.py librarian|arithmancer|duelist "<question>"`. Add `--depth shelf|search|survey` to set the Librarian’s depth, `--page <page>` to name a page, or `--by <who>` to say who is asking. The command sends the question through the running Lab and waits up to 540 seconds by default. If the answer takes longer, it prints the thread id; use `ask.py <advisor> --thread <id>` to print the answer later.

The list to discuss holds questions for the owner without interrupting. Add an item with `python3 lab/tools/discuss.py add <librarian|arithmancer> "<title>" --about "<what, with the material>"`. The item appears on the advisor’s page and in the drawer. Choosing it opens a new thread with the material as the first message. Mark it done with the page’s “Done” button or `python3 lab/tools/discuss.py done <id>`.

The Librarian works at three depths. From the shelf, he uses the Library and project files without the web. At search depth, he searches the web himself or sends one or two Searchers. At survey depth, he sends several Searchers and ends with a page in the Library. His claims are marked read when he opened the work or its note and can quote a passage, or from memory when they are leads rather than facts. A Searcher is the Librarian’s helper for one question (the subagent type `searcher`, on a small model). It reads and searches the web, changes nothing, and returns for each claim the passage and the full citation; it does not invent references. It has no shell, so the server announces it in the list of background work, as the amber Hand with a corner mark “L”. Only the Librarian can send one.

The Librarian can report that a work already does something we thought was new with `python3 lab/tools/library.py found "<work>" --does "<what it does that we thought was new>"`. After the Herald judges the report, the server marks it “now” and “needs you”, whatever she wrote. When “may interrupt me” is off for the Librarian, the report is kept for later and still marked “needs you”.

## The Writer in a chat

The control "Talk with the Writer about this page", at the top of experiment, finding and investigation pages, opens the chat drawer on the page's newest open thread or a new one. Threads are kept in `state/advisors/writer.json` and listed on `/cast/writer`; the Writer also has a portrait in the bar. Each turn runs Claude Code with the tools that only read (Read, Grep, Glob), whatever model family his entry names, with `guide/briefs/writer_chat.md`, `guide/writer.md` and `guide/writing.md` as his instruction.

A proposed rewording appears as a card: the old and new text with changed words marked, and buttons "Place on the page" and "Not this". Nothing changes on disk until you place it. The Lab then replaces the passage if it occurs exactly once in the file, is in a `.md` file under `lab/pages/`, outside `guide/` and outside the Bars and Setup sections of an experiment's `index.md`, adds no number (dates count), and leaves headings, figure blocks and snippet includes unchanged. Otherwise the card shows the refusal and nothing is placed.

Once placed, the card shows the time and an Undo, which restores the old passage if the new one is unchanged. Placing and undoing are recorded as the owner's acts in the list of work and the Writer's log. On a short page, a word-limit warning after placing is shown on the card.

## Checks in rounds: the Scribe, the Arithmancer, the Duelist and the Painter

The Scribe checks watched files that name her, findings pages, and only the Reading section of a scored experiment page. She records mechanical fixes and judgment findings with `lab/tools/edit.py finding`. The Lab applies mechanical fixes to its own pages and shows each change with an Undo button; for a watched file outside the Lab pages, it prepares one diff for the owner to apply.

For each Scribe judgment finding, the Lab sends the passage to the Writer once with `lab/tools/write.py`, then has the Scribe check only the rewritten passages. A mechanical slip found on that second look is applied first. Remaining failures appear on `/text/<id>` with both versions and the Scribe’s notes, and go to the Herald as one quiet item. There is no third round.

The Arithmancer checks watched report files with displayed equations, findings pages with formulas, and scored experiment pages with displayed formulas outside the Bars. She records equations and notation disagreements with `lab/tools/edit.py equation` and `lab/tools/edit.py symbol`. For each equation in a watched report file, the Lab makes a read-only call of the second model for a second derivation; `/proof/<id>` shows the derivations and their verdict. An equation that cannot be confirmed reaches the owner as “needs you.”

The Duelist is queued when a surprising result is scored, when statements change on a findings page, and when result claims change in a watched report file. The automatic check tests up to three selected statements per run, each on its own, in one report; its request contains the claim text and page path and nothing of the reasoning of whoever wrote them. She writes her report as a page under `lab/pages/reviews/` and records each smallest run that would settle a rival explanation with `lab/tools/propose.py experiment`. The Duelist is an advisor whose chat can be opened from her page or a selection; `lab/tools/ask.py duelist` and `lab/tools/discuss.py add duelist` also work.

The Painter starts after a picture file or `fig.py` changes under the pages, after a Hand finishes figure work with a page, when a watched PDF is rebuilt, and on the app’s fixed tour after the app changes. She records findings with `lab/tools/look.py finding`, including the picture and region. A finding with one right answer on a scripted figure goes to a Hand once and then to the Painter for one more look; anything still failing goes to the owner. Findings about the Lab’s own screens and judgment findings go to the owner directly.

The reports appear at `/text/<id>`, `/proof/<id>`, and `/look/<id>`; they are kept in `lab/state/checks/` with the pictures beside them. On a Painter report, the owner can mark a finding “agreed” or “not a problem”; the latter needs a one-line reason, which the Lab adds to the figure guide and the Painter’s lessons. Proposals made with `lab/tools/propose.py experiment` appear at `/proposals` and go to the Archmage through the Herald. For changes to watched files outside the Lab pages, the owner’s “Apply this change to the file” button applies the prepared change once the check is finished.

## The Library and the notation page

The Library keeps one note for each work the Librarian has read, with an index that lists notes by topic. Each note records its citation, how it was read, what the work does and does not do, passages relied on, why it matters, and which project pages cite it. Use `python3 lab/tools/library.py check` to find notes that do not follow the required form; `lab check` reports them as NOTE lines, not problems.

The notation page, `lab/pages/guide/notation.md`, records each symbol, its meaning, its LaTeX form, and where it was settled. The Arithmancer can propose a row in a `notation` block in a reply. The block appears as a card with an Adopt button. Adopt adds the row or replaces the row with the same LaTeX form; the card then shows what the page said before. The Arithmancer cannot write the file herself.

## private_words and watch in lab.json

The `private_words` list in `lab.json` is checked before an advisor’s WebSearch or WebFetch call. The check looks for listed entries in the query, address, or question, without regard to case or accents. It also matches an entry made of several words when those words are joined by `-`, `_`, `+`, `.`, or `%20`. If `lab.json` cannot be read, web calls are refused. This check catches listed words, not meaning: unpublished text without any listed word is not caught.

The `watch` list names project files to watch and cast characters to start when they change. Each entry has a `glob`, a path or pattern from the project top folder; `who`, a list of cast ids or names such as `scribe`, `arithmancer`, `duelist`, or `painter`; and a `reason`. Entries that name the same file are merged. The Lab also watches findings pages: the Scribe checks them, the Arithmancer checks them when they have a formula, the Duelist checks changed statements, and the Librarian checks pages that cite something. It watches picture files and `fig.py` under the pages, except under `assets/`, `reviews/`, `library/`, `guide/`, and `cards/`. A changed file queues its checks after it has stayed unchanged for ten minutes. The first start with this code counts the watched files as seen, along with scores already recorded and Hand entries from that day, records the app version, and starts no tour. The Lab’s own fixes, undos, owner-applied changes, and Hand fixes count as seen. `screen_width` in `lab/lab.json` sets the width used for the Painter’s Chromium pictures; its default is 1500.

```json
{
 "private_words": ["Jane", "Doe", "jdoe", "My project"],
 "watch": [
  {"glob": "paper/related.tex", "who": ["citations"], "reason": "the related work cites other work"}
 ]
}
```

`lab init` writes both lists empty. Fill `private_words` before the Librarian's first search: your first name, family name and user name, the project's name, and any word that would identify unpublished work. The first look of a Lab folder only records how the files are and starts nothing; after that a file is taken once per change, also over a restart.

## The cast

| Character | Job | Runs on |
|---|---|---|
| The Archmage | Main agent, the one you talk with: plans, decides who does what, and checks what comes back | Claude, through Claude Code (`claude -p`); model set on his page, default: Claude Code’s default |
| The Librarian, the Arithmancer, the Duelist | The three advisors: anyone may ask them at any time; the Librarian keeps the Library, the Arithmancer the notation page, the Duelist the proposed runs; all three also check as reviewers (citation check, proof check, second opinion) | Claude, each a run of Claude Code of its own (`claude -p`) under its guard profile; model: the default, or set on its page |
| A Hand | A worker the Archmage sends for one piece of work: code, an experiment, a search, or a figure; several can work at once | Claude, a Claude Code subagent (`hand`); model: the session’s, or `opus` / `sonnet` / `haiku` set on its page |
| A Searcher | A helper the Librarian sends with one question: reads and searches the web, returns passages with their citations, changes nothing | Claude, a Claude Code subagent (`searcher`) with the tools Read, Grep, Glob, WebSearch, WebFetch; model `haiku` unless changed on its page |
| The Writer | Turns finished work into text for a page or a paper | Claude through `claude -p` with read-only tools, or ChatGPT through Codex (`codex exec`), as its entry in `cast.json` states; model and thinking effort set on its page. `write.py --by opus` or `--by chatgpt` chooses for one call |
| The Herald | Reads every message from an agent or a machine and decides whether to tell you now, later, or not at all | ChatGPT through Codex, or Claude through Claude Code (her family in `cast.json`) |
| The owl | Explains a page or a selected passage; her chat is not saved | ChatGPT through Codex, or Claude through Claude Code (her family in `cast.json`) |
| Eight reviewers | They read and report: The Builder (maintainability), The Clockwright (speed), The Vaultwarden (resources asked for and used), The Tracker (results audit), The Scribe (text against the writing guide; the Lab applies her mechanical fixes), The Chatelaine (open items), The Painter (how pages, figures and the report's PDF look), and The Judge (experiment protocol) | Claude, each a Claude Code subagent (`review-<id>`); model set as for a Hand |

A round portrait frame marks a character that runs on ChatGPT; a square frame, one that runs on Claude.

## Where a project’s data lives

All project data lives inside the project, in the Lab folder, called `lab/` here.

In Git:

- `lab/lab.json` holds the name, port, machines, `private_words`, `watch`, `colors`, `second_model`, and for commits `commit_large_file_mb` (default 1), `builder_evening` (default `"18:00"`) and `report_dir`. `lab/cast.json` holds the characters’ names, jobs, portraits, colors, files, and settings. `lab/lines.json` holds the questions and the assignments not yet confirmed.
- `lab/pages/` contains `index.md`, `findings/`, `experiments/`, `log/`, `reviews/` (reports and `reviews/briefs/`), `cards/` (one card per family of similar scripts, with its `.json`), `library/` (the Librarian's index and notes), and `guide/` (rules for writing, figures, animations, and experiments; `what-matters.md`; `writer.md`; `notation.md`; `guide/briefs/` instructions for the Archmage, Hand, Herald, owl, Librarian, Arithmancer, and the Writer's chat; `guide/lessons/` with one file per character).
- `lab/tools/work.py`, `write.py`, `experiment.py`, `commit.py`, `ask.py`, `discuss.py`, `library.py`, `line.py`, `send.py`, `nbfig.py`, `_lab.py`, and `lab/lab` are thin wrappers that find the app. `lab/template.json` records which files came from the template and is used by `lab update`.
- `.claude/agents/*.md` contains agent definitions; `CLAUDE.md` contains the marked block.

Not in Git:

- `lab/state/` contains the log of every run (`state/log/<id>.jsonl`), the Archmage chat, the Herald’s judgments, the list of background work, today’s news, the queue of rule runs (`state/rules.json`), the advisors' threads (`state/advisors/<id>.json`), the list of things to discuss (`state/discuss.json`), what the watch rule has seen (`state/watch.json`), the port of the running server (`state/server.json`), the state of the experiments (`state/experiments.json`), the checks in rounds with their pictures (`state/checks/`), the text of watched files as last seen (`state/watch_text/`), the proposals for runs (`state/proposals.json`), the task and sources of each draft of the Writer (`state/writer_sources.json`), the output of each start command the Lab ran (`state/experiments/<folder>/run.log`) and the diff kept at each launch (`launch-<time>.diff` beside it), the commit proposal and the last commit made from the page (`state/commit.json`), the Builder's findings (`state/builder.json`), and `state/lab_home`.
- `state/lab_home` holds the absolute path of your copy of the app; `lab init`, `lab update`, and `lab serve` write it. The wrappers look first at the environment variable `RESEARCH_LAB_HOME`, then at this file. A colleague who clones the project runs `<their research-lab>/lab serve <project>/lab` once, or sets `RESEARCH_LAB_HOME`.
- The app repository holds no project data.
- Agents call this from the project root to show background work: `python lab/tools/work.py start "<name>" --who <id>` (and `done`, `fail`, `wait`). To ask the Writer, they call `python lab/tools/write.py "<task>" --from <files> --out <draft>`. When a source is an experiment page that was scored and not yet audited, the returned text begins with one line that names it; that line is a note for whoever places the text and does not go on the page (the Scribe's rewrites take it off, and the page check warns when one is left on an experiment page, as it does for a paragraph that stands twice and a second "Corrections" heading).
- Each run keeps who started it (`--sent-by you|archmage|rule`, set by itself for work started from the chat), why (`--because`), and the page it concerns (`--page`). A review ends with `--ruling` (`fine`, `flag`, `return`; before a launch the Judge rules `may launch` or `not yet`) and `--reason`. It also leaves a note for the owner: `--verdict` (at most 6 words), `--effect` (one sentence, at most 25 words and 2 numbers), `--todo` (at most 15 words, or `Nothing.`) and `--level` (`fine`, `next` for a habit to change later, `result` when the result or its conclusion is touched); `tools/ownernote.py` checks the limits, and notes written afterwards for older records are kept in `state/notes/review-notes.json` by run id.
- An experiment is declared ready with `python lab/tools/experiment.py ready <folder of its page> --where <machine> --minutes <expected length> -- <command>`. The Judge rules first, and a Hand answers each "not yet" for at most three rounds a day before the experiment becomes stuck. After `may launch` you approve the bars and the cost once (a repeat with the same bars and cost needs no new approval), and the Lab then starts it unless an open flag holds it. The other verbs, all listed at the top of `tools/experiment.py`, are `ready <folder> --again` (ready again with the same command, machine and minutes), `stuck` (a Hand marks the experiment stuck when a blocking point can only be met by changing a bar, raising the cost or changing the machine), `launch` (records a launch by hand under the same conditions; `--force "<reason>"` overrides them and is shown in amber on the page), `relaunch`, `end`, `score`, `status`, `approved`, `estimate`, `family`, `needs`, and `flag` (`flag add`, `flag <id> fixed`, `flag <id> notnow`, `flag list`, and `flag edit <id>`, with which a reviewer corrects the text, the saving, the place or the recognition sentence of a recorded flag; the earlier values are kept).

## Changing an instruction, a lesson, a setting

You can change these from the character’s page `/cast/<id>` or by editing the files. A change is used from the next run, with no restart.

An instruction is a Markdown file: `lab/pages/guide/briefs/<name>.md` (the Librarian's and the Arithmancer's are `librarian.md` and `arithmancer.md`; the Duelist's stays `reviews/briefs/skeptic.md`), `lab/pages/guide/writer.md`, `lab/pages/reviews/briefs/<id>.md`, or, for a Searcher, its agent definition. The rules for all reviewers are in `reviews/briefs/common.md`. The Herald also follows `lab/pages/guide/what-matters.md`; edit it first because it is a default.

A lesson is one dated line in `lab/pages/guide/lessons/<id>.md`, read before every run. A row of the history has a button, “make a lesson of this”.

Settings include the model and thinking effort for ChatGPT characters, the Writer, the Herald and the owl, the model, the permission mode, and “May do the work himself” for the Archmage, the model for Hands and reviewers (the `model:` line of the agent definition), and “may interrupt me”. They are kept in `lab/cast.json` and the agent definitions.

The guide pages are defaults to edit: writing, figures, animations, and experiments, including where jobs may run.

## Replacing the portraits

Portraits come with the app as square WebP files in four sizes: `app/assets/cast/<name>-64.webp`, `-128`, `-256`, and `-512`. Pages load the smallest file that is large enough and the next size on a dense screen.

`<name>` is the `portrait` field in `cast.json`. A Hand also has one picture per kind of work: `hand_blue` (code), `hand_green` (experiment), `hand_amber` (search), `hand_violet` (figure), and `hand_white` (other).

To use your own portraits, put square pictures (JPEG, PNG, or WebP, at least 512 pixels for all sizes) named `<name>.<ext>` in a folder, then run:

```sh
lab/lab portraits <folder>
```

This writes the sizes into `lab/pages/assets/cast/`; the project’s pictures replace the app’s pictures with the same name. It needs ImageMagick. A picture is never enlarged; a picture that is not square is skipped.

To replace the pictures that come with the app, run `research-lab/lab portraits --app <folder>`.

In a Markdown page, write:

```md
![owl](../assets/cast/owl.webp){: width="72"}
```

The Lab sends the fitting size.

## Keeping a project up to date

`research-lab/lab update <project root> [--dir lab]` refreshes the agent definitions (keeping each `model:` line) and the block in `CLAUDE.md`, and lists the template files that changed in the app since the project took them. It changes nothing else.

To take one listed file as the template has it, run `research-lab/lab update <project root> --take pages/guide/figures.md`.

## What it may do on your machine

- The server listens on 127.0.0.1 only. It refuses a request whose Host or Origin header is not 127.0.0.1 or localhost, so a page of another website cannot use it. It has no password: anyone who can use your account on the computer can use it.
- The Archmage chat runs Claude Code in the project repository without a person approving each step, using the permission mode set on his page (default `auto`; also `acceptEdits` or `plan`). By default, the app gives each run a check, `app/guard.py`, that allows him to read and search files; start a Hand, reviewer, `Explore`, or `Plan`; and run `lab/tools/work.py`, `lab/tools/write.py` (with `--out` only under `lab/state/drafts/`), `lab/tools/ask.py` (a question to an advisor), `lab/tools/line.py` (suggested questions, which write only `lab/lines.json`), `lab/tools/send.py` (a job for a Hand, which the Lab runs on its own, with the same guard as any rule run), `git status`, `git log`, `git diff`, `git show`, `ls`, or `pwd`. Each command must be one plain command, with no pipe, redirection, second command, variable, or wildcard. Any other step of his own is refused before it runs and counted in the history on his page; if Claude Code does not load the check, the app stops the run before his first step. The `May do the work himself` setting is off by default; turning it on lets him change files, run commands, and use machines over SSH; the Git steps that only the owner takes stay refused. The app does not change project or user Claude Code settings.
- Advisors search the web through Claude Code’s WebSearch and WebFetch tools. What they search for and the addresses they open leave the machine. Before each of these calls, and before what a Searcher is told, the guard looks for the entries of `private_words` (in the query, the address and the question) and refuses the call when it finds one. It checks words, not meaning: unpublished text that contains none of the listed words is not caught, and the advisors' instruction is the only rule against sending it.
- Each advisor run has a guard profile that allows listed actions and refuses other actions. If the guard cannot read a call, does not know the profile, or fails, the call is refused; if Claude Code did not load the guard, the run stops before its first step.
- The Librarian’s profile allows: reading files; searching them with `grep`, `rg`, `find`, `cat`, `head`, `tail`, `wc` (Claude Code 2.1.3xx has no search tool of its own); WebSearch and WebFetch; starting a Searcher (and the helper `web-fetch`, through which that version of Claude Code opens a web page for a session) and no other helper; writing Markdown files inside `lab/pages/library/`; and running `lab/tools/library.py`, `discuss.py`, `ask.py`, `work.py`, `git status`, `git log`, `git diff`, `git show`, `ls`, `pwd`, each as one plain command. The calls of his helpers are checked too: a Searcher can only read, search the web and hand back its report.
- The Arithmancer’s profile allows reading and searching files and running `lab/tools/discuss.py`, `ask.py`, `work.py`, `edit.py` (which records what she finds in a check and changes no text) and the same read-only commands. It allows no edits, no web, and no helpers.
- The Duelist’s profile allows reading and searching files and running `lab/tools/discuss.py`, `ask.py`, `work.py`, `propose.py` and the same read-only commands. It allows no edits, no web, and no helpers; in a run that a rule started she may also write her report under `lab/pages/reviews/`.
- When a rule starts an advisor for a check, the run is `claude -p --agent review-citations` (or `review-proof`, `review-skeptic`) under the same profile, which then also allows writing Markdown files under `lab/pages/reviews/`, `date`, and the Lab's page check.
- A consultation started with `lab/tools/ask.py` is such a run too. The tool itself only talks to the server on 127.0.0.1.
- An advisor’s run uses Claude Code in permission mode `auto` under its guard profile. What an advisor or Searcher reads goes to Anthropic through Claude Code.
- On the owner’s click on a line's page, the server writes `lab/lines.json` and the `Line:` and `Also:` rows of experiment pages (nothing else of a page). On the owner’s click or a tool’s call, the server writes `lab/pages/guide/notation.md` when a notation row is adopted, and files under `lab/state/` for threads, the list to discuss, what the watch rule has seen, and `server.json` with the port.
- The server writes fixes to Lab pages, the owner’s applied changes to watched files outside the Lab pages, and, when the owner marks a Painter finding “not a problem,” a dated line in `lab/pages/guide/figures.md` under “Learned from reviews” and in the Painter’s lessons. It also writes check records and other state under `lab/state/`.
- The Painter’s page pictures come from headless Chromium at `screen_width` and are cut into pieces 1100 pixels high with ImageMagick. For a PDF, `pdftoppm` makes pictures at 80 dpi for at most 40 pages; without `pdftoppm`, the PDF is skipped with a note.
- For a watched report file, the second derivation makes one high-effort, read-only call of the second model per equation in an empty temporary folder. The call receives the text up to and including the equation, limited to the last 40 000 characters, and the notation page, limited to 12 000 characters. It does not receive the Arithmancer’s derivation. If the command line of the second model is unavailable, the Lab skips this step and says so on the proof page. The step was designed as a check by a different model family; on Claude it is a fresh, separate call of the same family as the Arithmancer, which is a weaker form of independence.
- The Herald and the owl, when their family is "chatgpt", send text to OpenAI through Codex: the page you ask about, the messages of agents, and other files of the project that Codex decides to read (page text and sometimes code). The Writer sends its task, the files named for it and other files of the project that it decides to read to Anthropic through Claude Code when its entry in `cast.json` has the family "claude" (or with `--by opus`), and to OpenAI through Codex when the family is "chatgpt" (or with `--by chatgpt`). With the family "claude", the owl sends the page you ask about, the Herald the messages of agents, and both the files they decide to read, to Anthropic through Claude Code. The second model sends what its two calls hold to OpenAI or to Anthropic, by its family. All of them run read-only: they cannot change a file.
- **The Lab starts experiment commands.** A command that an agent registered for an experiment of this project with `experiment.py ready` or `relaunch` is run by the server, exactly as stored, from the top of the project, without a person approving that step: one quoted string through `bash -c`, several words as they are. It runs only after the Judge's ruling and your approval of the page's Bars and Setup, where the panel shows the command; a command that changes after that approval is shown to you again. A page that repeats an approved one with the same bars and setup needs no approval, so its command runs without being shown first. The command is read from `lab/state/experiments.json` and never from a web request; the approve button sends only the marks of the text you saw. Whatever the command does on your machines, the Lab does not limit.
- The Lab starts reviewers by itself, by rules (see “An experiment, from page to audit”, and the rule “something that cites was changed”): each is a run of Claude Code in the permission mode `auto`. Reviewers started by rules run under the `open` profile, which allows everything except the refused Git steps; the three advisors run under their own profiles. The Scribe, the Painter and the Hand that fixes a figure run under `open`; what the Scribe finds is applied by the server, not by her. A reviewer can read and write files and run commands; the Clockwright may run small timing tests on a copy of a script. A turn of the Archmage that the Lab starts after a `return` runs under the guard like any other turn.
- Before a launch, one call of the second model reads the experiment's script, with the sentences of the open flags, to say which flags apply. It is read-only.
- Hands and reviewers are also Claude Code subagents started by the Archmage. Within the permission mode, they can read and change files, run commands, and use machines over SSH without a person approving each step, except the Git steps that only the owner takes. What they read goes to Anthropic through Claude Code.
- Every 90 seconds each configured machine is asked over SSH, with one read-only command (`nvidia-smi`, `ps`, `free` on a box; `squeue`, `sinfo`, `sacct` on a cluster). Nothing is started or stopped there by the app.
- The app writes only: files a character’s entry in `cast.json` names (instructions, lessons, agent definitions), the settings in `cast.json`, the cards under `lab/pages/cards/` (through `experiment.py`), `lab/pages/guide/notation.md` (when you press Adopt), `lab/lines.json` and the `Line:` rows of experiment pages (through `line.py` and the buttons of a line's page), and files under `lab/state/`; and, when you press Commit or Push, the commit and the push of the project's repository. Hands and reviewers can write anything their permission mode allows.
- When the owner presses the buttons on the commit page, the server runs `git add`, `git commit`, and `git push` for exactly the ticked files and the current branch’s upstream. It never uses force or adds a line to the commit message.
- Every run the Lab starts is checked by `app/guard.py`, which refuses Git steps that commit, push, stage files, or throw work away. A string check cannot catch a script or imported program it does not read, words assembled at run time, or Git configuration changed earlier by other means.
- At each launch, `experiment.py` runs read-only Git commands and one Python call to read package versions. It stores the diff under `lab/state`.
- The pages load fonts from Google Fonts and the formula renderer KaTeX from cdn.jsdelivr.net, so the browser contacts these two sites.

## Checking that it works

`lab/lab check` renders every page and the page of every question, and reports broken links and missing pictures; a `Line:` row that names no question is noted. It ends with a line such as `45 pages checked, 0 problems`.

`lab/lab doctor` reports which tools are present (`uv`, `git`, `claude`, `codex` and whether it is signed in, `ssh`, Chromium, ImageMagick), whether the files named in `cast.json` exist, and whether each configured machine answers.

## Layout of this repository

- `lab` (`lab.py`) provides `init`, `update`, `serve`, `check`, `doctor`, and `portraits`.
- `app/server.py` is the server, in one file. `app/guard.py` is the check before each step of every run the Lab starts, with a profile per character; in every profile it first refuses the Git steps that only the owner takes. `app/assets/` contains `app.js`, `app.css` (every color of the app is a token at its top, with the four schemes), and `cast/` portraits.
- `tools/` contains `work.py`, `write.py`, `experiment.py` (the state of an experiment, what a launch needs, the record of what produced a run, and the verbs for flags and cards), `commit.py` (the changes of the repository in groups, the proposal, the two buttons, the Builder's findings), `rules.py` (the queue of rule runs), `send.py` (the Archmage's jobs for a Hand, kept in that queue), `ask.py` (a question to an advisor), `discuss.py` (the advisors' lists of things to discuss), `library.py` (the form of the Library's notes and the report of prior work), `cards.py` (cards, flags, and the two ways of finding a flag in a script), `line.py` (questions and the `Line:` rows of experiment pages), `cast.py` (registry, lessons, log), `project.py` (the Lab folder and `lab.json`), `nbfig.py` (figure helper), and `portraits.py`.
- `template/` contains what `lab init` copies into a project.

## License

License: not yet chosen.
