# Bootstrap significance calibration research

## Purpose

This diagnostic compares the production centered raw-mean circular moving-block
bootstrap against an exploratory HAC-studentized circular moving-block bootstrap.
It is designed to measure empirical Type-I error under controlled synthetic nulls,
not to establish profitability or validate a strategy.

## Candidate statistic

The exploratory method computes the observed one-sided statistic as the sample
mean divided by a Newey-West/Bartlett HAC standard error. Each centered circular
block-bootstrap sample is evaluated using the same studentized statistic. The
bootstrap p-value is the plus-one fraction of resampled statistics at least as
large as the observed statistic.

The default HAC bandwidth is a transparent plug-in rule,
floor(4 * (n / 100)^(2/9)), bounded to [1, n-1]. The default block length is
round(n^(1/3)). These are candidate defaults, not empirically established
optima.

## Calibration grid

The deterministic calibration function compares both methods over:
- Sample sizes 50, 100, and 250.
- AR(1) autocorrelation 0.0, 0.3, 0.5, and 0.7.
- Gaussian and unit-variance Student-t(5) innovations.
- 100 simulated datasets and 199 bootstrap replicates per dataset by default.

Every cell reports empirical rejection frequency, Wilson 95% Monte Carlo interval,
and Monte Carlo standard error. The interval quantifies simulation uncertainty;
it is not a confidence interval for real-market Type-I error.

## Interpretation and guardrails

This grid is a screening experiment. A Monte Carlo interval excluding nominal
alpha is a calibration warning; an interval containing alpha is not proof of
correct size. Synthetic AR(1) processes do not capture volatility clustering,
jumps, structural breaks, conditional heteroskedasticity, nonstationarity,
overlapping trade labels, or data-dependent strategy selection.

The module is diagnostic only. It does not replace the production p-value
routine, change Holm adjustment, change research qualification thresholds, or
authorize any order. A production-method replacement requires broader null
families, higher simulation precision, block-length and bandwidth sensitivity,
independent statistical review, and validation on frozen held-out evidence.
