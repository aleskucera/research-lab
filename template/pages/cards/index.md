# Cards

One card per family of similar scripts: how long its runs took and on which machine, where the time goes, what was
tried, the flags that are open for the next run, and what the runs really need. The Clockwright and the Vaultwarden
read the card of a family before they look at a run of it, and bring it up to date after. Before a launch the Lab
compares the new run with the cards: an open flag that applies and would save 10 minutes or more holds the launch,
and a request for more than about twice what a card says is needed is shown on the experiment page.

A card is the file `<family>.md` in this folder. The file `<family>.json` beside it holds the flags and the needs in
a form a program can read; it is written only through `python3 {{LAB}}/tools/experiment.py` (`flag add`,
`flag <id> fixed`, `flag <id> notnow`, `needs`, `family`), never by hand.

The cards are listed in the navigation on the left. There is none until the first run has been looked at.
