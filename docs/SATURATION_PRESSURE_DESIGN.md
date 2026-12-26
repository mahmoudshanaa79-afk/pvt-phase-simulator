# Module 8 saturation-pressure design

This module calculates isolated bubble-point and dew-point pressures at fixed
temperature with the Peng–Robinson EOS. It does not trace a phase envelope,
locate a critical point, or claim retrograde or global-continuation handling.

## Bubble point

At the bubble point the fixed parent liquid composition is `x = z`, vapor
fraction approaches zero, and an infinitesimal normalized vapor `y` appears.
At equal pressure:

\[
z_i\phi_i^L P=y_i\phi_i^V P,
\qquad K_i=\frac{y_i}{z_i}=\frac{\phi_i^L}{\phi_i^V}
\]

The saturation objective is therefore:

\[
F_b(P)=\sum_i z_iK_i(P)-1
\]

The parent liquid uses the smallest mechanically stable root and the incipient
vapor uses the largest mechanically stable root.

## Dew point

At the dew point the fixed parent vapor composition is `y = z`, vapor fraction
approaches one, and an infinitesimal normalized liquid `x` appears:

\[
x_i\phi_i^L P=z_i\phi_i^V P,
\qquad K_i=\frac{z_i}{x_i}=\frac{\phi_i^L}{\phi_i^V}
\]

The saturation objective is:

\[
F_d(P)=\sum_i\frac{z_i}{K_i(P)}-1
\]

The parent vapor uses the largest mechanically stable root and the incipient
liquid uses the smallest mechanically stable root.

These are the beta-zero and beta-one endpoint relations of Rachford–Rice, but
saturation pressure is not obtained by merely forcing beta to an endpoint.
Pressure, both PR phase states, incipient composition, and component fugacity
equilibrium must be satisfied together.

## Wilson estimates

Define the pressure-like Wilson factor:

\[
C_i=P_{c,i}\exp\left[5.373(1+\omega_i)
\left(1-\frac{T_{c,i}}T\right)\right]
\]

Then:

\[
P_{bubble}^{Wilson}=\sum_i z_iC_i
\]

\[
P_{dew}^{Wilson}=\left(\sum_i\frac{z_i}{C_i}\right)^{-1}
\]

These finite positive values initialize the pressure search and K-values only;
they are not reported as EOS-equilibrium saturation pressures.

## Inner incipient-composition iteration

At every trial pressure the parent composition remains exactly `z`. Wilson
K-values initialize immutable log K-values. For a bubble calculation, trial
vapor log weights are `ln(z_i) + ln(K_i)`; for a dew calculation, trial liquid
log weights are `ln(z_i) - ln(K_i)`. Log-sum-exp normalization preserves zero
feed support and avoids avoidable overflow.

The parent and normalized incipient phase are evaluated with the shared Module
7 phase evaluator and explicit immutable binary-interaction provenance. The
equilibrium target is:

\[
\ln K_i^{new}=\ln\phi_i^L-\ln\phi_i^V
\]

The optional fixed damping factor applies in log-K space:

\[
\ln K_i^{next}=\ln K_i+\lambda(\ln K_i^{new}-\ln K_i),
\qquad 0 < \lambda \le 1.
\]

`lambda = 1` is the exact historical update. The full difference between the
EOS target and current log K remains the convergence residual; the smaller
damped movement cannot establish convergence. Damping changes only the
numerical path, not the pressure objective or equilibrium equations.

The independently enabled Module 12 vector-secant accelerator is shared with
flash. From consecutive current/target pairs it forms the documented
`tau = -(r^T y)/(y^T y)` proposal in log-K space, subjects it to finite,
residual-history, predicted-improvement, direction, denominator, and step-size
safeguards, and otherwise returns the ordinary fugacity-ratio target. The
accepted or fallback target is then damped exactly once. Each inner iteration
records the acceleration disposition. Outer pressure objectives, trivial-state
rejection, final fugacity equality, and all convergence tolerances continue to
use the raw EOS state and are unchanged. Acceleration is disabled by default.

The normalized incipient fixed point can converge at a pressure that is not a
saturation pressure. Away from the outer root, normalization introduces one
common fugacity mismatch. Consequently the live inner convergence gates are
maximum log-K update and incipient-composition change, both `<= 1e-10`; final
component fugacity equality is required only together with the outer objective.
Every inner iteration, phase root candidate, mechanical classification,
diagnostic, and failure is retained.

### Trivial-state rejection

Successive substitution also has a trivial fixed point at which the incipient
phase *is* the parent phase. There every `K_i = 1`, so both objectives collapse
to `sum(z_i) - 1 = 0` identically, at any single-phase pressure. The objective
therefore cannot distinguish a trivial state from a saturation boundary, and a
trivial state must be rejected before it can supply an outer objective value.

A converged multicomponent inner state is rejected as exactly trivial when
every active `|ln(K_i)| <= 1e-8`, matching the Module 6 trivial-composition
scale. Module 15.2 adds a separate near-trivial same-phase policy. It rejects a
candidate only when all three measured indicators collapse simultaneously:
maximum active `|ln K_i| <= 2e-3`, maximum parent/incipient composition
separation `<= 5e-4`, and selected-root separation `<= 1e-4`. Fugacity equality
alone cannot distinguish this numerical equilibrium branch because the same
phase is necessarily in equilibrium with itself.

The three-way condition is empirical and conservative, not a critical-point
detector. Across 88 frozen valid multicomponent saturation/envelope states the
ordinary minima are much larger. The closest accepted Module 15.1 critical-
region point measures approximately `(3.03e-4, 1.51e-4, 2.43e-4)` in log-K,
composition, and root separation, while the deliberately generated false
collapses measured at most `(1.10e-3, 2.19e-4, 7.46e-5)`. The first two signals
overlap a real near-critical state, so neither is safe alone; the root bound
supplies the observed separation and all three must agree.

Pure or effectively pure feeds are excluded from both multicomponent tests
because `K = 1` and equal compositions are precisely their genuine coexistence
conditions. For one active component, two distinct mechanically stable roots
supply the physical protection.

Rejecting these states can leave a genuine boundary without a usable bracket,
because the non-trivial incipient branch does not always extend past the
saturation pressure on the grid. That is reported as `NOT_FOUND` rather than
resolved; converting a trivial state into a saturation pressure would be worse.

## Outer logarithmic-pressure solve

User bounds must be finite, positive, and strictly ordered. The Wilson estimate
is clipped only for choosing a search center; returned pressure is never forced
into the bounds. A deterministic logarithmic grid evaluates fully converged
inner problems from the lower bound through the Wilson center to the upper
bound. Failed inner evaluations are not usable objective values.

Adjacent usable evaluations with opposite objective signs form candidate
brackets, and a grid point whose objective is already within `1e-8` of zero is
an exact hit. An exact hit also changes sign against its neighbour, so brackets
touching an exact-hit pressure are discarded as the same root seen twice. The
remaining exact hits and brackets are then counted together: more than one
distinct apparent root returns `INCONCLUSIVE`, and none returns `NOT_FOUND`.
Counting the two kinds separately would let one exact hit plus one genuinely
separate bracket pass as a unique answer.

A sign change spanning a failed evaluation is never trusted, so a root can be
missed and honestly reported as `NOT_FOUND`.

**Hidden-root refinement (P2, 30 October 2026).** A root can also sit unseen
next to a failed evaluation while the grid sees exactly one other root. The
answer would then look unique when it is not. When the grid finds exactly one
apparent root, each interval with one usable and one failed end is therefore
walked from the usable end toward the failed end. The walk takes
`BOUNDARY_REFINEMENT_STEPS = 40` log-pressure steps and stops at the first
failed evaluation. A sign change or exact hit found on the walk makes the
result `INCONCLUSIVE`, with the `HIDDEN_SATURATION_ROOT` diagnostic beside the
usual multiple-root reason. The walk's evaluations are recorded in the history.
On the May (2015) dataset this changes nine dew results from apparently unique
to ambiguous. Each second root was confirmed independently
(`tools/run_hidden_dew_root_check.py`). No bubble result and no envelope test
changed.

**Empty scans and walks that stop short (P7 and P8, 1 November 2026).** The
walk now also runs when the grid finds no root. If it finds exactly one sign
change, that bracket is solved as usual and the result carries
`BOUNDARY_SATURATION_ROOT`. Near a mixture critical point the inner iteration
at a grid node just above the root collapses to the trivial solution, so this
case was reported `NOT_FOUND` although a root exists. The walk can also stop at
a failed evaluation one step before a sign change. When an interval's walk
finds nothing, a bounded local Newton solve of the full saturation system
(`_attempt_saturation_newton`, seeded with the last converged walk state and
limited to the rest of the interval) checks for a root there. Its root counts
only when Newton converges, the pressure lies strictly inside the interval and
the incipient composition keeps at least
`BOUNDARY_ROOT_MINIMUM_DISTINCTNESS_RATIO = 0.5` of the last walk state's
distance from the feed. The last condition rejects Newton landing on the
trivial solution, which happens at CH4+C2 012 (bubble, 4.67 MPa, incipient
composition within 6e-5 of the feed). A Newton-confirmed root only ever makes a
result `INCONCLUSIVE` (a second root, `HIDDEN_SATURATION_ROOT`) or, when it is
the only root found, `INCONCLUSIVE` with `SATURATION_ROOT_UNBRACKETED`; it is
never reported as the pressure. On May (2015) this recovers nine bubble states
and turns four CH4+C2 dew states (008, 009, 013, 017) into ambiguous ones.
Their second roots are confirmed without the scan by
`tools/run_hidden_dew_root_check.py` (`docs/investigations/hidden_dew_root_check.csv`):
009, 013 and 017 by PR's bubble isotherm, and 008, whose upper root lies beyond
the last converged bubble solve, by tracing the dew branch of its vapour.
The optional Newton layer is a local solve from
the Wilson estimate, used for continuation. It returns the root near that
estimate and does **not** certify uniqueness; only this scanning path does. One bracket is solved in `ln(P)`
with bracketed `brentq`, never Newton alone. The final pressure state is
reconstructed from a fresh, fully converged inner solve rather than borrowing a
partially converged state.

The outer dimensionless objective tolerance is `1e-8`. Pressure endpoints,
objective values, all search evaluations, solver iteration metadata, and the
final reconstruction remain immutable.

## Final convergence and failure policy

A result is `CONVERGED` only when:

- the bracketed pressure solver and final inner problem converge;
- `|F_b|` or `|F_d| <= 1e-8`;
- maximum inner log-K residual and composition change are `<= 1e-10`;
- the incipient composition sum residual is `<= 1e-10`;
- maximum active-component `|ln(f_i^{incipient})-ln(f_i^{parent})| <= 1e-8`;
- parent and incipient roots are mechanically stable;
- a multicomponent state passes the shared exact/near-trivial phase-distinction
  policy;
- pressure and every required value are finite and in-domain;
- no unresolved failure remains.

The result is not converged merely because pressure change is small. Bracketing
failure, multiple apparent roots, inner non-convergence, marginal-only roots,
component underflow, K overflow/underflow, fugacity failure, provenance
mismatch, oscillation, stagnation, or a failed final reconstruction remains
explicitly `NOT_FOUND`, `INCONCLUSIVE`, or `FAILED`.

For a pure component, a valid saturation evaluation requires distinct liquid
and vapor roots; otherwise the identical one-root fugacity ratio would create a
spurious zero objective at every single-phase pressure.

Every reconstructed two-phase state also passes a shared physical phase-role
gate. Outside the existing `1e-8` selected-root distinguishability dead band,
a bubble calculation requires `Z_parent < Z_incipient` and a dew calculation
requires `Z_parent > Z_incipient`. Roots inside the dead band are treated as
ordering-ambiguous rather than forced into an inequality. A clearly inverted
caller-provided log-K seed is discarded after an evaluable trial and normal
Wilson initialization is used; unusual near-unity seeds are not banned
pre-emptively. If their Newton trajectory later supplies combined evidence of
same-phase collapse, that numerical branch is rejected and the historical
solver retries from normal initialization. Historical inner and Newton
trial/final acceptance use the same phase-distinction and phase-role rules, and
the requested saturation kind is never silently changed.

## When the bubble-point search fails: following the curve (P15)

Close to a mixture critical point the bubble point lies where the liquid and the
vapour are almost alike. The pressure search can then step over it
(`SATURATION_BRACKET_NOT_FOUND`) or confirm it without being able to bracket it
(`SATURATION_ROOT_UNBRACKETED`). Only after one of these two endings, and only for
a bubble point, `eos/bubble_curve.py` looks for it another way.

It starts at the boiling point of a pure component, at the same temperature, and
moves the composition in a straight line to the feed. The unknowns are the position
on that line, `ln K_i`, and the logarithms of the two molar volumes; the equations
are equal fugacity, vapour fractions that add up to one, and equal pressure. The
curve is followed by its arc length, through the feed and on to its end. At a
critical point the equations are singular, so the last short piece is crossed in one
jump and the critical state is interpolated. Every pure component that can boil at
this temperature is used as a start.

The curve only supplies a starting state. A pressure is reported when all of this
holds:

1. every followed curve that reaches the feed gives the same single pressure, within
   a relative 1e-6;
2. the engine's own Newton solve converges from that state;
3. the result passes the final gates above, unchanged;
4. the liquid 0.1 % above the pressure is stable.

It then carries `SATURATION_BUBBLE_CURVE_FOLLOWED`, and the failed search stays in
its history. If every curve ends at a critical point before the feed, the failure
stays a failure, with `SATURATION_BEYOND_CRITICAL_POINT` added: the model has no
bubble point to find on these curves. In every other case the search's own result is
returned unchanged. A search that saw several roots is never settled this way.

A starting guess from the caller, a lower inner iteration limit, or
`follow_bubble_curve=False` switches this off. The envelope tracers use the last
one, so their results are what they were.

## Optional Module 15 Newton layer

`saturation_newton_enabled=False` preserves the exact historical workflow
above. When enabled, a local square system of active-component logarithmic
fugacity-equality residuals is attempted before the pressure grid. Its unknowns
are the `m-1` direct incipient simplex coordinates and `ln(P)`. The analytical
Jacobian uses Module 13 fixed-root derivatives, including the explicit
derivative of `-ln(w_i)`, and `numpy.linalg.solve` with a `1e12` condition
safeguard.

Every step is globalized by deterministic residual-norm backtracking and must
preserve pressure bounds, the open active simplex, mechanical root identity,
phase role, and the existing trivial-state exclusion. Full raw equilibrium
residual convergence is required; a small step never suffices. A converged
candidate, including one produced on the final permitted iteration, is freshly
reconstructed and subjected to all Module 8 physical
gates. Any unsuitable seed, invalid derivative, singular/ill-conditioned
Jacobian, rejected line search, root ambiguity, non-convergence, or final-gate
failure invokes the complete historical solver. See
`NEWTON_SATURATION_DESIGN.md` for equations, controls, verification, and the
benchmark.

## Limitations

This is a deterministic isolated-pressure solver using optional fixed damping,
optional safeguarded vector-secant acceleration, an optional local safeguarded
Newton first layer, and finite search bounds.
Neither numerical control is a convergence guarantee. The solver does not prove
that all roots have been found, trace retrograde branches, identify the critical
point, or replace experimental validation and authoritative property or
binary-interaction data.
