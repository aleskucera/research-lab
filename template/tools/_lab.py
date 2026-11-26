"""Finds the Research Lab app for the tools of this Lab folder. Written by `lab init`; the same in every project.

The app is looked for in the folder named by the environment variable RESEARCH_LAB_HOME, then in the folder written
in ../state/lab_home (that file is not in git: each person's copy of the app may be in another place; `lab init`,
`lab update` and `lab serve` write it).
"""
import os
import runpy
import sys

LAB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def home():
    places = [os.environ.get("RESEARCH_LAB_HOME")]
    try:
        places.append(open(os.path.join(LAB, "state", "lab_home"), encoding="utf-8").read().strip())
    except OSError:
        pass
    for h in places:
        if h and os.path.isfile(os.path.join(h, "tools", "work.py")):
            return h
    sys.exit("The Research Lab app was not found. Set RESEARCH_LAB_HOME to the folder of your copy of it, or run once:\n"
             f"    <that folder>/lab serve {LAB}")


def run(tool):
    """Run a tool of the app for this Lab folder, with the arguments of the command line."""
    os.environ["LAB_DIR"] = LAB
    path = os.path.join(home(), "tools", tool)
    sys.path.insert(0, os.path.dirname(path))
    sys.argv[0] = path
    runpy.run_path(path, run_name="__main__")
