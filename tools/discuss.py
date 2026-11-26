"""The list of things an advisor wants to discuss with the owner. It never interrupts: an item waits on the advisor's
page, and the advisor's portrait in the bar shows how many are open.

    python <Lab folder>/tools/discuss.py add <librarian|arithmancer> "<title>" --about "<what, with the material>" [--page <page>] [--by <who>]
    python <Lab folder>/tools/discuss.py list [<librarian|arithmancer>] [--all]
    python <Lab folder>/tools/discuss.py done <id>

`add` is for the advisor itself, and for anyone who sees something worth the advisor's and the owner's time. The
text of --about is what the owner reads when opening the item: write it so that it stands alone, with the passage,
the formula or the reference it is about. --page names the page of the Lab it concerns. On the advisor's page the
owner chooses an item, and a new thread opens with this text as the advisor's first message.

The items are kept in <Lab folder>/state/discuss.json.
"""
import argparse
import fcntl
import json
import os
import sys
import time

import cast
from project import STATE

FILE = os.path.join(STATE, "discuss.json")


def load():
    try:
        d = json.load(open(FILE, encoding="utf-8"))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def change(fn):
    """Apply fn(items) under a lock and write the list back; the return value of fn is passed on."""
    os.makedirs(STATE, exist_ok=True)
    with open(FILE + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        items = load()
        out = fn(items)
        cast.write_atomic(FILE, json.dumps(items, indent=1, ensure_ascii=False) + "\n")
    return out


def add(advisor, title, about, page=None, by=None):
    """advisor: an id of cast.json. Returns the new item."""
    item = dict(id=cast.new_run()[:8], advisor=advisor, title=" ".join(str(title).split())[:160], about=str(about).strip()[:20000], page=page or None,
                by=by or None, added=time.time(), status="open", thread=None)
    change(lambda items: items.append(item))
    return item


def open_items(advisor=None):
    return [i for i in load() if i.get("status") == "open" and (advisor is None or i.get("advisor") == advisor)]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Things an advisor wants to discuss with the owner.")
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("add"); p.add_argument("advisor", choices=sorted(cast.ADVISORS)); p.add_argument("title")
    p.add_argument("--about", required=True); p.add_argument("--page", default=None); p.add_argument("--by", default=None)
    p = sub.add_parser("list"); p.add_argument("advisor", nargs="?", choices=sorted(cast.ADVISORS)); p.add_argument("--all", action="store_true")
    p = sub.add_parser("done"); p.add_argument("id")
    a = ap.parse_args()
    names = {v: k for k, v in cast.ADVISORS.items()}
    if a.verb == "add":
        if not a.title.strip() or not a.about.strip():
            sys.exit("Give a title and, with --about, what it is about.")
        by = a.by or os.environ.get("LAB_ADVISOR") or ("archmage" if os.environ.get("LAB_SENT_BY") == "archmage" else None)
        i = add(cast.ADVISORS[a.advisor], a.title, a.about, a.page, by)
        print(f"Added to the list of the {a.advisor} as {i['id']}: {i['title']}. It waits on the advisor's page; nobody is interrupted.")
    elif a.verb == "list":
        items = [i for i in load() if (a.all or i.get("status") == "open") and (not a.advisor or i.get("advisor") == cast.ADVISORS[a.advisor])]
        for i in items:
            print(f"{i['id']}  {names.get(i.get('advisor'), '?'):12s}{i.get('status'):6s}{time.strftime('%Y-%m-%d', time.localtime(i.get('added') or 0))}  {i.get('title')}")
        print(f"{len(items)} item{'s' if len(items) != 1 else ''}" + ("" if a.all else " open"))
    else:
        def close(items):
            for i in items:
                if i.get("id") == a.id:
                    i.update(status="done", closed=time.time())
                    return i
        i = change(close)
        print(f"{a.id}: done" if i else f"There is no item {a.id}.")
        sys.exit(0 if i else 1)
