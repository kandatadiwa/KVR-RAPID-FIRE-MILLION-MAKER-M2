# M2 Statistical Calibration Audit — 1 December 2026

## Decision

**Statistical qualification remains diagnostic-only. No strategy is qualified by these experiments, and no execution permission is granted.**

Two distinct inferential components are under calibration:

1. The production centered circular moving-block bootstrap p-value used by the multiple-testing diagnostic.
2. The portfolio compounded-return moving-block bootstrap confidence gate.

The synthetic experiments below are null-calibration checks. They are not market data, do not estimate profitability, and do not establish that any strategy has an edge.

## Production p-value: independent null calibration

Two independent GitHub Actions runs tested the exact production p-value routine with 1,000 null simulations per scenario and 999 bootstrap replicates per simulation:

- Run [46705646268](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46705646268), base seed 271828.
- Run [46708079306](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46708079306), base seed 424242.

The runs used distinct seeds. Counts are pooled to 2,000 simulations per scenario. Intervals below are 95% Wilson Monte Carlo intervals.

| Synthetic null | n | Rejections / 2,000 | Empirical Type-I error | 95% Monte Carlo interval |
|---|---:|---:|---:|---:|
| Gaussian IID | 50 | 187 | 9.35% | 8.15%–10.71% |
| Gaussian AR(1), rho=0.5 | 50 | 237 | 11.85% | 10.51%–13.34% |
| Gaussian IID | 100 | 159 | 7.95% | 6.84%–9.22% |
| Gaussian AR(1), rho=0.5 | 100 | 190 | 9.50% | 8.29%–10.86% |
| Student-t(5) IID | 50 | 176 | 8.80% | 7.64%–10.12% |
| Student-t(5) AR(1), rho=0.5 | 50 | 209 | 10.45% | 9.18%–11.87% |
| Student-t(5) IID | 100 | 118 | 5.90% | 4.95%–7.02% |
| Student-t(5) AR(1), rho=0.5 | 100 | 176 | 8.80% | 7.64%–10.12% |

Seven of eight pooled intervals lie entirely above the nominal 5% level. The current raw-mean bootstrap p-value routine is therefore not demonstrated to control Type-I error at 5% under these tested nulls.

The production code already withholds family-wise significance pending independent validation. Preserve that restriction. Do not use these p-values as a qualification or execution trigger.

## Raw-mean versus HAC-studentized sensitivity

Run [46708079301](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46708079301) completed 48 paired configurations using 500 null simulations and 999 bootstrap replicates per configuration. It covered Gaussian and standardized Student-t(5) AR(1) nulls, n=50/100, block lengths 4/8/12/16, and HAC lags 4/8/12.

| Method | Mean rejection rate across 48 configurations | Range | Configurations whose 95% Monte Carlo interval contains 5% |
|---|---:|---:|---:|
| Centered raw mean | 10.25% | 8.4%–13.6% | 0 / 48 |
| HAC studentized | 6.95% | 4.4%–10.8% | 27 / 48 |

HAC studentization reduced rejection rates relative to the raw-mean method, but it did not establish calibration across the full predeclared grid. The sensitivity results do not justify selecting the most favourable block length or HAC lag.

A stronger, independent run using 1,000 simulations and 1,999 bootstrap replicates is now configured by the merged confirmation workflow and is pending/running separately. Its results must be reviewed before any inferential-method decision.

## Portfolio compounded-return confidence gate

Run [46708735212](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46708735212) tested the current portfolio confidence gate with 2,000 null simulations and 1,999 bootstrap replicates per scenario at n=100. The zero-mean synthetic return process used volatility 0.5% per event; AR(1) cases used rho=0.5.

| Synthetic null | False qualifications / 2,000 | Rate | 95% Monte Carlo interval |
|---|---:|---:|---:|
| Gaussian IID | 94 | 4.70% | 3.86%–5.72% |
| Gaussian AR(1), rho=0.5 | 105 | 5.25% | 4.36%–6.32% |
| Student-t(5) IID | 75 | 3.75% | 3.00%–4.68% |
| Student-t(5) AR(1), rho=0.5 | 124 | 6.20% | 5.22%–7.34% |

The Student-t(5) autocorrelated case exceeds the nominal 5% rate with its full Monte Carlo interval above 5%. A second independent run covering sample sizes 100 and 250 is in progress; update this audit only after its artifact is available.

## Workflow hardening

PR [#61](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/pull/61) was merged as commit `8677c53e1e8b0be57756791ac4ef948a55ba6a8a`. It:

- disables cancel-in-progress for the long-running high-precision bootstrap confirmation;
- enables manual workflow dispatch; and
- sets the predeclared confirmation workload to 1,000 simulations and 1,999 bootstrap replicates.

The post-merge M2 CI completed successfully. The new high-precision run is tracked at [46711177288](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46711177288).

## Required next steps

1. Retrieve and analyse the completed 1,000 × 1,999 raw/HAC confirmation artifact across all 48 configurations.
2. Retrieve the independent portfolio confidence-gate run covering n=100 and n=250.
3. Investigate better-calibrated inference procedures without tuning on the same confirmation results.
4. Predeclare a new independent null grid and test the candidate procedure under IID, autocorrelated, heavy-tailed, and combined nulls.
5. Retain diagnostic-only status until independent calibration supports a defensible error rate.
6. Only then resume the M2 market-data evidence audit: held-out boundaries, trade counts, regime coverage, costs, and walk-forward robustness.

**Safety boundary:** These experiments do not modify production p-values, qualification thresholds, strategy parameters, risk limits, or execution permissions. Research qualification is not authorization to trade.
