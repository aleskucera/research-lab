"""Questions (called lines in the code):  python3 {{LAB}}/tools/line.py list|propose|assign|close-proposal|merge ...
`propose "<title>" --question "..."` suggests a new question; `assign <experiment folder> <question id> [--also <question id>]`
suggests a page for a question; `close-proposal <question id> "<reason>"` suggests closing one; `merge <id to keep> <id to fold in>` folds one suggested question into another. The owner confirms each in the Lab. The
tool itself is tools/line.py of the Research Lab app (run this with --help, or read the top of that file)."""
from _lab import run

run("line.py")
