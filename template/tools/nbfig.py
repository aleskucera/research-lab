"""The figure helper of the Lab, for the fig.py beside a page:

    import sys; sys.path.insert(0, "<path to>/{{LAB}}/tools")
    from nbfig import Plot

The helper itself is tools/nbfig.py of the Research Lab app; its rules are in {{LAB}}/pages/guide/figures.md."""
import importlib.util
import os

from _lab import home

_spec = importlib.util.spec_from_file_location("_research_lab_nbfig", os.path.join(home(), "tools", "nbfig.py"))
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
Plot = _mod.Plot
