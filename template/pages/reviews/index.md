# Reviews

A reviewer is an agent with one standing job: it reads something, and writes down what should be changed and why. It
changes nothing itself. Its report is a page here, and while it works it shows in the list of background work (the
ring in the bar).

Three more of the cast are not reviewers. **The Herald** brings the news: she announces when a job on a machine
ends or a machine stops answering. **The Archmage** is the main agent, who starts the others and whom you talk
with. **The owl** explains: press "Ask" in the bar, or select a passage on any page.

| | Reviewer | What it looks for | Brief |
|---|---|---|---|
| [![builder](../assets/cast/builder.webp){: width="72"}](/cast/maintainability) | **The Builder**, maintainability | Code that will cost time or cause a mistake the next time it is changed | [brief](briefs/maintainability.md) |
| [![clockwright](../assets/cast/clockwright.webp){: width="72"}](/cast/speed) | **The Clockwright**, speed | Time spent that does not need to be spent | [brief](briefs/speed.md) |
| [![vaultwarden](../assets/cast/vaultwarden.webp){: width="72"}](/cast/resources) | **The Vaultwarden**, resources | Jobs that asked for much more than they used, idle processes | [brief](briefs/resources.md) |
| [![tracker](../assets/cast/tracker.webp){: width="72"}](/cast/audit) | **The Tracker**, results audit | Numbers and statements on an experiment page that its code and data do not support | [brief](briefs/audit.md) |
| [![scribe](../assets/cast/scribe.webp){: width="72"}](/cast/editor) | **The Scribe**, edit | Text that breaks the writing guide, with the words to use instead | [brief](briefs/editor.md) |
| [![chatelaine](../assets/cast/chatelaine.webp){: width="72"}](/cast/steward) | **The Chatelaine**, open items | What was started, promised or asked for and is not done | [brief](briefs/steward.md) |
| [![duelist](../assets/cast/duelist.webp){: width="72"}](/cast/skeptic) | **The Duelist**, second opinion | The cheapest explanation that would make a conclusion wrong | [brief](briefs/skeptic.md) |
| [![painter](../assets/cast/painter.webp){: width="72"}](/cast/viewer) | **The Painter**, look | Pages and figures that cannot be read, overlap or say nothing | [brief](briefs/viewer.md) |
| [![judge](../assets/cast/judge.webp){: width="72"}](/cast/referee) | **The Judge**, protocol check | Experiments that did not follow the protocol: bars, scoring, rewording | [brief](briefs/referee.md) |
| [![arithmancer](../assets/cast/arithmancer.webp){: width="72"}](/cast/proof) | **The Arithmancer**, proof check | Equations that do not follow, and symbols used inconsistently | [instruction](../guide/briefs/arithmancer.md) |
| [![librarian](../assets/cast/librarian.webp){: width="72"}](/cast/citations) | **The Librarian**, citation check | Cited works that do not exist as cited or do not say what we say | [instruction](../guide/briefs/librarian.md) |

The Arithmancer and the Librarian are advisors who also check: besides these reviews, anyone may ask them at any time (see [the cast](../guide/cast.md)). All eleven follow [the rules for every reviewer](briefs/common.md). To run one, ask the main agent, for example "run
the maintainability reviewer on src/model", or use the box "Summon" on the reviewer's page: click a
portrait above. That page also shows what the reviewer did and what it cost, and holds its lessons and its settings.
Nothing runs on a schedule.

## Reports

| Date | Reviewer | What was read | Findings |
|---|---|---|---|
