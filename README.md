# Research Lab

Research Lab is a small local web app that keeps the working record of one research project in Markdown pages, a dashboard, and a cast of AI agents shown as characters. It also watches Linux machines with GPUs and Slurm clusters over SSH and shows the agents’ background work. One running instance serves exactly one project, with all project data in a “Lab folder” inside the project’s own Git repository; there is no build step, and a page is rendered when opened.

## Requirements

- Linux or macOS.
- `uv` to run the app and fetch its single Python package, the Markdown reader `markdown==3.7`.
- `git`.
- Optional: Claude Code, the `claude` command, signed in. It is needed for the Archmage chat, the Hands, and the reviewers.
- Optional: Codex, the `codex` command, signed in with a ChatGPT plan using `codex login`. It is needed for the owl, the Herald, and the Writer.
- Optional: SSH access by key to the machines to watch, using aliases from `~/.ssh/config`; no password prompt is possible.
- Optional: a Chromium browser on the command line, which the Painter uses to take pictures of pages; ImageMagick, only to make your own portraits.
- Without the optional parts, the Lab still runs. Without Codex, the owl says so in her chat, the Herald passes every message on unjudged (marked “not judged”), and the Writer tool ends with a message. Without Claude Code, the Archmage chat says so. A machine that does not answer is shown as not reachable.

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
 ]
}
```

The `project` field is the name shown in the bar next to “Research Lab”. `port` sets the port. `machines` may be empty, in which case the Lab shows no machines. Each machine has a `name` and may have a `label`, a short text shown in the app that defaults to the name. The `kind` is `box` for a Linux machine with `nvidia-smi`, or `slurm` for a Slurm cluster queried with `squeue`, `sinfo`, and `sacct` on its login node. The `ssh` aliases are tried in order. For Slurm, `partitions` specifies which partitions to report (all are reported if the field is left out), and the optional `gpu_cap` sets the most GPUs you may use at once. `lab.json` is read again when it changes; only a new port needs a restart.

## The screen

The top bar shows “Research Lab” and the project name, search over every page (key `/`), and a character with an exclamation mark when something needs you. It shows the faces of agents that are working now, with a thin progress bar and a count of jobs on the machines, and tells you when the next job ends. It also has the Herald for news and machine state, the Archmage for chat with the main agent, and the owl for questions about a page. To ask the owl about a passage, select it and press “Ask the owl”.

The left navigation links to Home, Cast, Findings, Experiments, Log, Reviews, and Guide.

Home has three sections. “Where things stand” and “Needs your attention” are read from `lab/pages/index.md`; “What changed recently” shows the newest eight rows of the table in `lab/pages/experiments/index.md`.

`/cast` shows all characters and who calls whom. `/cast/<id>` shows one character: what it does now, cost (runs, time, tokens, dollars where known), history with “useful / not useful” verdicts, lessons, instruction, settings, and, for a reviewer or a Hand, a “Summon” box.

`/machines` shows every machine on one page and jobs that finished on a cluster today. A job is flagged when it used less than about a third of what it asked for.

A message box rises from the bottom when the Herald judges a message worth interrupting for.

## The cast

| Character | Job | Runs on |
|---|---|---|
| The Archmage | Main agent, the one you talk with: plans, decides who does what, and checks what comes back | Claude, through Claude Code (`claude -p`); model set on his page, default: Claude Code’s default |
| A Hand | A worker the Archmage sends for one piece of work: code, an experiment, a search, or a figure; several can work at once | Claude, a Claude Code subagent (`hand`); model: the session’s, or `opus` / `sonnet` / `haiku` set on its page |
| The Writer | Turns finished work into text for a page or a paper | ChatGPT, through Codex (`codex exec`); model and thinking effort set on its page |
| The Herald | Reads every message from an agent or a machine and decides whether to tell you now, later, or not at all | ChatGPT, through Codex |
| The owl | Explains a page or a selected passage; her chat is not saved | ChatGPT, through Codex |
| Eleven reviewers | They read and report, and change nothing: The Builder (maintainability), The Clockwright (speed), The Vaultwarden (resources asked for and used), The Tracker (results audit), The Scribe (text against the writing guide), The Chatelaine (open items), The Duelist (second opinion on a conclusion), The Painter (how pages and figures look), The Judge (experiment protocol), The Arithmancer (proof check), and The Librarian (citation check) | Claude, each a Claude Code subagent (`review-<id>`); model set as for a Hand |

A round portrait frame marks a character that runs on ChatGPT; a square frame, one that runs on Claude.

## Where a project’s data lives

All project data lives inside the project, in the Lab folder, called `lab/` here.

In Git:

- `lab/lab.json` holds the name, port, and machines. `lab/cast.json` holds the characters’ names, jobs, portraits, colors, files, and settings.
- `lab/pages/` contains `index.md`, `findings/`, `experiments/`, `log/`, `reviews/` (reports and `reviews/briefs/`), and `guide/` (rules for writing, figures, animations, and experiments; `what-matters.md`; `writer.md`; `guide/briefs/` instructions for the Archmage, Hand, Herald, and owl; `guide/lessons/` with one file per character).
- `lab/tools/work.py`, `write.py`, `nbfig.py`, `_lab.py`, and `lab/lab` are thin wrappers that find the app. `lab/template.json` records which files came from the template and is used by `lab update`.
- `.claude/agents/*.md` contains agent definitions; `CLAUDE.md` contains the marked block.

Not in Git:

- `lab/state/` contains the log of every run (`state/log/<id>.jsonl`), the Archmage chat, the Herald’s judgments, the list of background work, today’s news, and `state/lab_home`.
- `state/lab_home` holds the absolute path of your copy of the app; `lab init`, `lab update`, and `lab serve` write it. The wrappers look first at the environment variable `RESEARCH_LAB_HOME`, then at this file. A colleague who clones the project runs `<their research-lab>/lab serve <project>/lab` once, or sets `RESEARCH_LAB_HOME`.
- The app repository holds no project data.
- Agents call this from the project root to show background work: `python lab/tools/work.py start "<name>" --who <id>` (and `done`, `fail`, `wait`). To ask the Writer, they call `python lab/tools/write.py "<task>" --from <files> --out <draft>`.

## Changing an instruction, a lesson, a setting

You can change these from the character’s page `/cast/<id>` or by editing the files. A change is used from the next run, with no restart.

An instruction is a Markdown file: `lab/pages/guide/briefs/<name>.md`, `lab/pages/guide/writer.md`, or `lab/pages/reviews/briefs/<id>.md`. The rules for all reviewers are in `reviews/briefs/common.md`. The Herald also follows `lab/pages/guide/what-matters.md`; edit it first because it is a default.

A lesson is one dated line in `lab/pages/guide/lessons/<id>.md`, read before every run. A row of the history has a button, “make a lesson of this”.

Settings include the model and thinking effort for ChatGPT characters, the model and permission mode for the Archmage, the model for Hands and reviewers (the `model:` line of the agent definition), and “may interrupt me”. They are kept in `lab/cast.json` and the agent definitions.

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
- The Archmage chat runs Claude Code in the project’s repository without a person approving each step, in the permission mode set on his page. The default is `auto` (Claude Code’s automatic check approves his steps); the others are `acceptEdits` and `plan` (he reads and plans and changes nothing). He can read and change files, run commands, and use your machines over SSH, as you could.
- The owl, the Herald, and the Writer send text to OpenAI through Codex: the page you ask about, the messages of agents, the files named for the Writer, and other files of the project that Codex decides to read (page text and sometimes code). Codex runs read-only: these three cannot change a file.
- The Hands and reviewers are Claude Code subagents; what they read goes to Anthropic through Claude Code.
- Every 90 seconds each configured machine is asked over SSH, with one read-only command (`nvidia-smi`, `ps`, `free` on a box; `squeue`, `sinfo`, `sacct` on a cluster). Nothing is started or stopped there by the app.
- The app writes only: files a character’s entry in `cast.json` names (instructions, lessons, agent definitions), the settings in `cast.json`, and files under `lab/state/`. Agents can write anything their permission mode allows.
- The pages load fonts from Google Fonts and the formula renderer KaTeX from cdn.jsdelivr.net, so the browser contacts these two sites.

## Checking that it works

`lab/lab check` renders every page and reports broken links and missing pictures. It ends with a line such as `45 pages checked, 0 problems`.

`lab/lab doctor` reports which tools are present (`uv`, `git`, `claude`, `codex` and whether it is signed in, `ssh`, Chromium, ImageMagick), whether the files named in `cast.json` exist, and whether each configured machine answers.

## Layout of this repository

- `lab` (`lab.py`) provides `init`, `update`, `serve`, `check`, `doctor`, and `portraits`.
- `app/server.py` is the server, in one file. `app/assets/` contains `app.js`, `app.css`, and `cast/` portraits.
- `tools/` contains `work.py`, `write.py`, `cast.py` (registry, lessons, log), `project.py` (the Lab folder and `lab.json`), `nbfig.py` (figure helper), and `portraits.py`.
- `template/` contains what `lab init` copies into a project.

## License

License: not yet chosen.
