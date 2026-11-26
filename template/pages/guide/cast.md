# The cast

Who does what in this project. Each is an agent or a part of the Lab, shown with a face.

| | Who | What they do | Runs on |
|---|---|---|---|
| [![archmage](../assets/cast/archmage.webp){: width="72"}](/cast/main) | **The Archmage** | The main agent, and the one you talk with. He plans, decides who does what, and checks what comes back. He does not do the work himself. | Claude |
| [![hand](../assets/cast/hand.webp){: width="72"}](/cast/worker) | **The Hand** | A worker the Archmage conjures for one piece of work: code, an experiment, a search, a figure. Several can work at once. You do not talk to them. | Claude |
| [![writer](../assets/cast/writer.webp){: width="72"}](/cast/writer) | **The Writer** | Turns finished work into text, following [how the Writer writes](writer.md). | ChatGPT |
| [![herald](../assets/cast/herald.webp){: width="72"}](/cast/herald) | **The Herald** | Every message from an agent or a machine goes to her. She decides by [what matters to me](what-matters.md) whether to tell you now, later or not at all, and writes what you read. | ChatGPT |
| [![owl](../assets/cast/owl.webp){: width="72"}](/cast/owl) | **The owl** | Explains a page or a passage when you ask. Her chat is not saved. | ChatGPT |
| | **The eleven reviewers** | Each reads something and reports what should change. See [Reviews](../reviews/index.md). | Claude |

A round frame marks those who run on ChatGPT; a square frame, those who run on Claude. Click a portrait to open
the character's page.

## A page for each character

Each of the 16 characters in [the cast](/cast) has a page at `/cast/<id>`. The page shows what the character is doing,
what it has done, and how you can guide or start its work.

- **Who and Now:** A portrait, name, job, and model, followed by what the character is doing and for how long, or
  "idle."
- **Cost:** Runs, total time, tokens in and out, and cost in dollars where known, for today and all time. Unknown
  numbers appear as a dash.
- **History:** The newest runs first, 30 per page. Each row shows when the run started, what was asked, how long it
  took, the tokens, how it ended, a short result and a link. You can mark a run "useful" or "not useful"; you can
  also start a lesson from a row. The owl's log contains only time and tokens. The Herald's history shows each message
  she judged, what was reported beside what she wrote, and what she did with it, including messages she left out.
- **Lessons:** Add or delete dated lessons. The character reads them before each run.
- **Instruction:** Edit the character's instruction; changes apply from the next run.
- **Settings:** Set the available model and thinking effort, permission mode, or session model, depending on the
  character. For every character except the Archmage and the owl, a "may interrupt me" checkbox controls whether its
  messages may be shown at once or are always kept for later.
- **Summon:** On a reviewer's or the Hand's page, write what to look at or do. The Archmage receives the message and
  starts the character.

The runs are kept in `{{LAB}}/state/log/<id>.jsonl`, one line per run; that folder is not in git. The lessons are in
`{{LAB}}/pages/guide/lessons/<id>.md`, which is in git. The list of characters, with their files and settings, is
`{{LAB}}/cast.json`.

The portraits come with the Research Lab in several sizes; a page names one as `../assets/cast/<name>.webp` and the
Lab sends the size that fits. A project can replace them with its own: see the README of the Research Lab.

## The colors of the Hands

Every Hand looks the same; the color of its light says what kind of work it was sent to do.

| | Kind of work |
|---|---|
| ![blue](../assets/cast/hand_blue.webp){: width="56"} | **Code**: writing or changing code |
| ![green](../assets/cast/hand_green.webp){: width="56"} | **Experiment**: a run or a job on a machine |
| ![amber](../assets/cast/hand_amber.webp){: width="56"} | **Search**: reading and looking things up |
| ![violet](../assets/cast/hand_violet.webp){: width="56"} | **Figure**: a figure or a page |
| ![white](../assets/cast/hand_white.webp){: width="56"} | **Other**: anything else |

Red is not used: in the bar, red means that something failed.
