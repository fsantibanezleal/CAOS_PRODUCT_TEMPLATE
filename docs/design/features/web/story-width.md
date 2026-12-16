# Story container composition and measured drawing width

## Prospective design (2026-12-15, Template245)

The single-child template-story-card is a Template-owned flex container. Its previous row axis combined with the shared phone PlotCard flex:none constraint let intrinsic inline width survive. A local .caos-plot selector repaired geometry but violates the reserved-class contract; the actual develop web-baseline failure rejects that implementation.

The selected design changes only this container to flex-direction:column and min-width:0. The shared PlotCard is naturally stretched across the cross axis instead of relying on horizontal flex shrink. The existing direct-child rule, Shell SHW075 vertical flex:none constraint, all labels/fonts/controls, responsive SVG width branches and numerical data remain unchanged. The reserved selector is removed, with no new Shell API, alias selector or private-part styling. Existing overflow declarations do not constitute acceptance; actual plot/Stage/SVG rectangles, label geometry and control reach must fit.

## Acceptance

Run the complete web baseline, unchanged SDD and relevant cheap guards; normal build includes codegen currency, types, Vite and materialized routes using the actual published source commit. The existing installed-browser probe measures all34 EN/ES/theme/390/768/wide-font contexts and470 pointer reach checks with installed G10/G5 logic. Root owns the complete1226-state five-size Focus/Story/wide-font gate before release acceptance. Previous820-failure and1226-pass scopes remain exact; a focused pass does not supersede the full gate. Source pin0.26.4 and local packed0.26.5 unpublished runtime are reported separately.

The installed 0.26.7 release is checked separately against the public registry and the full consumer gate.
