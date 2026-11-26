"""The state of an experiment:  python {{LAB}}/tools/experiment.py ready|launch|relaunch|end|score|status|approved|estimate|family|needs|flag ...
`ready <folder of the experiment page> -- <command>` declares a page ready: the Lab calls the Judge, checks the open
flags, and starts the command itself when nothing is missing. The tool itself is tools/experiment.py of the Research
Lab app (run this with --help, or read the top of that file, for all verbs and options)."""
from _lab import run

run("experiment.py")
