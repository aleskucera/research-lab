"""The check that keeps the Archmage from doing the work himself in the Lab's chat.

The server (arch_run in server.py) starts Claude Code with this file as a hook, for that one run only:

    python guard.py <project root> <Lab folder from the root> <notes file>

Claude Code runs it before every tool call of the session and gives it the call as JSON on standard input. A call made
by a subagent (a Hand, a reviewer) carries the field "agent_id"; a call made by the main agent does not. So:

- a call with "agent_id" passes untouched: subagents keep everything they could do before;
- a call without it is the Archmage's own, and passes only if it is on the short list below;
- if the input cannot be read, the call is refused.

Ending with code 2 refuses the call, and what was written to standard error is shown to the agent. Every refusal is
also written to the notes file, which the server counts after the run. At the start of the session the same file gets
a line "armed": the server stops the run if that line is missing, since then Claude Code did not load the check.
"""
import json
import os
import sys
import time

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
        if tool == os.path.realpath(os.path.join(tools, "work.py")):
            return None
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
    """The subagent types of the cast (the Hand and the reviewers), from cast.json."""
    try:
        cast = json.load(open(os.path.join(root, labrel, "cast.json"), encoding="utf-8"))["cast"]
        return {c["subagent"] for c in cast if c.get("subagent")}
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
        if isinstance(t, str) and (t in agent_types(root, labrel) or t in BUILTIN_AGENTS or t == "hand" or t.startswith("review-")):
            return "pass", ""
        return "refuse", f"he may start a Hand (subagent type \"hand\"), a reviewer (review-*), or Explore and Plan, which only read; not {t!r}"
    if name == "Bash":
        why = bash(str(inp.get("command") or ""), str(d.get("cwd") or root), root, labrel)
        return ("allow", "") if why is None else ("refuse", "this command is not allowed: " + why)
    return "refuse", f"the tool {name} changes things or is not on his list"


def note(path, **kw):
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(kw, t=time.time())) + "\n")
    except OSError:
        pass


def main():
    root, labrel, notes = sys.argv[1:4]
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
    if isinstance(d.get("agent_id"), str) and d["agent_id"]:   # a subagent: not restricted
        return 0
    try:
        verdict, why = judge(d, root, labrel)
    except Exception as e:  # noqa: BLE001
        verdict, why = "refuse", f"the Lab's check failed ({e!r})"
    if verdict == "pass":
        return 0
    if verdict == "allow":   # one of his few commands: approved here, so that it runs in every permission mode
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow", "permissionDecisionReason": "a command the Archmage may run in the Lab's chat"}}))
        return 0
    inp = d.get("tool_input") if isinstance(d.get("tool_input"), dict) else {}
    note(notes, blocked=str(d.get("tool_name")), what=str(inp.get("command") or inp.get("file_path") or inp.get("subagent_type") or "")[:300])
    print(f"Refused by the Lab: in the Lab's chat the Archmage does not do the work himself; {why}. "
          f"Do not try another way. For any change or any command, send a Hand (subagent type \"hand\") with a complete brief; for text, use the Writer. "
          f"What you may run yourself, as one plain command each: python3 {labrel}/tools/work.py ..., python3 {labrel}/tools/write.py ... "
          f"(--out only under {labrel}/state/drafts/), git status, git log, git diff, git show, ls, pwd.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
