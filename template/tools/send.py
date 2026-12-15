"""Hand a job to the Lab:  python {{LAB}}/tools/send.py hand "<name>" '<brief>' | continue <id> '<message>' | list | status <id>
The tool itself is tools/send.py of the Research Lab app (run this with --help for all options)."""
from _lab import run

run("send.py")
