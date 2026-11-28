"""The Chatelaine's open items:  python3 {{LAB}}/tools/chatelaine.py check|list|ask|facts|briefing|log|skip-today
`check` says whether pages/open-items.md is in its fixed form; `list [--old]` prints the items; `ask` asks her to look
now. The tool itself is tools/chatelaine.py of the Research Lab app (run this with --help, or read the top of that file)."""
from _lab import run

run("chatelaine.py")
