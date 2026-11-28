"""Lines of inquiry:  python3 {{LAB}}/tools/line.py list|propose|assign|close-proposal ...
`propose "<title>" --question "..."` proposes a new line; `assign <experiment folder> <line> [--also <line>]` proposes
a page for a line; `close-proposal <line> "<reason>"` proposes closing one. The owner confirms each in the Lab. The
tool itself is tools/line.py of the Research Lab app (run this with --help, or read the top of that file)."""
from _lab import run

run("line.py")
