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

An additional 1,000-simulation comparison completed in run [46718718869](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46718718869), artifact **15526832835**, on source commit `87c83852b8e88a80bde12f2da0eb26d3e6b5fdbd`. It used seed 424243, 999 bootstrap replicates per simulation, alpha 5%, n=50/100, rho=0/0.5, Gaussian and standardized Student-t(5) innovations, the default n^(1/3) block length, and automatic HAC bandwidths (3 for n=50, 4 for n=100).

| Synthetic null | n | Raw-mean rejections / 1,000 | Raw rate (95% Wilson CI) | HAC rejections / 1,000 | HAC rate (95% Wilson CI) |
|---|---:|---:|---:|---:|---:|
| Gaussian IID | 50 | 59 | 5.9% (4.6%–7.5%) | 54 | 5.4% (4.2%–7.0%) |
| Gaussian AR(1), rho=0.5 | 50 | 94 | 9.4% (7.7%–11.4%) | 59 | 5.9% (4.6%–7.5%) |
| Gaussian IID | 100 | 61 | 6.1% (4.8%–7.8%) | 61 | 6.1% (4.8%–7.8%) |
| Gaussian AR(1), rho=0.5 | 100 | 99 | 9.9% (8.2%–11.9%) | 65 | 6.5% (5.1%–8.2%) |
| Student-t(5) IID | 50 | 73 | 7.3% (5.8%–9.1%) | 70 | 7.0% (5.6%–8.8%) |
| Student-t(5) AR(1), rho=0.5 | 50 | 122 | 12.2% (10.3%–14.4%) | 78 | 7.8% (6.3%–9.6%) |
| Student-t(5) IID | 100 | 61 | 6.1% (4.8%–7.8%) | 56 | 5.6% (4.3%–7.2%) |
| Student-t(5) AR(1), rho=0.5 | 100 | 100 | 10.0% (8.3%–12.0%) | 74 | 7.4% (5.9%–9.2%) |

Across the eight cells, mean rejection frequency was 8.36% for the raw-mean method and 6.46% for HAC studentization. The raw rate exceeded the HAC rate in seven of eight paired cells (mean paired difference 1.90 percentage points); the paired Monte Carlo intervals excluded zero in the four autocorrelated cells. Nevertheless, four of eight HAC pointwise intervals still lay wholly above the nominal 5% level. This is evidence of improvement, not calibration. The candidate must not be promoted on the basis of lower rejection rates alone.

The higher-precision 1,000 × 1,999, 48-configuration confirmation remains a separate experiment. Run [46711177288](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46711177288) was still running at this audit update. An optimized-source repeat, run [46718718845](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46718718845), is queued behind it; do not cancel either run.

## Predeclared 48-configuration block/HAC sensitivity

Run [46718718933](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46718718933), artifact **15525327336**, completed on source commit `87c83852b8e88a80bde12f2da0eb26d3e6b5fdbd`. It used seed 424244, 250 null simulations and 399 bootstrap replicates per cell. The predeclared grid was Gaussian and standardized Student-t(5), n=50/100, AR(1) rho=0.5, block lengths 2/4/8, and HAC lags 0/2/4/8: 48 paired configurations, each reporting raw-mean and HAC-studentized results. It is a lower-precision sensitivity screen; its intervals are pointwise 95% Wilson intervals, not simultaneous intervals.

| Method | Mean rejection rate across 48 configurations | Range | 95% intervals containing 5% | Intervals wholly above 5% |
|---|---:|---:|---:|---:|
| Centered raw mean | 12.60% | 7.6%–19.2% | 4 / 48 | 44 / 48 |
| HAC studentized | 9.75% | 4.8%–19.2% | 10 / 48 | 38 / 48 |

By distribution and sample size:

| Null | n | Raw mean rate | Raw intervals containing / above 5% | HAC rate | HAC intervals containing / above 5% |
|---|---:|---:|---:|---:|---:|
| Gaussian AR(1), rho=0.5 | 50 | 12.13% | 0 / 12 | 9.53% | 1 / 11 |
| Gaussian AR(1), rho=0.5 | 100 | 9.47% | 4 / 8 | 6.77% | 9 / 3 |
| Student-t(5) AR(1), rho=0.5 | 50 | 13.33% | 0 / 12 | 10.50% | 0 / 12 |
| Student-t(5) AR(1), rho=0.5 | 100 | 15.47% | 0 / 12 | 12.20% | 0 / 12 |

Across paired cells, raw rejection exceeded HAC in 45/48, tied in one, and was lower in two; mean paired difference was 2.85 percentage points. The paired Monte Carlo difference interval excluded zero in 31/48 cells. HAC bandwidths 4/8 generally reduced rejection relative to lag 0/2, but the heavy-tailed AR(1) cells remained severely inflated. This is not evidence for choosing a favourable lag or block length: no configuration may be selected from this sensitivity grid for production use.

The result independently reinforces the earlier conclusion: HAC studentization can reduce raw-mean over-rejection, but it does not establish 5% calibration across the predeclared dependence/heavy-tail grid. The separate 1,000 × 1,999 confirmation remains the decisive pending experiment.

## Portfolio compounded-return confidence gate

Run [46708735212](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46708735212) tested the current portfolio confidence gate with 2,000 null simulations and 1,999 bootstrap replicates per scenario at n=100. The zero-mean synthetic return process used volatility 0.5% per event; AR(1) cases used rho=0.5.

| Synthetic null | False qualifications / 2,000 | Rate | 95% Monte Carlo interval |
|---|---:|---:|---:|
| Gaussian IID | 94 | 4.70% | 3.86%–5.72% |
| Gaussian AR(1), rho=0.5 | 105 | 5.25% | 4.36%–6.32% |
| Student-t(5) IID | 75 | 3.75% | 3.00%–4.68% |
| Student-t(5) AR(1), rho=0.5 | 124 | 6.20% | 5.22%–7.34% |

The Student-t(5) autocorrelated case exceeds the 5% benchmark with its full Monte Carlo interval above 5%. There is an important tail-probability distinction: the gate requires the **lower endpoint of a two-sided 95% percentile interval** to exceed zero. Under a calibrated continuous null, that is a one-sided 2.5% false-qualification event, not a 5% event. The additional bootstrap-positive-probability threshold of 95% is weaker than, and largely redundant with, the 2.5th-percentile lower-bound condition. The 2.5% benchmark is therefore the primary calibration target; 5% is shown only as a looser secondary ceiling.

The independent 100/250 confirmation is complete. Run [46714768202](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46714768202), artifact **15524673212** ([artifact ZIP](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46714768202)), used source commit `729179c1515463ad0deb2af5a6d20ccf634a1a12`, seed 271828, 2,000 simulations per cell, 1,999 bootstrap replicates per simulation, 0.5% event volatility, circular block length `ceil(sqrt(n))`, five synthetic folds, and no sensitivity resampling. It covered the complete predeclared 2 × 2 × 2 grid:

| Synthetic null | n | False qualifications / 2,000 | Rate | 95% Wilson Monte Carlo interval | Relative to 2.5% target |
|---|---:|---:|---:|---:|---|
| Gaussian IID | 100 | 94 | 4.70% | 3.856%–5.718% | Above |
| Gaussian IID | 250 | 73 | 3.65% | 2.913%–4.565% | Above |
| Gaussian AR(1), rho=0.5 | 100 | 122 | 6.10% | 5.133%–7.235% | Above |
| Gaussian AR(1), rho=0.5 | 250 | 85 | 4.25% | 3.450%–5.225% | Above |
| Student-t(5) IID | 100 | 85 | 4.25% | 3.450%–5.225% | Above |
| Student-t(5) IID | 250 | 60 | 3.00% | 2.338%–3.842% | Interval contains |
| Student-t(5) AR(1), rho=0.5 | 100 | 102 | 5.10% | 4.219%–6.153% | Above |
| Student-t(5) AR(1), rho=0.5 | 250 | 83 | 4.15% | 3.360%–5.116% | Above |

An independent recomputation of all eight Wilson intervals from the integer counts exactly matched the artifact to the reported precision. A prior run [46710177442](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46710177442), artifact 15521429166, has the same seed, design, and identical eight result rows; it is a duplicate execution, not a second independent replication. In addition, the Gaussian IID n=100 cell reuses the same seed-derived stream as the earlier n=100 run 46708735212. Therefore, only seven of the eight expanded-grid cells use data RNG streams distinct from that earlier n=100 run; duplicate runs/cells are not counted as extra independent evidence. Seven of eight pointwise intervals lie wholly above the 2.5% primary benchmark; the remaining interval contains 2.5%. At the looser 5% benchmark, the Gaussian AR(1), n=100 interval is wholly above 5%; the Student-t(5) AR(1), n=100 interval includes 5%. These are pointwise intervals, not simultaneous family-wise intervals across the eight cells. The results show that the existing percentile gate is not calibrated to its implied 2.5% one-sided false-qualification level on this grid, with the clearest inflation under serial dependence at n=100.

The 2,000-simulation artifact does not establish market validity, power, or a tradable edge. It leaves the production gate, qualification rules, strategy, risk controls, and execution permissions unchanged. Do not promote any synthetic null result to a strategy qualification.

## Workflow hardening

PR [#61](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/pull/61) was merged as commit `8677c53e1e8b0be57756791ac4ef948a55ba6a8a`. It:

- disables cancel-in-progress for the long-running high-precision bootstrap confirmation;
- enables manual workflow dispatch; and
- sets the predeclared confirmation workload to 1,000 simulations and 1,999 bootstrap replicates.

The post-merge M2 CI completed successfully. The new high-precision run is tracked at [46711177288](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46711177288).

## Required next steps

1. Retrieve and analyse the still-running 1,000 × 1,999 raw/HAC confirmation artifact across all 48 configurations. Run [46711177288](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46711177288) was still active at this audit update; do not cancel it.
2. Design and predeclare a separate candidate for the portfolio confidence gate, using a one-sided studentized block-bootstrap interval on cumulative log returns as a research candidate only. Freeze the null grid and seeds before running it.
3. Independently validate the candidate over IID, serially dependent, heavy-tailed, and combined dependence/heteroskedasticity cases. Do not use the completed confirmation data to select tuning parameters.
4. Retain the existing percentile gate and multiple-testing procedure as diagnostic-only; do not alter production qualification or execution.
5. After inference work, resume the M2 market-data evidence audit: held-out boundaries, trade counts, regime coverage, realistic spread/commission/slippage, multiple-testing control, and walk-forward robustness.

**Safety boundary:** These experiments do not modify production p-values, qualification thresholds, strategy parameters, risk limits, or execution permissions. Research qualification is not authorization to trade.
