# Least-favourable HAC candidate v5 — synthetic power study

## Purpose

The candidate passed the predeclared 54-cell synthetic null confirmation. This separate study estimates its sensitivity under hypothetical positive mean log-return drifts. It does not use market data and cannot establish a trading edge or profitability.

## Frozen method

- Candidate: least-favourable finite-sample HAC t-statistic on mean log returns.
- Critical values remain exactly 3.7748544542915323 (n=100), 3.372077837920979 (n=250), and 3.1692089484085564 (n=500).
- Source: independent null confirmation run 46738504887, artifact 15535284262; development JSON SHA-256 23e51f33bfab4629bcb071129242cac522d8729be920e3c9edbdddda2e6f9ebf.
- No method, critical value, sample-size, or process parameter is re-estimated in this power study.

## Predeclared alternative grid

- Distributions: Gaussian, standardized Student-t(5), standardized Student-t(3).
- Processes: IID; AR(1) rho=0.5; AR(1) rho=0.75; GARCH(1,1); AR(1) rho=0.5 plus GARCH(1,1); AR(1) rho=0.75 plus GARCH(1,1).
- Sample sizes: 100, 250, 500.
- Positive mean log-return drifts per synthetic observation: 0.00025, 0.0005, 0.001, 0.002.
- 2,000 simulations per scenario; 216 total cells; seed 4,040,404.
- The null generators, volatility scale, burn-in, and HAC bandwidth rule are unchanged from the null-calibration study.
- Report pointwise 95% Wilson intervals for descriptive power estimates; no cell selection or tuning rule is applied.

## Interpretation boundary

A high synthetic power estimate only indicates sensitivity to that specified artificial drift under the chosen generator. It is not a forecast, a market return estimate, a profitability claim, or a strategy GO. Low power is not grounds to alter critical values using this dataset. Any new method or critical values would require a separately predeclared development and independent confirmation programme.
