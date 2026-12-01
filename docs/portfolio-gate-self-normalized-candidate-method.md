# Self-normalized portfolio-gate candidate — predeclared design

## Separation and status

This is a separate research-only candidate. It is not imported by the production API, portfolio qualification path, multiple-testing family, order engine, or risk controls. It does not replace the production percentile gate or prior failed candidates.

## Candidate statistic

The null hypothesis is:

`H0: E[log(1 + simple_return)] <= 0`

For log returns `x_t`, define partial sums `S_t = sum(x_1, ..., x_t)` and the partial-sum bridge `B_t = S_t - (t/n) S_n`. The candidate statistic is:

`T_n = sqrt(n) * S_n / sqrt(sum(B_t^2, t=1..n))`

The denominator self-normalizes the total return by the path's own partial-sum variation. It does not estimate a HAC bandwidth or resample blocks. The one-sided lower mean-log-return bound is:

`mean(x) - c * sqrt(sum(B_t^2)) / n^(3/2)`

where `c = 6.82`. The candidate requires this lower bound to be strictly positive and retains the minimum 100 observations and five active folds.

## Frozen reference critical value

The 97.5th-percentile reference was simulated from Gaussian random walks independently of the strategy null grid:

- 500,000 paths each at n=100 and n=250.
- NumPy 2.3.5 `default_rng` (PCG64), seeds 8675409 and 8675559 respectively.
- The one-sided 97.5th percentile estimates were 6.7612656682 (n=100) and 6.7352973404 (n=250).
- The 99% upper order-statistic bounds used one-based order index 487,756 and were 6.8051273189 and 6.7804728218.
- The frozen critical value is rounded upward to 6.82 for both supported sample sizes.

The implementation deliberately rejects sample sizes other than 100 and 250. Do not extrapolate the candidate to other sample sizes without a separate predeclared reference calculation and null screen.

## Frozen null calibration grid

- Distributions: Gaussian and standardized Student-t(5).
- Processes: IID, AR(1) rho=0.5, GARCH(1,1), and combined AR(1)+GARCH(1,1).
- Sample sizes: 100 and 250; 16 total scenarios.
- Zero-mean log returns; 0.5% volatility per event; 500-step burn-in.
- GARCH(1,1): omega=0.04, alpha=0.08, beta=0.88, unconditional variance 1.
- Development: 400 simulations per scenario, seed 2236067977.
- Independent confirmation (only if development passes): 2,000 simulations per scenario, seed 3141592653.

Each scenario reports pointwise 95% Wilson intervals and Bonferroni simultaneous Wilson intervals across all 16 cells. The target is 2.5% one-sided false qualification. The screen fails if any simultaneous lower bound exceeds 2.5% or any observed false-qualification rate exceeds 5%.

A non-failing development screen is only permission to run the independent confirmation. A non-failing confirmation is absence of detected inflation at the tested Monte Carlo precision, not proof of exact calibration, adequate power, market validity, profitability, or a strategy GO.

## Safety boundary

All outputs are synthetic null diagnostics. The candidate remains diagnostic-only regardless of result. Production inference, qualification thresholds, strategy parameters, risk limits, and execution permissions remain unchanged.
