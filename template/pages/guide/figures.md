# Figures

A figure shows one thing. If it needs a paragraph of instructions, it is two figures.

## How figures are made

- Every figure is produced by a script that sits in the same folder as the page (`fig.py`) from numbers kept in
  that folder (`data/`). Running the script again reproduces the figure. No figure is drawn by hand or pasted in.
- Figures are SVG, written into the page itself, so they stay sharp, can be searched and follow the light or dark
  theme.
- Scripts use the shared helper `{{LAB}}/tools/nbfig.py` and the `nb-*` classes of the Lab's style sheet (`/assets/app.css`). A figure never
  contains a color written as a number; it names a role.

## The rules

1. **Color has a job.** Series one is blue, series two is orange, then green and yellow, always in that order and
   never recycled. The reference, or the ground truth, is gray. Reference levels are dashed and neutral.
2. **A color means the same thing on every page of an experiment.** A method that is blue in one figure is blue in all of them.
3. **Label directly.** Put the name next to the line where there is room. A legend is added when there are two or
   more series.
4. **Axes are named in words, with units.** "Training steps", "error after one step (m)". Never a variable
   name.
5. **Show the reference.** Whenever a number can be compared with a floor, a ceiling or the previous recipe, draw
   that level.
6. **One vertical scale within a row of panels**, so that panels can be compared by eye.
7. **No second vertical axis.** Two quantities of different scale get two panels.
8. **Values on the points that matter.** The few numbers the text quotes are printed in the figure. Not every point.
9. **Hovering a mark shows its value.** Each mark carries a title with what it is and its number.
10. **The caption says how to read the figure and what a good result looks like.** The finding goes in the text.
11. **Both themes are checked** before a page is called finished.

## Sizes

A single panel is about 330 by 250 units; three panels make a row. Text in figures is 10 to 10.5 units. Lines are
2.2 wide, dots have a radius of 4.5 with a thin ring in the background color.

## Tables

A table is used when the reader will look up exact numbers; a figure when the reader should see a shape. Columns of
numbers are aligned and use the same number of decimals within a column.
