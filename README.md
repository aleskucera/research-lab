# Research Lab

Research Lab is a small local web app that keeps the working record of one research project in Markdown pages, a dashboard, and a cast of AI agents shown as characters. It also watches Linux machines with GPUs and Slurm clusters over SSH and shows the agents’ background work. One running instance serves exactly one project, with all project data in a “Lab folder” inside the project’s own Git repository; there is no build step, and a page is rendered when opened.

## Requirements

- Linux or macOS.
- `uv` to run the app and fetch its single Python package, the Markdown reader `markdown==3.7`.
- `git`.
- Optional: Claude Code, the `claude` command, signed in. It is needed for the Archmage chat, the two advisors (the Librarian and the Arithmancer) and the Librarian's Searchers, the Hands, and the reviewers, including the reviewers that the Lab starts by itself for an experiment.
- Optional: Codex, the `codex` command, signed in with a ChatGPT plan using `codex login`. It is needed for the owl, the Herald, and the Writer, and for the second look for open flags before a launch (without it, flags are looked for in the code only).
- Optional: SSH access by key to the machines to watch, using aliases from `~/.ssh/config`; no password prompt is possible.
- Optional: a Chromium browser on the command line, which the Painter uses to take pictures of pages; ImageMagick, only to make your own portraits.
- Without the optional parts, the Lab still runs. Without Codex, the owl says so in her chat, the Herald passes every message on unjudged (marked “not judged”), and the Writer tool ends with a message. Without Claude Code, the Archmage chat and the advisors' chats say so. A machine that does not answer is shown as not reachable.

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

`lab/lab serve` is the same as `research-lab/lab serve <project>/lab`. `--port N` overrides the port. The environment variable `LAB_DIR` can name the Lab folder instead of the argument.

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

The `project` field is the name shown in the bar next to “Research Lab”. `port` sets the port. `machines` may be empty, in which case the Lab shows no machines. Each machine has a `name` and may have a `label`, a short text shown in the app that defaults to the name. The `kind` is `box` for a Linux machine with `nvidia-smi`, or `slurm` for a Slurm cluster queried with `squeue`, `sinfo`, and `sacct` on its login node. The `ssh` aliases are tried in order. For Slurm, `partitions` specifies which partitions to report (all are reported if the field is left out), and the optional `gpu_cap` sets the most GPUs you may use at once. `private_words` and `watch` are described under “private_words and watch in lab.json”. `lab.json` is read again when it changes; only a new port needs a restart.

## The screen

The top bar shows “Research Lab” and the project name, search over every page (key `/`), and a character with an exclamation mark when something needs you. It shows the faces of agents that are working now, with a thin progress bar and a count of jobs on the machines, and tells you when the next job ends. Then come five portraits: the Herald for news and machine state, the Archmage for chat with the main agent, the Librarian and the Arithmancer (the two advisors, each with a state line and a quiet count of things to discuss), and the owl for questions about a page. A selected passage offers three choices under it: “Ask the owl”, “Discuss with the Arithmancer”, and “Ask the Librarian”.

The left navigation links to Home, Cast, Commit, Findings, Experiments, Log, Reviews, Cards, Library, and Guide.

Formulas are written as `\( ... \)` and `\[ ... \]` in pages and in chats; the server keeps them through Markdown and KaTeX renders them.

Home has three sections. “Where things stand” and “Needs your attention” are read from `lab/pages/index.md`; “What changed recently” shows the newest eight rows of the table in `lab/pages/experiments/index.md`.

`/cast` shows all characters by tier (the main agent, the advisors, the workers, the reviewers, the voices) and who calls whom. `/cast/<id>` shows one character: what it does now, cost (runs, time, tokens, dollars where known), history with “useful / not useful” verdicts, lessons, instruction, settings, and, for a reviewer or a Hand, a “Summon” box. An advisor's page also lists your threads with the advisor, the things the advisor wants to discuss, and the consultations others asked for.

`/machines` shows every machine on one page and jobs that finished on a cluster today. A job is flagged when it used less than about a third of what it asked for.

A message box rises from the bottom when the Herald judges a message worth interrupting for.

Under each reply in the Archmage chat, one line unfolds into what happened in that turn: what he read, each step the Lab refused, each helper he sent with how it ended and why it was started. A red shield with a count on his portrait marks refused steps in the running turn or the latest reply. A working face in the bar has a corner mark: “A” when the Archmage sent it, “§” when a rule started it.

Each experiment page starts with the state of the experiment (bars written, Judge: may launch, seen by you, running, scored, audited), the stored start command, the open flags that apply to its script, a note when it asks for more than the card of its family says is needed, the estimated end of a running run, and a run that a reviewer returned, in amber, with who returned it and why. Below are its reviews with their rulings and links to the reports in the experiment's folder (`time.md`, `resources.md`, `protocol.md`, `audit.md`). When a launch waits for you, the page shows the bars and the setup or what changed in them, the command that will run, and the button “I have seen these: start it”.

A link to an experiment page, on any page, carries a small mark: a check when the Tracker audited it and ruled `fine`, “not yet audited” when it was scored and not audited, and “audit found problems” when she ruled `flag` or `return`. Pages scored before the Lab kept a record of runs carry no mark.

## An experiment, from page to audit

The Lab starts the reviewers of an experiment by itself, by rules, without a turn of the chat. In the bar, a face that a rule started carries a gold “§”, and the rule is named.

1. A Hand writes the page with its Bars and Setup sections and declares it ready with the command that starts the run: `python lab/tools/experiment.py ready <folder> --where <machine> --minutes <expected length> -- <command>`. The command returns at once.
2. The rule “before an experiment starts” queues the Judge, who rules `may launch` or `not yet` on the Bars and Setup.
3. At `ready`, the Lab looks for open flags of similar scripts in two ways: by code (the script, or a file it imports, contains the flagged file or function) and by one fast Codex call that reads the script. A flag that applies and would save 10 minutes or more holds the launch until `experiment.py flag <id> fixed "<what changed>"` or `experiment.py flag <id> notnow "<reason>" --page <folder>`. The machine request is compared with the card of the script's family; more than about twice what the card says is shown and holds nothing.
4. When the Judge has ruled `may launch`, you have approved (or the page repeats an approved one with the same bars and setup), and no flag holds it, the Lab runs the stored command itself and records the launch. If your approval is the last thing missing, pressing the button starts it.
5. The rule “an experiment is running” queues the Clockwright at once and the Vaultwarden about three minutes later (or after a tenth of the expected length, when that is longer). The Clockwright records an estimate of the end, which “next ends” in the bar then uses, and writes `time.md`; the Vaultwarden writes `resources.md`. Both keep the card of the family up to date.
6. If either rules `return`, nothing is stopped. For a run expected to take under an hour, the Lab starts a turn of the Archmage with the reason and the estimated saving, marked as started by a rule; for a longer run, or one of unknown length, it waits for you. A run that is launched again with `experiment.py relaunch <folder> -- <command>` keeps its bars and its approval.
7. `experiment.py end <folder>` and `experiment.py score <folder>` record the end and the scoring. The rule “after scoring” queues the Judge, who compares the scored bars with the bars as stored at your approval, and the Tracker, who traces every number to its file.

A rule run is one run of Claude Code for one reviewer (`claude -p <request> --agent review-<id>`), in the project's top folder, in the permission mode `auto`, with the model set on the reviewer's page. At most three run at once and the rest wait; the queue is `lab/state/rules.json` and survives a restart of the server. A run that passes its time limit (15 to 25 minutes, by reviewer) is stopped and recorded as “ran out of time”. Each is logged on the reviewer's page with its time, tokens, and cost.

## Cards

A card is kept per family of similar scripts, under `lab/pages/cards/<family>.md`, with `<family>.json` beside it for what a program reads. The reviewers write the text (where the time goes, what was tried); the Lab adds three tables under it: the flags of the family with their state, what its runs need, and its runs with the expected and the actual length. A flag has an id, a state (`open`, `fixed`, or `not now` with a reason), what it is, where it was seen, one sentence on how to recognize it elsewhere, and the saving per run. The json file is written only through `experiment.py` (`flag add`, `flag <id> fixed|notnow`, `needs`, `family`).

## Commits

The `/commit` page lets the owner review a proposed commit and choose what to include. It shows the repository, branch, short commit hash, changed files, and diffs. Files that are large, untracked in a new folder, or appear to contain results or data start unticked. The owner can edit the commit message and select files. When the owner presses Commit, the Lab stages only the ticked files and uses the message shown on the page. The Lab adds no line to that message. The page offers a separate push button after a commit, when the commit has not reached its upstream branch.

A worker can prepare a proposal with `commit.py`. This stores the proposal and asks the Builder to review its code files. The Builder records findings for the owner; he does not make the commit. On a day with no proposal, the Lab can run the Builder in the evening if code changed that day. An agent the Lab starts cannot run the Git steps that commit, push, or stage files.

Each experiment launch stores a record of the command, working folder, machine, time, commit and branch, uncommitted files, and a diff in `lab/state`. It also records package versions and the experiment’s approved Setup, or the Setup shown on the page if no approval was stored.

## The advisors

The Librarian and the Arithmancer are advisors: they can be consulted at any time, talked with over several messages, and keep work that grows over time. The Librarian keeps the Library, and the Arithmancer keeps the notation page. They also serve as reviewers: the Librarian checks citations, and the Arithmancer checks proofs. A reviewer is started to check and report, then is done.

The bar shows the Librarian and Arithmancer with a short state line and a count of open things to discuss. Click a portrait to open its drawer. The drawer has a box for a new thread, the list of things to discuss, and the owner’s threads, newest first; archived threads are folded away. Each thread has its own conversation and can be renamed, archived, or restored. Selecting text on any page offers choices to ask the owl, discuss it with the Arithmancer, or ask the Librarian. The advisor choices open a new thread with the selection quoted and the page named.

You can ask an advisor from anywhere with `python3 lab/tools/ask.py librarian|arithmancer "<question>"`. Add `--depth shelf|search|survey` to set the Librarian’s depth, `--page <page>` to name a page, or `--by <who>` to say who is asking. The command sends the question through the running Lab and waits up to 540 seconds by default. If the answer takes longer, it prints the thread id; use `ask.py <advisor> --thread <id>` to print the answer later.

The list to discuss holds questions for the owner without interrupting. Add an item with `python3 lab/tools/discuss.py add <librarian|arithmancer> "<title>" --about "<what, with the material>"`. The item appears on the advisor’s page and in the drawer. Choosing it opens a new thread with the material as the first message. Mark it done with the page’s “Done” button or `python3 lab/tools/discuss.py done <id>`.

The Librarian works at three depths. From the shelf, he uses the Library and project files without the web. At search depth, he searches the web himself or sends one or two Searchers. At survey depth, he sends several Searchers and ends with a page in the Library. His claims are marked read when he opened the work or its note and can quote a passage, or from memory when they are leads rather than facts. A Searcher is the Librarian’s helper for one question (the subagent type `searcher`, on a small model). It reads and searches the web, changes nothing, and returns for each claim the passage and the full citation; it does not invent references. It has no shell, so the server announces it in the list of background work, as the amber Hand with a corner mark “L”. Only the Librarian can send one.

The Librarian can report that a work already does something we thought was new with `python3 lab/tools/library.py found "<work>" --does "<what it does that we thought was new>"`. After the Herald judges the report, the server marks it “now” and “needs you”, whatever she wrote. When “may interrupt me” is off for the Librarian, the report is kept for later and still marked “needs you”.

## The Library and the notation page

The Library keeps one note for each work the Librarian has read, with an index that lists notes by topic. Each note records its citation, how it was read, what the work does and does not do, passages relied on, why it matters, and which project pages cite it. Use `python3 lab/tools/library.py check` to find notes that do not follow the required form; `lab check` reports them as NOTE lines, not problems.

The notation page, `lab/pages/guide/notation.md`, records each symbol, its meaning, its LaTeX form, and where it was settled. The Arithmancer can propose a row in a `notation` block in a reply. The block appears as a card with an Adopt button. Adopt adds the row or replaces the row with the same LaTeX form; the card then shows what the page said before. The Arithmancer cannot write the file herself.

## private_words and watch in lab.json

The `private_words` list in `lab.json` is checked before an advisor’s WebSearch or WebFetch call. The check looks for listed entries in the query, address, or question, without regard to case or accents. It also matches an entry made of several words when those words are joined by `-`, `_`, `+`, `.`, or `%20`. If `lab.json` cannot be read, web calls are refused. This check catches listed words, not meaning: unpublished text without any listed word is not caught.

The optional `watch` list names project files to watch and who to start if a matching file changes. Each entry has a `glob`, a path or pattern from the project top folder; `who`, the cast ids to start; and a `reason`. A changed file queues a rule run after it has stayed unchanged for ten minutes. For a Lab page, only the Librarian is queued, and only if the page cites something. Pages under `library/`, `reviews/`, `guide/`, `cards/`, and `assets/` are not watched.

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
| The Librarian, the Arithmancer | The two advisors: anyone may ask them at any time; the Librarian keeps the Library, the Arithmancer the notation page; both also check as reviewers (citation check, proof check) | Claude, each a run of Claude Code of its own (`claude -p`) under its guard profile; model: the default, or set on its page |
| A Hand | A worker the Archmage sends for one piece of work: code, an experiment, a search, or a figure; several can work at once | Claude, a Claude Code subagent (`hand`); model: the session’s, or `opus` / `sonnet` / `haiku` set on its page |
| A Searcher | A helper the Librarian sends with one question: reads and searches the web, returns passages with their citations, changes nothing | Claude, a Claude Code subagent (`searcher`) with the tools Read, Grep, Glob, WebSearch, WebFetch; model `haiku` unless changed on its page |
| The Writer | Turns finished work into text for a page or a paper | ChatGPT, through Codex (`codex exec`); model and thinking effort set on its page |
| The Herald | Reads every message from an agent or a machine and decides whether to tell you now, later, or not at all | ChatGPT, through Codex |
| The owl | Explains a page or a selected passage; her chat is not saved | ChatGPT, through Codex |
| Nine reviewers | They read and report, and change nothing: The Builder (maintainability), The Clockwright (speed), The Vaultwarden (resources asked for and used), The Tracker (results audit), The Scribe (text against the writing guide), The Chatelaine (open items), The Duelist (second opinion on a conclusion), The Painter (how pages and figures look), and The Judge (experiment protocol) | Claude, each a Claude Code subagent (`review-<id>`); model set as for a Hand |

A round portrait frame marks a character that runs on ChatGPT; a square frame, one that runs on Claude.

## Where a project’s data lives

All project data lives inside the project, in the Lab folder, called `lab/` here.

In Git:

- `lab/lab.json` holds the name, port, machines, `private_words`, `watch`, and for commits `commit_large_file_mb` (default 1), `builder_evening` (default `"18:00"`) and `report_dir`. `lab/cast.json` holds the characters’ names, jobs, portraits, colors, files, and settings.
- `lab/pages/` contains `index.md`, `findings/`, `experiments/`, `log/`, `reviews/` (reports and `reviews/briefs/`), `cards/` (one card per family of similar scripts, with its `.json`), `library/` (the Librarian's index and notes), and `guide/` (rules for writing, figures, animations, and experiments; `what-matters.md`; `writer.md`; `notation.md`; `guide/briefs/` instructions for the Archmage, Hand, Herald, owl, Librarian, and Arithmancer; `guide/lessons/` with one file per character).
- `lab/tools/work.py`, `write.py`, `experiment.py`, `commit.py`, `ask.py`, `discuss.py`, `library.py`, `nbfig.py`, `_lab.py`, and `lab/lab` are thin wrappers that find the app. `lab/template.json` records which files came from the template and is used by `lab update`.
- `.claude/agents/*.md` contains agent definitions; `CLAUDE.md` contains the marked block.

Not in Git:

- `lab/state/` contains the log of every run (`state/log/<id>.jsonl`), the Archmage chat, the Herald’s judgments, the list of background work, today’s news, the queue of rule runs (`state/rules.json`), the advisors' threads (`state/advisors/<id>.json`), the list of things to discuss (`state/discuss.json`), what the watch rule has seen (`state/watch.json`), the port of the running server (`state/server.json`), the state of the experiments (`state/experiments.json`), the output of each start command the Lab ran (`state/experiments/<folder>/run.log`) and the diff kept at each launch (`launch-<time>.diff` beside it), the commit proposal and the last commit made from the page (`state/commit.json`), the Builder's findings (`state/builder.json`), and `state/lab_home`.
- `state/lab_home` holds the absolute path of your copy of the app; `lab init`, `lab update`, and `lab serve` write it. The wrappers look first at the environment variable `RESEARCH_LAB_HOME`, then at this file. A colleague who clones the project runs `<their research-lab>/lab serve <project>/lab` once, or sets `RESEARCH_LAB_HOME`.
- The app repository holds no project data.
- Agents call this from the project root to show background work: `python lab/tools/work.py start "<name>" --who <id>` (and `done`, `fail`, `wait`). To ask the Writer, they call `python lab/tools/write.py "<task>" --from <files> --out <draft>`. When a source is an experiment page that was scored and not yet audited, the returned text begins with one line that names it.
- Each run keeps who started it (`--sent-by you|archmage|rule`, set by itself for work started from the chat), why (`--because`), and the page it concerns (`--page`). A review ends with `--ruling` (`fine`, `flag`, `return`; before a launch the Judge rules `may launch` or `not yet`) and `--reason`.
- An experiment is declared ready with `python lab/tools/experiment.py ready <folder of its page> -- <command>`, and the Lab starts it when the Judge has ruled `may launch`, you have approved its Bars and Setup (a repeat with the same bars and setup needs no new approval), and no open flag holds it. `launch` records a launch by hand under the same conditions; `--force "<reason>"` overrides them and is shown on the page. The other verbs are `relaunch`, `end`, `score`, `status`, `approved`, `estimate`, `family`, `needs`, and `flag`. The file `tools/experiment.py` lists them all at its top.

## Changing an instruction, a lesson, a setting

You can change these from the character’s page `/cast/<id>` or by editing the files. A change is used from the next run, with no restart.

An instruction is a Markdown file: `lab/pages/guide/briefs/<name>.md` (the two advisors' are `librarian.md` and `arithmancer.md`), `lab/pages/guide/writer.md`, `lab/pages/reviews/briefs/<id>.md`, or, for a Searcher, its agent definition. The rules for all reviewers are in `reviews/briefs/common.md`. The Herald also follows `lab/pages/guide/what-matters.md`; edit it first because it is a default.

A lesson is one dated line in `lab/pages/guide/lessons/<id>.md`, read before every run. A row of the history has a button, “make a lesson of this”.

Settings include the model and thinking effort for ChatGPT characters, the model, the permission mode, and “May do the work himself” for the Archmage, the model for Hands and reviewers (the `model:` line of the agent definition), and “may interrupt me”. They are kept in `lab/cast.json` and the agent definitions.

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
- The Archmage chat runs Claude Code in the project repository without a person approving each step, using the permission mode set on his page (default `auto`; also `acceptEdits` or `plan`). By default, the app gives each run a check, `app/guard.py`, that allows him to read and search files; start a Hand, reviewer, `Explore`, or `Plan`; and run `lab/tools/work.py`, `lab/tools/write.py` (with `--out` only under `lab/state/drafts/`), `lab/tools/ask.py` (a question to an advisor), `git status`, `git log`, `git diff`, `git show`, `ls`, or `pwd`. Each command must be one plain command, with no pipe, redirection, second command, variable, or wildcard. Any other step of his own is refused before it runs and counted in the history on his page; if Claude Code does not load the check, the app stops the run before his first step. The `May do the work himself` setting is off by default; turning it on lets him change files, run commands, and use machines over SSH; the Git steps that only the owner takes stay refused. The app does not change project or user Claude Code settings.
- Advisors search the web through Claude Code’s WebSearch and WebFetch tools. What they search for and the addresses they open leave the machine. Before each of these calls, and before what a Searcher is told, the guard looks for the entries of `private_words` (in the query, the address and the question) and refuses the call when it finds one. It checks words, not meaning: unpublished text that contains none of the listed words is not caught, and the advisors' instruction is the only rule against sending it.
- Each advisor run has a guard profile that allows listed actions and refuses other actions. If the guard cannot read a call, does not know the profile, or fails, the call is refused; if Claude Code did not load the guard, the run stops before its first step.
- The Librarian’s profile allows: reading files; searching them with `grep`, `rg`, `find`, `cat`, `head`, `tail`, `wc` (Claude Code 2.1.3xx has no search tool of its own); WebSearch and WebFetch; starting a Searcher (and the helper `web-fetch`, through which that version of Claude Code opens a web page for a session) and no other helper; writing Markdown files inside `lab/pages/library/`; and running `lab/tools/library.py`, `discuss.py`, `ask.py`, `work.py`, `git status`, `git log`, `git diff`, `git show`, `ls`, `pwd`, each as one plain command. The calls of his helpers are checked too: a Searcher can only read, search the web and hand back its report.
- The Arithmancer’s profile allows reading and searching files and running `lab/tools/discuss.py`, `ask.py`, `work.py` and the same read-only commands. It allows no edits, no web, and no helpers.
- When a rule starts an advisor for a check, the run is `claude -p --agent review-citations` (or `review-proof`) under the same profile, which then also allows writing Markdown files under `lab/pages/reviews/`, `date`, and the Lab's page check.
- A consultation started with `lab/tools/ask.py` is such a run too. The tool itself only talks to the server on 127.0.0.1.
- An advisor’s run uses Claude Code in permission mode `auto` under its guard profile. What an advisor or Searcher reads goes to Anthropic through Claude Code.
- On the owner’s click or a tool’s call, the server writes `lab/pages/guide/notation.md` when a notation row is adopted, and files under `lab/state/` for threads, the list to discuss, what the watch rule has seen, and `server.json` with the port.
- The owl, the Herald, and the Writer send text to OpenAI through Codex: the page you ask about, the messages of agents, the files named for the Writer, and other files of the project that Codex decides to read (page text and sometimes code). Codex runs read-only: these three cannot change a file.
- **The Lab starts experiment commands.** A command that an agent registered for an experiment of this project with `experiment.py ready` or `relaunch` is run by the server, exactly as stored, from the top of the project, without a person approving that step: one quoted string through `bash -c`, several words as they are. It runs only after the Judge's ruling and your approval of the page's Bars and Setup, where the panel shows the command; a command that changes after that approval is shown to you again. A page that repeats an approved one with the same bars and setup needs no approval, so its command runs without being shown first. The command is read from `lab/state/experiments.json` and never from a web request; the approve button sends only the marks of the text you saw. Whatever the command does on your machines, the Lab does not limit.
- The Lab starts reviewers by itself, by rules (see “An experiment, from page to audit”, and the rule “something that cites was changed”): each is a run of Claude Code in the permission mode `auto`. Reviewers started by rules run under the `open` profile, which allows everything except the refused Git steps; the two advisors run under their own profiles. A reviewer can read and write files and run commands; the Clockwright may run small timing tests on a copy of a script. A turn of the Archmage that the Lab starts after a `return` runs under the guard like any other turn.
- Before a launch, one Codex call reads the experiment's script, with the sentences of the open flags, to say which flags apply. It is read-only.
- Hands and reviewers are also Claude Code subagents started by the Archmage. Within the permission mode, they can read and change files, run commands, and use machines over SSH without a person approving each step, except the Git steps that only the owner takes. What they read goes to Anthropic through Claude Code.
- Every 90 seconds each configured machine is asked over SSH, with one read-only command (`nvidia-smi`, `ps`, `free` on a box; `squeue`, `sinfo`, `sacct` on a cluster). Nothing is started or stopped there by the app.
- The app writes only: files a character’s entry in `cast.json` names (instructions, lessons, agent definitions), the settings in `cast.json`, the cards under `lab/pages/cards/` (through `experiment.py`), `lab/pages/guide/notation.md` (when you press Adopt), and files under `lab/state/`; and, when you press Commit or Push, the commit and the push of the project's repository. Hands and reviewers can write anything their permission mode allows.
- When the owner presses the buttons on the commit page, the server runs `git add`, `git commit`, and `git push` for exactly the ticked files and the current branch’s upstream. It never uses force or adds a line to the commit message.
- Every run the Lab starts is checked by `app/guard.py`, which refuses Git steps that commit, push, stage files, or throw work away. A string check cannot catch a script or imported program it does not read, words assembled at run time, or Git configuration changed earlier by other means.
- At each launch, `experiment.py` runs read-only Git commands and one Python call to read package versions. It stores the diff under `lab/state`.
- The pages load fonts from Google Fonts and the formula renderer KaTeX from cdn.jsdelivr.net, so the browser contacts these two sites.

## Checking that it works

`lab/lab check` renders every page and reports broken links and missing pictures. It ends with a line such as `45 pages checked, 0 problems`.

`lab/lab doctor` reports which tools are present (`uv`, `git`, `claude`, `codex` and whether it is signed in, `ssh`, Chromium, ImageMagick), whether the files named in `cast.json` exist, and whether each configured machine answers.

## Layout of this repository

- `lab` (`lab.py`) provides `init`, `update`, `serve`, `check`, `doctor`, and `portraits`.
- `app/server.py` is the server, in one file. `app/guard.py` is the check before each step of every run the Lab starts, with a profile per character; in every profile it first refuses the Git steps that only the owner takes. `app/assets/` contains `app.js`, `app.css`, and `cast/` portraits.
- `tools/` contains `work.py`, `write.py`, `experiment.py` (the state of an experiment, what a launch needs, the record of what produced a run, and the verbs for flags and cards), `commit.py` (the changes of the repository in groups, the proposal, the two buttons, the Builder's findings), `rules.py` (the queue of rule runs), `ask.py` (a question to an advisor), `discuss.py` (the advisors' lists of things to discuss), `library.py` (the form of the Library's notes and the report of prior work), `cards.py` (cards, flags, and the two ways of finding a flag in a script), `cast.py` (registry, lessons, log), `project.py` (the Lab folder and `lab.json`), `nbfig.py` (figure helper), and `portraits.py`.
- `template/` contains what `lab init` copies into a project.

## License

License: not yet chosen.
