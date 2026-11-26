"""Prepare a commit for the owner:  python3 {{LAB}}/tools/commit.py propose --message-file <file> [--group "<note>"] [--include <path> ...]
`status` lists what is changed in the groups of the commit page; `clear` withdraws the proposal. Nothing here commits:
the owner commits on the Lab's commit page. The tool itself is tools/commit.py of the Research Lab app (run this with
--help, or read the top of that file)."""
from _lab import run

run("commit.py")
