# Animations

!!! note "Draft"
    This page has the least behind it. It writes down what has worked so far. Correct it freely.

An animation is used only when motion is the subject: a system moving through time, a distribution spreading over the
steps of a process, a quantity changing as a slider moves. If a row of still frames tells the same story, use the frames.

## The rules

1. **The viewer controls time.** Play and pause, a slider to scrub, and step buttons. Nothing plays by itself when
   the page opens, and nothing loops forever.
2. **The first frame is informative.** A page that is printed or skimmed still shows something meaningful.
3. **What is shown is data.** An animation replays numbers stored in the experiment's `data/` folder. It is produced
   by a script, like a figure.
4. **Same colors, same names as the figures** of that experiment.
5. **Time is labelled**: the step number or the time in seconds is always visible.
6. **Reference and model side by side or overlaid**, never in separate animations that have to be compared from memory.
7. **Self-contained.** The animation is one HTML file in the experiment's folder with its script and data inside,
   so that it opens without a network connection, and it is embedded in the page.
8. **Reduced motion is respected.** With the system setting "reduce motion" the animation shows its frames as a
   strip.
