# Story drawing width in the horizontal composition

The Template Story drawing is a horizontal flex parent of a filling PlotCard. The child must shrink to the available inline size while the shared phone vertical PlotCard rule remains unchanged.

| ID | Requirement | Acceptance |
|---|---|---|
| STW001 | Filling PlotCard and Stage stay inside the Story drawing card at390and768CSSpx; responsive SVG branch uses actual bounded width. | Installed real-browser four-story/ENES/lightdark geometry and G10 checks. |
| STW002 | Every SVG label and pointer control stays visible/reachable without hidden text, smaller fonts or gate changes. | Installed drawingText,scrolls,reach and representative wide-font contexts. |
| STW003 | Shared SHW075vertical phone behavior, method/routing/fixtures and existing206testassertions remain byte-identical. | Exact source/runtime delta and full consumer gate. |

Implementation: use a Template-specific direct filling PlotCard selector with flex:1 1 0 and min-width:0. Add ancestor min-width only where actual rendered measurements require it. The shared shell styles are unchanged. Source-only checks and focused geometry do not replace the complete original five-size/ENES/theme/Focus/Story/wide-font acceptance.
