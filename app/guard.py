"""The check before every step of a character that the Lab runs as a conversation of its own.

The server (server.py: arch_run for the Archmage, adv_run for an advisor, rule_cmd for every rule run) starts
Claude Code with this file as a hook, for that one run only:

    python guard.py <project root> <Lab folder from the root> <notes file> [<profile>]

Claude Code runs it before every tool call of the session and gives it the call as JSON on standard input. A call made
by a subagent (a Hand, a reviewer, a Searcher) carries the field "agent_id"; a call made by the session itself does
not. Each profile is an allow-list: what is not on it is refused, and if the input cannot be read, the profile is not
known, or the check itself fails, the call is refused.

    archmage (the default)   his own calls: reading, searching, starting helpers, a few commands (the Lab's work.py,
                             write.py, ask.py, line.py and send.py among them). He does not do the work himself. Calls of his helpers pass untouched: they keep everything they could do.
    librarian                his own calls: reading and searching files, WebSearch and WebFetch, starting a Searcher
                             (subagent type "searcher"; also "web-fetch", through which Claude Code opens a web page)
                             and no other helper, searching files with grep, rg, find, cat, head, tail, wc, writing Markdown files inside
                             <Lab>/pages/library/, the Lab's tools (work.py, ask.py, discuss.py, library.py) and the
                             read-only git, ls and pwd. Calls of his helpers: reading, searching files and the web.
    arithmancer              her own calls: reading and searching files (also with grep, rg, find, cat, head, tail, wc), the Lab's tools (work.py, ask.py,
                             discuss.py, edit.py, which records what she finds in a check and changes no text, and notation.py, which
                             stores a change set of the notation page for the owner), the read-only git, ls and pwd; writing Markdown
                             drafts inside <Lab>/state/drafts/notation/ only. No other edits, no web, no helpers.
    duelist                  her own calls: reading and searching files (also with grep, rg, find, cat, head, tail, wc), the Lab's tools (work.py, ask.py,
                             discuss.py, propose.py), the read-only git, ls and pwd. No edits, no web, no helpers.
    librarian-check, arithmancer-check, duelist-check
                             the same for a run that a rule started, where the advisor writes a report as a reviewer:
                             in addition Markdown files inside <Lab>/pages/reviews/, `date`, and the Lab's page check.
    open                     everything, apart from the rule below: for a reviewer that a rule started, and for the
                             Archmage when "May do the work himself" is on.
    steward                  the Chatelaine's look: reading and searching files (also with grep, rg, find, cat, head,
                             tail, wc), the read-only git, ls, pwd and date, the Lab's tools work.py, chatelaine.py (check,
                             list), line.py list, commit.py status and experiment.py status, approved and flag list; writing
                             <Lab>/pages/open-items.md, and in <Lab>/pages/index.md only the section "Needs your attention".
                             No helpers, no web.

In every profile, and for the calls of every helper (a Hand, a reviewer, a Searcher), the steps of git that commit,
push, stage files, rewrite commits or throw work away are refused first (see "nobody but the owner commits" below):
the owner commits by pressing the button on the commit page, and an agent prepares a proposal with tools/commit.py.

What may leave the machine: in an advisor's run every WebSearch and WebFetch call, his own or a Searcher's, is read
first. It is refused when its query, address or question contains an entry of the list "private_words" of lab.json
(whole words, upper and lower case alike, accents ignored). If lab.json cannot be read, web calls are refused.

Ending with code 2 refuses the call, and what was written to standard error is shown to the agent. Every refusal is
also written to the notes file, which the server counts after the run. At the start of the session the same file gets
a line "armed": the server stops the run if that line is missing, since then Claude Code did not load the check.
"""
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse

# What the Archmage may call himself: reading, searching, planning, and starting or steering subagents.
READ = {"Read", "Grep", "Glob", "LS", "NotebookRead", "LSP", "WebFetch", "WebSearch", "ToolSearch", "ListAgents", "Skill"}
PLAN = {"TodoWrite", "TaskCreate", "TaskUpdate", "TaskList", "TaskGet", "EnterPlanMode", "ExitPlanMode", "AskUserQuestion", "StructuredOutput", "EndConversation"}
STEER = {"SendMessage", "TaskStop", "TaskOutput", "Yield", "BashOutput"}
AGENT = {"Agent", "Task"}
BUILTIN_AGENTS = {"Explore", "Plan"}   # they read and change nothing
GIT_READ = {"status", "log", "diff", "show"}
UNQUOTED_BAD = set(";&|<>()$`\\{}\n\r")
GLOB = set("*?[]")


def words(cmd):
    """The words of one plain shell command, as a list, and whether a word has an unquoted wildcard.
    None if the command holds anything a shell would act on: a second command, a pipe, a redirection, a variable,
    a substitution, a brace list, an escape."""
    out, cur, quote, started, glob = [], "", None, False, False
    for ch in cmd:
        if quote == "'":
            if ch == "'":
                quote = None
            else:
                cur += ch
        elif quote == '"':
            if ch == '"':
                quote = None
            elif ch in "$`\\":
                return None, False
            else:
                cur += ch
        elif ch in "'\"":
            quote, started = ch, True
        elif ch in " \t":
            if started:
                out.append(cur)
            cur, started = "", False
        elif ch in UNQUOTED_BAD or ord(ch) < 32:
            return None, False
        else:
            glob = glob or ch in GLOB
            cur += ch; started = True
    if quote:
        return None, False
    if started:
        out.append(cur)
    return out, glob


def inside(path, folder):
    return os.path.realpath(path).startswith(os.path.realpath(folder) + os.sep)


def bash(cmd, cwd, root, labrel):
    """None if the Archmage may run this command, else the reason he may not."""
    w, glob = words(cmd)
    if w is None:
        return "it is more than one plain command (a pipe, a redirection, a second command, a variable, a substitution or an escape)"
    if not w:
        return "it is empty"
    if w[0] in ("ls", "pwd"):
        return None
    if glob:
        return "it has a wildcard outside quotes"
    if w[0] == "git":
        if len(w) < 2 or w[1] not in GIT_READ:
            return "of git he may run only status, log, diff and show, with the word right after git"
        if any(a.startswith(("--ou", "--ext")) for a in w[2:]):
            return "that option of git writes a file or runs a program"
        return None
    if w[0] in ("python3", "python") and len(w) >= 2:
        tools = os.path.join(root, labrel, "tools")
        tool = os.path.realpath(os.path.join(cwd, w[1]))
        if tool in (os.path.realpath(os.path.join(tools, "work.py")), os.path.realpath(os.path.join(tools, "ask.py")), os.path.realpath(os.path.join(tools, "line.py")),
                    os.path.realpath(os.path.join(tools, "send.py"))):
            return None   # ask.py: a question to an advisor; line.py: suggestions on investigations (lines in the code), which the owner confirms; its only page write is merge moving the `Line:` row off a suggested one it folds away (it refuses confirmed ones); send.py: a job for a Hand, which the Lab runs on its own
        if tool == os.path.realpath(os.path.join(tools, "write.py")):
            drafts = os.path.join(root, labrel, "state", "drafts")
            for i, a in enumerate(w[2:], 2):
                if a == "--out":
                    out = os.path.join(cwd, w[i + 1]) if i + 1 < len(w) else ""
                    if not out or not inside(out, drafts) or not out.endswith((".md", ".txt")):
                        return f"the Writer's --out must be a .md or .txt file under {labrel}/state/drafts/ (or leave --out away and the text is printed)"
                elif a.startswith("--o"):
                    return "write the option as --out <file>"
            return None
    return "it is not one of the commands he may run"


def agent_types(root, labrel):
    """The subagent types of the cast that the Archmage may start (the Hand and the reviewers), from cast.json.
    A Searcher is not among them: only the Librarian sends Searchers, in a run where their searches are read first."""
    try:
        cast = json.load(open(os.path.join(root, labrel, "cast.json"), encoding="utf-8"))["cast"]
        return {c["subagent"] for c in cast if c.get("subagent") and c.get("kind") in ("worker", "reviewer")}
    except Exception:  # noqa: BLE001
        return set()


def judge(d, root, labrel):
    """("pass" | "allow" | "refuse", reason) for a call of the main agent."""
    name, inp = d.get("tool_name"), d.get("tool_input")
    inp = inp if isinstance(inp, dict) else {}
    if name in READ or name in PLAN or name in STEER:
        return "pass", ""
    if name in AGENT:
        t = inp.get("subagent_type")
        if isinstance(t, str) and t != "searcher" and (t in agent_types(root, labrel) or t in BUILTIN_AGENTS or t == "hand" or t.startswith("review-")):
            return "pass", ""
        return "refuse", f"he may start a Hand (subagent type \"hand\"), a reviewer (review-*), or Explore and Plan, which only read; not {t!r}"
    if name == "Bash":
        why = bash(str(inp.get("command") or ""), str(d.get("cwd") or root), root, labrel)
        return ("allow", "") if why is None else ("refuse", "this command is not allowed: " + why)
    return "refuse", f"the tool {name} changes things or is not on his list"


# ------------------------------------------------------------------ the advisors: the Librarian and the Arithmancer
ADV_READ = {"Read", "Grep", "Glob", "LS", "NotebookRead", "ToolSearch"}
WEB = {"WebSearch", "WebFetch"}
WRITE = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
HELPER = {"SubagentHandback"}   # how a helper delivers its report to the one who sent it
# Searching files is done with the shell in Claude Code 2.1.3xx (it has no Grep or Glob tool of its own), so an advisor
# may run these, each as one plain command. None of them writes; the options that would run a program are refused.
SEARCH = {"grep", "rg", "find", "cat", "head", "tail", "wc"}
SEARCH_BAD = {"find": ("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"), "rg": ("--pre", "--pre-glob", "--hostname-bin")}
# "web-fetch" is the helper through which Claude Code 2.1.3xx opens a web page for a session; its WebFetch call is read like any other.
ADVISOR = {"librarian": dict(name="the Librarian", does="he reads, searches and keeps the Library", web=True, helpers={"searcher", "web-fetch"}, write=("library",), tools=("work.py", "ask.py", "discuss.py", "library.py")),
           "arithmancer": dict(name="the Arithmancer", does="she reads, derives and proposes; the notation page is written by the Lab when the owner presses Adopt or Agree", web=False, helpers=set(), write=(),
                               drafts="state/drafts/notation", tools=("work.py", "ask.py", "discuss.py", "edit.py", "notation.py")),
           "duelist": dict(name="the Duelist", does="she reads, tests a claim and proposes the smallest run that would settle a rival; she changes no file and starts nothing", web=False,
                           helpers=set(), write=(), tools=("work.py", "ask.py", "discuss.py", "propose.py"))}
SEP = r"(?:\s|[+_.\-/]|%20)+"


def plainer(text):
    """Lower case, without accents: "Dvořák" and "dvorak" are the same word."""
    return "".join(ch for ch in unicodedata.normalize("NFKD", str(text)) if not unicodedata.combining(ch)).lower()


def strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from strings(v)


def private_word(inp, root, labrel):
    """The first entry of private_words (lab.json) that a web call contains, or None. Raises when lab.json cannot be
    read or the list is not a list of words: the caller then refuses the call."""
    words = json.load(open(os.path.join(root, labrel, "lab.json"), encoding="utf-8")).get("private_words") or []
    if not isinstance(words, list) or not all(isinstance(w, str) for w in words):
        raise ValueError("private_words is not a list of words")
    raw = " ".join(strings(inp))
    text = plainer(raw + " " + urllib.parse.unquote_plus(raw))
    for w in words:
        parts = [re.escape(p) for p in plainer(w).split()]
        if parts and re.search(r"(?<![a-z0-9])" + SEP.join(parts) + r"(?![a-z0-9])", text):
            return w.strip()
    return None


def web(inp, root, labrel):
    try:
        hit = private_word(inp, root, labrel)
    except Exception as e:  # noqa: BLE001
        return "refuse", f"the list of private words in {labrel}/lab.json could not be read ({e!r}), so nothing is sent out", "private"
    if hit:
        return "refuse", (f"this would send the private word \u201c{hit}\u201d out of the machine. Search by title, authors and technical terms only: "
                          "never the owner's name, the project's name or text of ours that is not published"), "private"
    return "allow", "", ""


def bash_advisor(cmd, cwd, root, labrel, p, check):
    """None if an advisor may run this command, else the reason not."""
    w, glob = words(cmd)
    if w is None:
        return ("it is more than one plain command (a pipe, a redirection, a second command, a variable, a substitution or an escape)"
                + ("; a text with a backslash or a dollar sign, such as a formula, must stand in single quotes" if "\\" in cmd or "$" in cmd else ""))
    if not w:
        return "it is empty"
    if w[0] in ("ls", "pwd"):
        return None
    if w[0] in SEARCH:
        bad = [a for a in w[1:] if a.split("=")[0] in SEARCH_BAD.get(w[0], ())]
        return f"the option {bad[0]} runs a program or changes files" if bad else None
    if glob:
        return "it has a wildcard outside quotes"
    if w[0] == "git":
        if len(w) < 2 or w[1] not in GIT_READ:
            return "of git only status, log, diff and show are allowed, with the word right after git"
        if any(a.startswith(("--ou", "--ext")) for a in w[2:]):
            return "that option of git writes a file or runs a program"
        return None
    real = lambda rel: os.path.realpath(os.path.join(root, labrel, rel))  # noqa: E731
    if w[0] in ("python3", "python") and len(w) >= 2 and os.path.realpath(os.path.join(cwd, w[1])) in [real("tools/" + t) for t in p["tools"]]:
        return None
    if check:   # a report is being written: the date, and the check of the pages
        if w[0] == "date" and all(a.startswith("+") for a in w[1:]):
            return None
        first = os.path.realpath(os.path.join(cwd, w[0]))
        if (first == real("lab") and w[1:] == ["check"]) or (first == real("run.sh") and w[1:] == ["--check"]):
            return None
    return "it is not one of the commands on the list"


def judge_advisor(d, root, labrel, profile):
    """("pass" | "allow" | "refuse", reason, kind of refusal) for a call in an advisor's run, his own or a helper's."""
    who, _, mode = profile.partition("-")
    p, check = ADVISOR[who], mode == "check"
    name, inp = d.get("tool_name"), d.get("tool_input")
    inp = inp if isinstance(inp, dict) else {}
    if name in WEB:
        return web(inp, root, labrel) if p["web"] else ("refuse", "the web is not on the list", "")
    if isinstance(d.get("agent_id"), str) and d["agent_id"]:   # a helper: a Searcher. It reads and searches, and changes nothing.
        return ("pass", "", "") if name in ADV_READ or name in PLAN or name in HELPER else ("refuse", f"a Searcher only reads and searches; the tool {name} is not on its list", "")
    if name in ADV_READ or name in PLAN or name in STEER:
        return "pass", "", ""
    if name in AGENT:
        t = inp.get("subagent_type")
        if isinstance(t, str) and t in p["helpers"]:
            return web(inp, root, labrel)   # what a helper is told becomes what it searches for: it is read like a search
        return "refuse", ("the only helpers are a Searcher (subagent type \"searcher\"), which reads and searches the web, and \"web-fetch\", which opens one web page" if p["helpers"] else "no helpers are on the list") + f"; not {t!r}", ""
    if name in WRITE:
        path = str(inp.get("file_path") or inp.get("notebook_path") or "")
        full = os.path.join(str(d.get("cwd") or root), path)
        folders = [os.path.join(root, labrel, "pages", f) for f in p["write"] + (("reviews",) if check else ())]
        if p.get("drafts"):   # the Arithmancer's drafts of the notation page, which tools/notation.py turns into a change set for the owner
            folders.append(os.path.join(root, labrel, p["drafts"]))
        if path and full.endswith(".md") and "." not in os.path.basename(full)[:-3] and any(inside(full, f) for f in folders):
            return "allow", "", ""
        where = " or ".join([f"{labrel}/pages/{f}/" for f in p["write"] + (("reviews",) if check else ())] + ([f"{labrel}/{p['drafts']}/"] if p.get("drafts") else []))
        return "refuse", (f"only Markdown files inside {where} may be written, with no decimal point in the name" if where else "no file may be changed"), ""
    if name == "Bash":
        why = bash_advisor(str(inp.get("command") or ""), str(d.get("cwd") or root), root, labrel, p, check)
        return ("allow", "", "") if why is None else ("refuse", "this command is not allowed: " + why, "")
    return "refuse", f"the tool {name} is not on the list", ""


# ------------------------------------------------------------------ the Chatelaine: her page, and one section of the home page
ATTENTION = "Needs your attention"


def outside_section(text, head=ATTENTION):
    """The text of a page without the section `## <head>` (its heading kept): what she may not change."""
    m = re.search(rf"^## +{re.escape(head)}[ \t]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return text if not m else text[:m.start(1)] + "\0" + text[m.end(1):]


def steward_write(d, root, labrel):
    """None when this change of a file is hers to make, else the reason."""
    name, inp = d.get("tool_name"), d.get("tool_input") if isinstance(d.get("tool_input"), dict) else {}
    path = os.path.realpath(os.path.join(str(d.get("cwd") or root), str(inp.get("file_path") or inp.get("notebook_path") or "")))
    items, home = os.path.realpath(os.path.join(root, labrel, "pages", "open-items.md")), os.path.realpath(os.path.join(root, labrel, "pages", "index.md"))
    if path == items and name in ("Write", "Edit", "MultiEdit"):
        return None
    if path != home or name not in ("Write", "Edit", "MultiEdit"):
        return f"she may change only {labrel}/pages/open-items.md and the section \"{ATTENTION}\" of {labrel}/pages/index.md"
    try:
        cur = open(home, encoding="utf-8").read()
    except OSError:
        return f"{labrel}/pages/index.md could not be read"
    if name == "Write":
        new = str(inp.get("content") or "")
    else:
        new = cur
        for e in (inp.get("edits") if name == "MultiEdit" else [inp]) or []:
            old_s, new_s = str(e.get("old_string") or ""), str(e.get("new_string") or "")
            if not old_s or old_s not in new:
                return "the text to replace is not in the page as it is now"
            new = new.replace(old_s, new_s) if e.get("replace_all") else new.replace(old_s, new_s, 1)
    if outside_section(new) != outside_section(cur):
        return f"the change reaches outside the section \"{ATTENTION}\" of the home page"
    return None


def steward_bash(cmd, cwd, root, labrel):
    w, glob = words(cmd)
    if w is None:
        return "it is more than one plain command (a pipe, a redirection, a second command, a variable, a substitution or an escape)"
    if not w:
        return "it is empty"
    if w[0] in ("ls", "pwd") or (w[0] == "date" and all(a.startswith("+") for a in w[1:])):
        return None
    if w[0] in SEARCH:
        bad = [a for a in w[1:] if a.split("=")[0] in SEARCH_BAD.get(w[0], ())]
        return f"the option {bad[0]} runs a program or changes files" if bad else None
    if glob:
        return "it has a wildcard outside quotes"
    if w[0] == "git":
        if len(w) < 2 or w[1] not in GIT_READ:
            return "of git only status, log, diff and show are allowed, with the word right after git"
        return "that option of git writes a file or runs a program" if any(a.startswith(("--ou", "--ext")) for a in w[2:]) else None
    if w[0] in ("python3", "python") and len(w) >= 2:
        tool = os.path.realpath(os.path.join(cwd, w[1]))
        t = lambda n: os.path.realpath(os.path.join(root, labrel, "tools", n))  # noqa: E731
        rest = w[2:]
        if tool == t("work.py") or (tool == t("chatelaine.py") and rest[:1] in (["check"], ["list"])) or (tool == t("line.py") and rest[:1] == ["list"]) \
                or (tool == t("commit.py") and rest[:1] == ["status"]) or (tool == t("experiment.py") and (rest[:1] in (["status"], ["approved"]) or rest[:2] == ["flag", "list"])):
            return None
    return "it is not one of the commands on her list"


def judge_steward(d, root, labrel):
    name, inp = d.get("tool_name"), d.get("tool_input") if isinstance(d.get("tool_input"), dict) else {}
    if name in ADV_READ or name in PLAN or name in STEER or name in HELPER:
        return "pass", ""
    if name in WRITE:
        why = steward_write(d, root, labrel)
        return ("allow", "") if why is None else ("refuse", why)
    if name == "Bash":
        why = steward_bash(str(inp.get("command") or ""), str(d.get("cwd") or root), root, labrel)
        return ("allow", "") if why is None else ("refuse", "this command is not allowed: " + why)
    return "refuse", f"the tool {name} is not on her list (no helpers, no web)"


# ------------------------------------------------------------------ nobody but the owner commits
# Every run the Lab starts gets this check, in every profile and for the helpers of every run: a Hand, a reviewer, a
# Searcher, an advisor, a rule run. It refuses the steps of git that make or rewrite a commit, publish one, stage
# files (staging is the commit page's job) or throw work away, in whatever form a string check can see:
#   - through a wrapper (bash -c, sh -c, env, xargs, sudo, timeout, nohup, uv run, eval, ...), followed into the
#     string or the rest of the line;
#   - with options before the verb (git -C <dir>, git -c k=v, --git-dir, --work-tree), and an alias defined on the
#     command line (git -c alias.x=...) is refused as such; a verb git does not know is refused, since it may be an
#     alias from a config file;
#   - in a command substitution ($(...), backticks), a heredoc, a pipe or a list of commands;
#   - in code given to an interpreter on the command line (python -c, perl -e, node -e, ...) and in a script file
#     that the command runs, when that file exists at the moment of the check;
#   - a program given by a variable ($G commit) when the line names a refused verb;
#   - writing into a .git folder (refs, index, HEAD, hooks, config) with the file tools or the shell;
#   - gh steps that publish (pr create/merge, repo sync, release create, api with a writing method).
# What it cannot see: a script that is written and run in the same command, code that builds the words at run time
# (a string joined from pieces, base64), a program or library that runs git inside (a Makefile, a Python module that
# is imported, GitPython called from a file the check did not read), and a hook or alias that git itself reads from
# a config file written earlier by other means. Those are left to the instruction.
GIT_SAFE = {"status", "log", "diff", "show", "blame", "annotate", "shortlog", "describe", "rev-parse", "rev-list", "ls-files", "ls-tree", "ls-remote", "cat-file",
            "grep", "show-ref", "for-each-ref", "name-rev", "merge-base", "diff-tree", "diff-files", "diff-index", "whatchanged", "version", "help", "fetch", "remote",
            "check-ignore", "check-attr", "check-ref-format", "count-objects", "fsck", "archive", "format-patch", "bisect", "init", "clone", "submodule", "lfs",
            "range-diff", "var", "verify-commit", "verify-tag", "cherry", "show-branch", "get-tar-commit-id", "hash-object", "mktree", "write-tree", "bundle",
            "mv", "rm", "stash", "branch", "tag", "checkout", "switch", "restore", "config", "reflog", "worktree", "notes", "sparse-checkout", "maintenance"}
GIT_NEVER = {"commit": "it makes a commit", "push": "it publishes commits", "add": "it stages files, which is the commit page's job", "stage": "it stages files, which is the commit page's job",
             "rebase": "it rewrites commits", "reset": "it moves the branch or the index", "clean": "it deletes files that are not tracked", "merge": "it makes a commit",
             "pull": "it makes a commit", "cherry-pick": "it makes a commit", "revert": "it makes a commit", "am": "it makes commits", "commit-tree": "it makes a commit",
             "update-ref": "it moves a branch", "update-index": "it changes the index", "read-tree": "it changes the index", "checkout-index": "it overwrites files",
             "filter-branch": "it rewrites commits", "filter-repo": "it rewrites commits", "replace": "it changes what commits are seen", "symbolic-ref": "it moves HEAD",
             "gc": "it removes objects", "prune": "it removes objects", "repack": "it removes objects", "mergetool": "it stages files", "apply": None}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish", "busybox"}
INTERP = {"python", "python3", "python2", "perl", "ruby", "node", "php", "lua", "Rscript", "deno", "bun", "pypy3", "ipython", "jshell"}
WRAPPERS = {"env", "sudo", "doas", "command", "exec", "builtin", "nohup", "time", "nice", "ionice", "timeout", "stdbuf", "xargs", "setsid", "taskset", "flock",
            "watch", "strace", "ltrace", "chronic", "unbuffer", "script", "parallel", "uv", "uvx", "poetry", "pipenv", "conda", "mamba", "pixi", "npx", "pnpm",
            "srun", "ssh", "chroot", "systemd-run", "firejail", "nsenter", "unshare", "caffeinate", "then", "do", "else", "if", "while", "until", "!"}
GIT_WORDS = "|".join(re.escape(w) for w in sorted(set(GIT_NEVER) - {"apply"}, key=len, reverse=True))
GIT_IN_TEXT = re.compile(r"(?<![\w.-])git(?![\w-])[\"',\s\]\[]*(?:(?:-C|-c|--git-dir|--work-tree)[=\"',\s]+[^\s\"',]+[\"',\s]*)*\b(" + GIT_WORDS + r"|stash[\"',\s]+(?:drop|clear)|branch[\"',\s]+-D|tag[\"',\s]+(?:-d|--delete)|checkout[\"',\s]+--|restore)\b")
GIT_LIB = re.compile(r"(?:import\s+git\b|from\s+git\b|pygit2|dulwich|nodegit|simple-git|isomorphic-git)")
GIT_LIB_CALL = re.compile(r"\.(?:commit|push|create_commit|index\.add|add_all)\s*\(")
DOT_GIT = re.compile(r"(?:^|[\s/'\"=:])\.git/(?:refs|HEAD|index|objects|hooks|config|packed-refs|ORIG_HEAD|FETCH_HEAD|MERGE_HEAD|logs|info|modules)\b")
READ_PROGS = {"cat", "head", "tail", "ls", "grep", "rg", "wc", "stat", "file", "less", "more", "git", "du", "realpath", "readlink", "test", "["}
SPLIT = {";", "&", "&&", "|", "||", "|&", "(", ")", "\n", ";;", "{", "}"}
REDIR = re.compile(r"^\d*(?:>>?|<<?<?|&>>?|>&|<&|>\|)\d*-?$")
GH_WRITE = {("pr", "create"), ("pr", "merge"), ("repo", "sync"), ("repo", "delete"), ("repo", "create"), ("repo", "fork"), ("release", "create"), ("release", "delete"),
            ("release", "upload"), ("release", "edit")}


def tokens(cmd):
    """The words and operators of a shell line (shlex, with operators apart); raises ValueError on an open quote."""
    import shlex
    lx = shlex.shlex(cmd.replace("`", " ; ").replace("\n", "\n;\n"), posix=True, punctuation_chars=";&|()<>")
    lx.whitespace_split = True
    out = []
    for t in lx:
        out.append(t)
    return out


def substitutions(text):
    """The commands inside $(...) of a text, found by counting parentheses."""
    out, i = [], 0
    while True:
        i = text.find("$(", i)
        if i < 0:
            return out
        depth, j = 1, i + 2
        while j < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[j], 0); j += 1
        out.append(text[i + 2:j - 1]); i = j


def read_script(path, cwd):
    """The text of a script file that a command runs, when it exists now (at most 256 KB), else None."""
    full = os.path.join(cwd, os.path.expanduser(path))
    try:
        if os.path.isfile(full) and os.path.getsize(full) <= 256 * 1024:
            return open(full, encoding="utf-8", errors="replace").read()
    except OSError:
        pass
    return None


def code_refusal(text):
    """Code for an interpreter (a -c string, a script): a refused git verb next to the word git, or a git library that commits."""
    m = GIT_IN_TEXT.search(text or "")
    if m:
        return f"the code runs git {m.group(1).split()[0].strip(chr(34) + chr(39) + ',')}"
    if GIT_LIB.search(text or "") and GIT_LIB_CALL.search(text or ""):
        return "the code commits or pushes through a git library"
    return None


GIT_VERB_WORD = re.compile(r"\b(?:" + GIT_WORDS + r")\b")


def written_here(raw):
    """A script that does not exist yet is being run: it may be written by the same line. Read the line as code."""
    return code_refusal(raw) and "it runs a script that does not exist yet, and the line names a refused step of git"


def git_verb(args, cwd):
    """Why the git command with these arguments (the words after `git`) is refused, or None."""
    i, where = 0, cwd
    while i < len(args) and args[i].startswith("-"):
        a = args[i]
        if a in ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix", "--exec-path", "--list-cmds") and i + 1 < len(args):
            v = args[i + 1]
            if a == "-C":
                where = os.path.join(where, v)
            if a in ("-c", "--config-env") and v.lower().startswith("alias."):
                return "it defines an alias on the command line"
            if a == "--exec-path":
                return "it runs git programs from another folder"
            i += 2; continue
        if a.startswith("-c") and len(a) > 2 and a[2:].lower().startswith("alias."):
            return "it defines an alias on the command line"
        if a.startswith(("--config-env=",)) and a.split("=", 1)[1].lower().startswith("alias."):
            return "it defines an alias on the command line"
        if a.startswith("--exec-path="):
            return "it runs git programs from another folder"
        i += 1
    if i >= len(args):
        return None
    verb, rest = args[i], args[i + 1:]
    opts = [r for r in rest if r.startswith("-")]
    plain = [r for r in rest if not r.startswith("-")]
    has = lambda *o: any(r == x or r.startswith(x + "=") for r in rest for x in o)  # noqa: E731
    short = lambda ch: any(re.fullmatch(r"-[A-Za-z]*" + ch + r"[A-Za-z]*", r) for r in opts)  # noqa: E731
    if verb in GIT_NEVER and verb != "apply":
        return GIT_NEVER[verb]
    if verb == "apply":
        return "it applies a patch to the index" if has("--index", "--cached", "-3", "--3way") else None
    if verb not in GIT_SAFE:
        return f"git does not know the verb {verb!r} as its own, so it may be an alias"
    if verb == "rm":
        return None if has("--cached") else "it deletes files and stages that (only git rm --cached is allowed)"
    if verb == "stash":
        return "it throws stashed work away" if plain[:1] in (["drop"], ["clear"]) else None
    if verb == "branch":
        if short("D") or short("M") or short("C") or short("f") or has("--force") or (has("--delete") and has("--force")):
            return "it deletes or overwrites a branch by force"
        return None
    if verb == "tag":
        return "it deletes or moves a tag" if short("d") or short("f") or has("--delete", "--force") else None
    if verb == "checkout":
        if "--" in rest or short("f") or short("p") or short("B") or short("m") or has("--force", "--patch", "--ours", "--theirs", "--merge", "--pathspec-from-file", "--overlay", "--no-overlay"):
            return "it overwrites files of the working tree (git checkout -- <path>)"
        names = [r for k, r in enumerate(rest) if not r.startswith("-") and not (k > 0 and rest[k - 1] in ("-b", "--orphan"))]   # the branch or commit to switch to
        if len(names) > 1 or any(p in (".", "*") or os.path.exists(os.path.join(where, p)) for p in names):
            return "it overwrites files of the working tree (git checkout <path>)"
        return None
    if verb == "switch":
        return "it throws changes away or resets a branch" if short("f") or short("C") or has("--force", "--discard-changes", "--force-create") else None
    if verb == "restore":
        staged_only = (has("--staged") or short("S")) and not (has("--worktree") or short("W"))
        return None if staged_only else "it overwrites files of the working tree (only git restore --staged is allowed)"
    if verb == "config":
        reading = has("--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "--get-color", "--get-colorbool") or short("l") or plain[:1] in (["get"], ["list"])
        return None if reading else "it changes the configuration of git (an alias or a hook could be set this way)"
    if verb == "reflog":
        return "it removes entries of the reflog" if plain[:1] in (["expire"], ["delete"], ["drop"]) else None
    if verb == "worktree":
        return "it removes a worktree" if plain[:1] in (["remove"], ["prune"]) else None
    if verb == "notes":
        return None if not plain or plain[0] in ("list", "show") else "it changes notes of commits"
    if verb == "submodule":
        return "it changes submodules" if plain[:1] in (["update"], ["deinit"], ["foreach"], ["add"], ["sync"], ["absorbgitdirs"]) else None
    return None


def gh_verb(args):
    plain = [a for a in args if not a.startswith("-")]
    if tuple(plain[:2]) in GH_WRITE:
        return f"gh {plain[0]} {plain[1]} publishes"
    if plain[:1] == ["api"]:
        meth = next((args[k + 1] for k, a in enumerate(args[:-1]) if a in ("-X", "--method")), None) or next((a.split("=", 1)[1] for a in args if a.startswith("--method=")), None)
        if (meth and meth.upper() != "GET") or any(a in ("-f", "-F", "--field", "--raw-field", "--input") or a.startswith(("--field=", "--raw-field=", "--input=")) for a in args):
            return "gh api with a writing method can make commits on the remote"
    return None


def segments(toks):
    """Split the tokens at the operators into the words of each simple command; redirections are dropped with their target."""
    out, cur, skip = [], [], False
    for t in toks:
        if skip:
            skip = False; continue
        if t in SPLIT or set(t) <= set(";&|()") and t:
            if cur:
                out.append(cur)
            cur = []
        elif REDIR.match(t) or set(t) <= set("<>&"):
            skip = True
        else:
            cur.append(t)
    if cur:
        out.append(cur)
    return out


def shell_refusal(cmd, cwd, depth=0):
    """Why a shell line is refused under the rule that nobody but the owner commits, or None."""
    if depth > 6:
        return "it nests commands too deeply to be read"
    raw = str(cmd or "")
    if DOT_GIT.search(raw):
        try:
            progs = {os.path.basename(s[0]) for s in segments(tokens(raw)) if s}
        except ValueError:
            progs = {"?"}
        if not progs <= READ_PROGS or re.search(r"(?<![<>])>|\btee\b|-i\b|--in-place", raw):
            return "it writes into the .git folder"
    for sub in substitutions(raw):
        why = shell_refusal(sub, cwd, depth + 1)
        if why:
            return why
    if "<<" in raw:   # a heredoc: its text goes to a program; read it as code
        why = code_refusal(raw)
        if why:
            return why
    try:
        toks = tokens(raw)
    except ValueError:
        return code_refusal(raw) and "it has an open quote, and the line names a refused step of git"
    for words in segments(toks):
        why = words_refusal(words, cwd, raw, depth)
        if why:
            return why
    return None


def words_refusal(words, cwd, raw, depth):
    while words and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[0]):   # NAME=value before the program
        words = words[1:]
    if not words:
        return None
    prog = os.path.basename(words[0].lstrip("\\"))
    rest = words[1:]
    if "$" in words[0] or "`" in words[0]:
        return "the program is given by a variable, and the line names a step of git that is refused" if GIT_VERB_WORD.search(raw) else None
    if prog == "git":
        return git_verb(rest, cwd)
    if prog == "gh":
        return gh_verb(rest)
    if prog == "eval":
        return shell_refusal(" ".join(rest), cwd, depth + 1)
    if prog in SHELLS:
        for k, a in enumerate(rest):
            if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", a):
                return shell_refusal(rest[k + 1], cwd, depth + 1) if k + 1 < len(rest) else None
            if not a.startswith("-"):
                text = read_script(a, cwd)
                return shell_refusal(text, cwd, depth + 1) if text is not None else written_here(raw)
        return None
    if prog in INTERP or re.fullmatch(r"python3(\.\d+)?", prog):
        for k, a in enumerate(rest):
            if a in ("-c", "-e", "-E", "--eval", "-p", "--print") and k + 1 < len(rest):
                return code_refusal(rest[k + 1])
            if not a.startswith("-") and a != "-":
                text = read_script(a, cwd)
                return code_refusal(text) if text is not None else written_here(raw)
        return None
    if prog in WRAPPERS:
        if prog == "env":
            for k, a in enumerate(rest):
                if a in ("-S", "--split-string") and k + 1 < len(rest):
                    return shell_refusal(rest[k + 1], cwd, depth + 1)
        if prog in ("watch", "ssh", "srun", "parallel", "flock", "script", "su") and rest:   # these hand their words to a shell
            why = shell_refusal(" ".join(rest), cwd, depth + 1)
            if why:
                return why
        for k, a in enumerate(rest):   # the first word after the wrapper's own options that is a program the check reads
            b = os.path.basename(a.lstrip("\\"))
            if b in ("git", "gh", "eval") or b in SHELLS or b in INTERP or b in WRAPPERS - {"time", "then", "do", "else", "if", "while", "until", "!"} or "$" in a:
                return words_refusal(rest[k:], cwd, raw, depth + 1)
        return None
    if words[0].endswith((".sh", ".bash")) or words[0].startswith(("./", "/", "~/")):   # a script run by its path
        text = read_script(words[0], cwd)
        if text:
            return shell_refusal(text, cwd, depth + 1) if not text.startswith("#!") or "sh" in text.split("\n", 1)[0] else code_refusal(text)
    return None


def git_refusal(d, root):
    """Why this call is refused under the rule that nobody but the owner commits, or None. For every profile and helper."""
    name, inp = d.get("tool_name"), d.get("tool_input")
    inp = inp if isinstance(inp, dict) else {}
    if name == "Bash":
        return shell_refusal(str(inp.get("command") or ""), str(d.get("cwd") or root))
    if name in WRITE:
        path = str(inp.get("file_path") or inp.get("notebook_path") or "")
        if ".git" in os.path.normpath(os.path.join(str(d.get("cwd") or root), path)).split(os.sep):
            return "it writes into the .git folder"
    return None


def git_refuse(d, notes, labrel, why):
    inp = d.get("tool_input") if isinstance(d.get("tool_input"), dict) else {}
    note(notes, blocked=str(d.get("tool_name")), what=str(inp.get("command") or inp.get("file_path") or "")[:300], why=("git: " + why)[:300], git=True,
         **(dict(agent=str(d.get("agent_type") or "helper")) if d.get("agent_id") else {}))
    print(f"Refused by the Lab: {why}. In the Lab only the owner commits, by pressing Commit on the commit page; no agent commits, pushes, stages files or throws work away. "
          f"Do not try another way. To prepare a commit, write the message to a file and run: python3 {labrel}/tools/commit.py propose --message-file <file> "
          f"(see python3 {labrel}/tools/commit.py --help); the owner then sees it under \"needs you\". Still allowed: git status, log, diff, show, blame, stash list, mv and rm --cached.",
          file=sys.stderr)
    return 2


def note(path, **kw):
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(kw, t=time.time())) + "\n")
    except OSError:
        pass


def allow(reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow", "permissionDecisionReason": reason}}))
    return 0


def main():
    root, labrel, notes = sys.argv[1:4]
    profile = sys.argv[4] if len(sys.argv) > 4 else "archmage"
    try:
        d = json.load(sys.stdin)
    except Exception:  # noqa: BLE001
        d = None
    if not isinstance(d, dict):
        print("The Lab's check could not read this call, so it is refused.", file=sys.stderr)
        return 2
    if d.get("hook_event_name") == "SessionStart":
        note(notes, armed=True)
        return 0
    try:   # first, for every profile and every helper: nobody but the owner commits
        gwhy = git_refusal(d, root)
    except Exception as e:  # noqa: BLE001
        gwhy = f"the Lab's check of git steps failed ({e!r})"
    if gwhy:
        return git_refuse(d, notes, labrel, gwhy)
    if profile == "open":   # a run that may do anything else: a reviewer started by a rule, the Archmage with "May do the work himself" on
        return 0
    inp = d.get("tool_input") if isinstance(d.get("tool_input"), dict) else {}
    what = str(inp.get("command") or inp.get("file_path") or inp.get("subagent_type") or inp.get("query") or inp.get("url") or "")[:300]
    if profile.partition("-")[0] in ADVISOR and profile.partition("-")[2] in ("", "check"):
        try:
            verdict, why, kind = judge_advisor(d, root, labrel, profile)
        except Exception as e:  # noqa: BLE001
            verdict, why, kind = "refuse", f"the Lab's check failed ({e!r})", ""
        if verdict == "pass":
            return 0
        if verdict == "allow":
            return allow("on the list of this advisor in the Lab")
        p, helper = ADVISOR[profile.partition("-")[0]], bool(d.get("agent_id"))
        note(notes, blocked=str(d.get("tool_name")), what=what, why=why[:300], **(dict(private=True) if kind == "private" else {}),
             **(dict(agent=str(d.get("agent_type") or "helper")) if helper else {}))
        tools = ", ".join(f"python3 {labrel}/tools/{t} ..." for t in p["tools"])
        print(f"Refused by the Lab: {why}. " + ("" if kind == "private" else f"In the Lab {p['does']}. ") + "Do not try another way. "
              + ("" if helper or kind == "private" else f"Commands on the list, each as one plain command: {tools}, git status, git log, git diff, git show, ls, pwd, grep, rg, find, cat, head, tail, wc. "
                 "If the work needs more, say so in your answer."), file=sys.stderr)
        return 2
    if profile == "steward":
        try:
            verdict, why = judge_steward(d, root, labrel)
        except Exception as e:  # noqa: BLE001
            verdict, why = "refuse", f"the Lab's check failed ({e!r})"
        if verdict == "pass":
            return 0
        if verdict == "allow":
            return allow("on the Chatelaine's list in the Lab")
        note(notes, blocked=str(d.get("tool_name")), what=what, why=why[:300])
        print(f"Refused by the Lab: {why}. The Chatelaine keeps the list and does none of the items. Do not try another way. "
              f"She may write {labrel}/pages/open-items.md and the section \"{ATTENTION}\" of {labrel}/pages/index.md, and run, each as one plain command: "
              f"python3 {labrel}/tools/work.py ..., python3 {labrel}/tools/chatelaine.py check|list, python3 {labrel}/tools/line.py list, python3 {labrel}/tools/commit.py status, "
              f"python3 {labrel}/tools/experiment.py status|approved <folder>, git status, git log, git diff, git show, ls, pwd, date, grep, rg, find, cat, head, tail, wc.", file=sys.stderr)
        return 2
    if profile != "archmage":
        note(notes, blocked=str(d.get("tool_name")), what=what, why="unknown profile")
        print(f"Refused by the Lab: the check was started with a profile it does not know ({profile!r}), so every step is refused.", file=sys.stderr)
        return 2
    if isinstance(d.get("agent_id"), str) and d["agent_id"]:   # a subagent: not restricted
        return 0
    try:
        verdict, why = judge(d, root, labrel)
    except Exception as e:  # noqa: BLE001
        verdict, why = "refuse", f"the Lab's check failed ({e!r})"
    if verdict == "pass":
        return 0
    if verdict == "allow":   # one of his few commands: approved here, so that it runs in every permission mode
        return allow("a command the Archmage may run in the Lab's chat")
    note(notes, blocked=str(d.get("tool_name")), what=str(inp.get("command") or inp.get("file_path") or inp.get("subagent_type") or "")[:300])
    print(f"Refused by the Lab: in the Lab's chat the Archmage does not do the work himself; {why}. "
          f"Do not try another way. For any change or any command, send a Hand with a complete brief (as a job: python3 {labrel}/tools/send.py hand \"<name>\" '<brief>'); for text, use the Writer. "
          f"What you may run yourself, as one plain command each: python3 {labrel}/tools/work.py ..., python3 {labrel}/tools/write.py ... "
          f"(--out only under {labrel}/state/drafts/), python3 {labrel}/tools/ask.py librarian|arithmancer \"<question>\", python3 {labrel}/tools/line.py list|propose|assign|close-proposal|merge ..., "
          f"python3 {labrel}/tools/send.py hand|continue|list|status ... (work for a Hand that the Lab runs on its own), "
          "git status, git log, git diff, git show, ls, pwd.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
