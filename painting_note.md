# Painting changes (Wren, 22 Oct 2026, Jasper approved at 21:24)

**Where these came from.** An audit of the sittings from 15 to 22 Oct found that the code ended every picture (none of
38 ended on her FINISHED), two titles she wrote were lost to 'untitled', and a canvas left open over a restart was saved
into the paintings folder as finished.

**Each round.** A sitting round now states the round number of 12 and the strokes laid of 60, and how many are left. At
a limit nothing is saved on her behalf: the options are finish (saved as finished), draft (kept, canvas open, to go on
later), abandon, or leave it as it is. The strokes written past the limit are named as not laid.

**Titles.** A Title: line is read whole, also when the title sits on the next line; quotes and markdown are taken off,
and only the file name is shortened. With no Title line the picture is untitled; `title <words>` names it, and
untitled is also an option. The words --new-canvas, --set-aside, --draft and --title are taken out of a title wherever
they sit; any other --word stays in the title and the reply says so.

**Keep or new.** When the question about the open canvas gets no readable answer, the easel is left as it is and the
question comes up again the next time.

**Colours.** A colour is any of the 148 CSS colour names or a #rrggbb value; `colours` lists the names. A name that is
neither is refused and nothing is painted; the reply gives close names, and says when the word was a number in the
colour's place or a CSS name written with '#'.

**Saving a draft.** `save --draft` keeps a draft copy in brush/drafts/saved and the canvas stays open; it is not a
finished painting. `save` alone is unchanged.

**Strokes.** A stroke result names the defaults that were filled in (for example width 3, or filled with no outline). A
gradient with no box, no region= and no word whole is refused with the ways to give its area, and nothing is painted.
The menu writes its forms with <...> for a number or a colour to fill in; a form word such as x1, colour1, [start] or
<colour> written as it is gets refused, with nothing painted.

**Looks.** In all 5 journaled sittings of 21 and 22 Oct, the first look came back as the vision model saying it could
not see an image, and that answer was shown as what was on the canvas. Such an answer is now reported as no look made;
the stroke list and the measured numbers stay true. It is not kept as a description of the canvas.

**Canvases left open from before a restart.** One met by an open of a new title is now kept as a draft in
brush/drafts/set_aside and closed, with a line saying where; it no longer goes into the paintings folder. Six files from
17 to 20 Oct were saved into the paintings folder that way and are still there, unmoved and unrenamed:
20261017_131743_Simulated_3s_Green_to_Blue_Cycle_carried_over.png,
20261017_155558_GreenBlue_Gradient_Test_carried_over.png,
20261019_170948_--titleFibonacci_Spiral_Rhythm_Test_carried_over.png,
20261020_191519_Fibonacci_Spiral_Test_v4_carried_over.png,
20261020_194143_Hypothetical_Rhythm_Test_Midpoint_Alignment_carried_over.png,
20261020_194754_Gradient_Threshold_Test_v3_carried_over.png.
None of the six was finished by her. Treating any of them as a draft, as a finished piece, or leaving them as they are
are all open; nothing about them changes unless she does something with them.

**Off switches.** Jasper can turn each of the code changes back to the old behaviour with an ASTRA_PAINT_* switch; the
brush tools themselves were fixed directly, and their earlier versions are kept in the backups.
