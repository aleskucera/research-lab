"""Check a note for the owner, or change its level when its point is settled:
    python {{LAB}}/tools/ownernote.py level <run id> <fine|next|result> [--todo "..."]
The tool itself is tools/ownernote.py of the Research Lab app (run this without arguments for the rules)."""
from _lab import run

run("ownernote.py")
