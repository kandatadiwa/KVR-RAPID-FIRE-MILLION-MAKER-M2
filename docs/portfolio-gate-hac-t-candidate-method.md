# HAC t-reference portfolio-gate candidate — predeclared design

## Separation and status

This is a separate research-only candidate. It is not imported by the production API, portfolio qualification path, multiple-testing family, order engine, or risk controls. It does not replace the production percentile gate or either failed candidate.

## Method

The candidate tests the null hypothesis:

`H0: E[log(1 + simple_return)] <= 0`

1. Convert each simple return to a log return with `log1p`.
2. Estimate the mean and Newey-West/Bartlett HAC standard error.
3. Set the HAC lag count to `floor(4 * (n / 100)^(2/9))`, bounded to `[1, n-1]`.
4. Define a dependence-block width of `2 * HAC_lag + 1`. The effective block count is `floor(n / dependence_block_width)`; the reference degrees of freedom are that count minus one.
5. Use the one-sided 97.5th percentile of a Student-t reference distribution. The t critical value is evaluated using a Cornish-Fisher expansion through order `df^-4`.
6. The candidate reports a lower mean-log-return bound and its compounded-return equivalent. A pass requires the lower bound to be strictly positive and the existing minimum of 100 observations and five active folds.

The block-count degrees-of-freedom rule is a deliberately conservative small-sample approximation motivated by the number of dependence-width blocks. It is not an exact finite-sample result for arbitrary dependence or conditional heteroskedasticity. The simulation grid is therefore mandatory; theoretical motivation alone does not establish calibration.

## Frozen development grid

- Distributions: Gaussian and standardized Student-t(5).
- Processes: IID, AR(1) with rho=0.5, GARCH(1,1), and combined AR(1)+GARCH(1,1).
- Sample sizes: 100 and 250; 16 total scenarios.
- Zero mean log return; 0.5% volatility per event; 500-step burn-in.
- GARCH(1,1): omega=0.04, alpha=0.08, beta=0.88, unconditional variance 1.
- Development: 400 simulations per scenario, seed 141421356.
- Independent confirmation (only if the development screen passes): 2,000 simulations per scenario, seed 1732050807.
- The candidate does not use bootstrap resampling; the reference distribution is the predeclared Student-t approximation.

## Frozen calibration screen

Each scenario reports a pointwise 95% Wilson Monte Carlo interval and a Bonferroni simultaneous Wilson interval across all 16 scenarios. The primary false-qualification target is 2.5%, matching the one-sided lower tail implied by the existing two-sided 95% lower endpoint. The screen fails if any simultaneous interval's lower endpoint exceeds 2.5%, or any observed false-qualification rate exceeds 5%.

A non-failing development screen is only permission to spend resources on the independent confirmation. A non-failing independent screen is absence of detected inflation at the tested Monte Carlo precision, not proof of exact calibration, adequate power, market validity, profitability, or a strategy GO.

## Safety boundary

All outputs are synthetic null diagnostics. The candidate is diagnostic-only regardless of result. Production inference, qualification thresholds, strategy parameters, risk limits, and execution permissions remain unchanged.
