# The cast

Who does what in this project. Each is an agent or a part of the Lab, shown with a face.

## The main agent

The Archmage plans work, decides who does it, and checks what comes back.

| | Who | What they do | Runs on |
|---|---|---|---|
| [![archmage](../assets/cast/archmage.webp){: width="72"}](/cast/main) | **The Archmage** | The main agent, and the one you talk with. He plans, decides who does what, and checks what comes back. He does not do the work himself. | Claude |

## The advisors

The Librarian, the Arithmancer and the Duelist can be asked at any time and talked with at length. The Librarian keeps the Library, the Arithmancer the notation page, and the Duelist the list of proposed runs.

| | Who | What they do | Runs on |
|---|---|---|---|
| [![librarian](../assets/cast/librarian.webp){: width="72"}](/cast/citations) | **The Librarian** | Answers what is known, checks what a cited work says, and tests whether an idea is new. He marks every claim as read or from memory, and keeps the Library: one note per work he has read. | Claude |
| [![arithmancer](../assets/cast/arithmancer.webp){: width="72"}](/cast/proof) | **The Arithmancer** | Derives equations again and explains them step by step, with every symbol introduced. She proposes lines for the notation page, and you adopt them. | Claude |
| [![duelist](../assets/cast/duelist.webp){: width="72"}](/cast/skeptic) | **The Duelist** | Takes one conclusion and the page it stands on, without the reasoning of whoever wrote it, and looks for the cheapest explanation that would make it wrong. She names the smallest run that would settle a rival; it is listed on [Proposals](/proposals) and becomes an experiment only through a page, the Judge and your approval. She is not in the bar. | Claude |

Anyone may ask an advisor at any time. You talk with one in a chat with a thread per topic: click the portrait in the bar (the Librarian, the Arithmancer), open the chat from the advisor's page, or select a passage on any page and choose the advisor under it ("Test this with the Duelist" for her). The Archmage, a Hand or a reviewer asks with `python3 {{LAB}}/tools/ask.py librarian|arithmancer|duelist "<question>"`; each question is kept on the advisor's page with who asked. All three also check as reviewers do: the Librarian the citations, the Arithmancer the mathematics, the Duelist a surprising result, a conclusion before it goes onto a findings page and a claim before it goes into the report. The Librarian keeps [the Library](../library/index.md), and the Arithmancer keeps [the notation page](notation.md).

## The workers

The Archmage sends a Hand to do a piece of work, and the Librarian can send a Searcher to look up sources.

Work longer than about a minute now goes from the Archmage to the Lab as a job, run by a Hand of its own. The Archmage ends the turn with at most two lines: what was sent and what will come back, roughly when. While jobs run, a box above the message field lists each job's name, current step and running time, with a Stop button (press twice). The message field is never locked: a message written during a turn waits, with a Remove button, until the turn ends. When a job ends, the Lab wakes the Archmage, who checks the Hand's report and writes you a short message.

| | Who | What they do | Runs on |
|---|---|---|---|
| [![hand](../assets/cast/hand.webp){: width="72"}](/cast/worker) | **The Hand** | A worker the Archmage conjures for one piece of work: code, an experiment, a search, a figure. Several can work at once. You do not talk to them. No Hand can commit: it prepares a proposal, and you commit on the [commit page](/commit). | Claude |
| [![searcher](../assets/cast/hand_amber.webp){: width="72"}](/cast/searcher) | **The Searcher** | A helper the Librarian sends to look up sources. For each claim, it returns the passage and full citation, marked read (full text), read (abstract only), or from memory. It never invents a reference. | Claude |

## The reviewers

The eight reviewers each check something and report what should change.

| | Who | What they do | Runs on |
|---|---|---|---|
| | **The eight reviewers** | Each reads something and reports what should change. See [Reviews](../reviews/index.md). | Claude |

## The voices

The Writer, the Herald, and the owl turn work and messages into text for you.

| | Who | What they do | Runs on |
|---|---|---|---|
| [![writer](../assets/cast/writer.webp){: width="72"}](/cast/writer) | **The Writer** | Turns finished work into text, following [how the Writer writes](writer.md). The project's cast file states which model it uses. | ChatGPT or Claude |
| [![herald](../assets/cast/herald.webp){: width="72"}](/cast/herald) | **The Herald** | Every message from an agent or a machine goes to her. She decides by [what matters to me](what-matters.md) whether to tell you now, later or not at all, and writes what you read. | ChatGPT or Claude |
| [![owl](../assets/cast/owl.webp){: width="72"}](/cast/owl) | **The owl** | Explains a page or a passage when you ask. Her chat is not saved. The project's cast file states which model she uses. | ChatGPT or Claude |

A round frame marks those who run on ChatGPT; a square frame, those who run on Claude. Click a portrait to open the character's page.

You can now talk with the Writer about a page. The control "Talk with the Writer about this page", at the top of experiment, finding and investigation pages, opens a chat with him. He explains in plain words what the page says and what was done, and proposes a rewording when you find a passage unclear. He only reads; you place a rewording or turn it down.

## A page for each character

Each of the 17 characters in [the cast](/cast) has a page at `/cast/<id>`. The page shows what the character is doing,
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
- **Threads, To discuss, Consultations:** On an advisor's page: your threads with the advisor, the list of things the
  advisor wants to discuss with you, and the questions others asked with `ask.py`, each with who asked.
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
