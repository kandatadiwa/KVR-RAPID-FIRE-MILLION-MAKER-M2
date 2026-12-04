# Portfolio confidence-gate candidate: predeclared method and confirmation design

## Status and separation

This is a research-only candidate created after independent null confirmation showed excess false qualifications for the existing percentile gate. It is not connected to the API, production qualification path, order logic, risk controls, or execution permissions. The existing gate remains unchanged.

## Why a separate candidate is warranted

The existing gate bootstraps compounded simple returns and qualifies when the lower endpoint of a two-sided 95% percentile interval is above zero. That lower endpoint corresponds to a 2.5% one-sided tail under a calibrated continuous null. The independent n=100/250 confirmation showed seven of eight pointwise Monte Carlo intervals wholly above 2.5%, with the clearest inflation under AR(1) dependence at n=100.

The existing null generator used zero-mean simple returns. The candidate instead states the null directly in the metric being tested: non-positive mean log return, where cumulative compounded return is `exp(sum(log(1+r))) - 1`.

## Candidate statistic

1. Convert each simple net return to a log return, `x_t = log(1 + r_t)`.
2. Estimate the observed mean log return and a Newey-West/Bartlett HAC standard error. The bandwidth is fixed to `floor(4 * (n/100)^(2/9))`, bounded to `[1,n-1]`.
3. Center the observed log returns under the null and resample circular blocks of fixed length `ceil(n^(1/3))`.
4. For each bootstrap sample, calculate the studentized mean using the same HAC bandwidth.
5. Use the 97.5th percentile of the null bootstrap-t distribution to construct a one-sided 97.5% lower confidence bound. This preserves the existing gate's effective 2.5% one-sided tail; it does not relax the criterion.
6. Report the plus-one one-sided bootstrap p-value. A candidate pass requires both a positive lower log-return bound and p-value no greater than 0.025, plus the existing minimum 100 observations and five active folds.

The candidate is a distinct inferential procedure. No results from the confirmation run are used to choose the bandwidth or block-length rules.

## Frozen independent null grid

The independent confirmation workflow fixes the following before running:

- 2 distributions: Gaussian and standardized Student-t(5).
- 4 processes: IID, AR(1) with rho=0.5, GARCH(1,1), and AR(1)+GARCH(1,1) with rho=0.5.
- 2 sample sizes: 100 and 250.
- 16 total scenarios; 1,000 independent simulations per scenario; 499 bootstrap replicates per simulation.
- Log-return volatility 0.5% per event; seed 8675309; 500-step burn-in.
- GARCH(1,1): omega=0.04, alpha=0.08, beta=0.88, unconditional variance 1.
- Each simulated process has zero mean log return. Simple returns are obtained by `expm1(log_return)`, so they remain strictly greater than -100%.

The Gaussian/Student-t dimension tests light and heavy tails. AR(1) tests serial dependence. GARCH tests volatility clustering. AR(1)+GARCH tests combined serial dependence and conditional heteroskedasticity under both innovation distributions.

## Predeclared calibration screen

Each scenario reports a pointwise 95% Wilson interval and a Bonferroni simultaneous Wilson interval across all 16 cells. The target is 2.5% one-sided false qualification. The screen fails if any simultaneous interval's lower bound exceeds 2.5%, or if any observed false-qualification rate exceeds the looser 5% ceiling. A non-failing screen is only an absence of detected inflation at this Monte Carlo precision; it is not proof of exact calibration, adequate power, market validity, or profitability.

## Safety boundary

The candidate method remains isolated and diagnostic-only regardless of the result. It does not replace the production percentile gate, alter Holm correction, strategy parameters, risk limits, or execution permissions. No synthetic result is a strategy GO.
