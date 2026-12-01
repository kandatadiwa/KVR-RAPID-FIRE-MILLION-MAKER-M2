# Least-favourable finite-sample HAC candidate — predeclared development design

## Separation

This candidate is a separate diagnostic research method. It is not imported by the production API, existing portfolio confidence gate, multiple-testing family, order engine, risk controls, or execution permissions. The production gate and all earlier candidates remain unchanged.

## Statistic

The null hypothesis is:

\`H0: E[log(1 + simple_return)] <= 0\`

For each sample, the candidate calculates the mean log return and a Newey-West/Bartlett HAC standard error using the fixed lag rule:

\`floor(4 * (n / 100)^(2/9))\`, bounded to \`[1, n-1]\`.

The test statistic is the mean log return divided by its HAC standard error. The one-sided target remains 2.5%, matching the lower-tail requirement of the existing two-sided 95% interval.

## Least-favourable critical-value construction

For each supported sample size (100, 250, 500), the calibration sample contains 3,000 simulations in each of 18 predeclared distribution/process cells. For each cell, the 97.5th-percentile upper order-statistic bound is calculated using the exact binomial order-statistic bound with 99% family-wise coverage across all 54 distribution/process/sample-size cells. The candidate critical value for that sample size is the maximum of those 18 upper bounds.

The critical value is not selected from the development holdout or independent confirmation outcomes. It is derived only from the separate calibration seed and frozen before either evaluation sample is generated.

## Frozen null grid

- Distributions: Gaussian, standardized Student-t(5), and standardized Student-t(3).
- Processes: IID; AR(1) rho=0.5; AR(1) rho=0.75; GARCH(1,1); AR(1) rho=0.5 plus GARCH(1,1); AR(1) rho=0.75 plus GARCH(1,1).
- Sample sizes: 100, 250, and 500; 54 total scenarios.
- Zero-mean log returns; 0.5% volatility per event; 500 burn-in observations.
- GARCH(1,1): omega=0.04, alpha=0.08, beta=0.88, unconditional variance 1.
- AR(1) recursion uses the stationary variance-preserving innovation scale \`sqrt(1-rho^2)\`.
- Calibration: 3,000 simulations per scenario, base seed 1,010,101.
- Independent development holdout: 2,000 simulations per scenario, base seed 2,020,202.
- Independent confirmation: 5,000 simulations per scenario, seed 3,030,303, across the same frozen 54-cell grid. The critical values are frozen at 3.7748544542915323 (n=100), 3.372077837920979 (n=250), and 3.1692089484085564 (n=500), sourced from development run 46737808296 / artifact 15536338460 (development JSON SHA-256 `23e51f33bfab4629bcb071129242cac522d8729be920e3c9edbdddda2e6f9ebf`). The independent confirmation must not be used to alter the candidate.

The calibration and holdout use separate deterministic per-scenario seed streams. The confirmation seed is distinct from both.

## Frozen development screen

Each holdout scenario reports a pointwise 95% Wilson interval and a Bonferroni simultaneous Wilson interval across all 54 cells. The screen fails if any simultaneous lower endpoint exceeds 2.5% or any observed false-qualification rate exceeds 5%. A passing screen is only permission to run the independent confirmation; it is not proof of exact calibration, power, market validity, profitability, or a strategy GO.

## Independent confirmation result

The frozen confirmation completed in run [46738504887](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46738504887), artifact 15535284262. It used 5,000 simulations per scenario, seed 3,030,303, and the unchanged 54-cell null grid and critical values. There were 1,396 false qualifications across 270,000 simulations (0.517% aggregate); the maximum per-cell rate was 1.64%. The maximum Bonferroni simultaneous Wilson upper endpoint was 2.3495%, below the 2.5% target, and all 54 simultaneous intervals were entirely below target. This is synthetic null calibration evidence only. The candidate remains diagnostic-only; statistical power and real broker market-data validity are still unassessed.

## Safety boundary

All results are synthetic null diagnostics. The candidate remains disconnected from production regardless of outcome. No production inference, qualification threshold, strategy parameter, risk control, or execution permission is changed.
