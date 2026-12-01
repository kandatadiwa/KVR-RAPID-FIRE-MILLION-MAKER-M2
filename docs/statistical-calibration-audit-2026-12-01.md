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

## Independent high-precision block/HAC confirmation — completed, still miscalibrated

Run [46711177288](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46711177288) completed successfully with artifact **15528093530** (SHA-256 `a83d1e0d7852534ecb15a278c8ed16d12f587fc41401680b45a776360b73ba1f`) on source commit `8677c53e1e8b0be57756791ac4ef948a55ba6a8a`. It used seed 314159, 1,000 simulations and 1,999 bootstrap replicates per simulation, alpha 5%, Gaussian and standardized Student-t(5) innovations, AR(1) rho=0.5, n=50/100, block lengths 4/8/12/16, and HAC lags 4/8/12. The grid contains 48 paired block/HAC configurations. The CSV contains 96 method rows: 48 HAC rows and 48 raw-mean rows. Each raw-mean result is repeated across the three HAC-lag values for pairing; these repeated raw rows represent only 16 unique raw configurations and must not be counted as independent observations.

Independent recomputation of all 96 pointwise 95% Wilson intervals from the integer rejection counts matched the artifact exactly (maximum absolute endpoint difference 0). All 48 paired-difference intervals were also independently recomputed and matched exactly.

| Method | Unique result cells | Mean rejection rate | Range | 95% Wilson intervals containing 5% | Intervals wholly above 5% |
|---|---:|---:|---:|---:|---:|
| Centered raw mean | 16 | 10.62% | 8.40%–14.00% | 0 / 16 | 16 / 16 |
| HAC studentized | 48 | 7.28% | 5.50%–10.10% | 10 / 48 | 38 / 48 |

All 16 unique raw-mean cells have pointwise intervals wholly above nominal 5%. HAC studentization reduces the mean rejection rate, but 38/48 HAC intervals remain wholly above 5%, and no HAC point estimate is at or below 5%. This is not calibration.

| HAC lag | HAC mean rejection rate | Range | Intervals containing 5% | Intervals wholly above 5% |
|---:|---:|---:|---:|---:|
| 4 | 7.98% | 5.60%–10.10% | 0 / 16 | 16 / 16 |
| 8 | 7.11% | 5.60%–8.90% | 4 / 16 | 12 / 16 |
| 12 | 6.74% | 5.50%–8.10% | 6 / 16 | 10 / 16 |

These bandwidth summaries are descriptive only. They do not authorize choosing lag 12 or any other setting from the confirmation data.

Across all 48 paired configurations, raw-mean rejection exceeded HAC rejection in **48/48**; the mean paired reduction was **3.34375 percentage points**. The paired Monte Carlo 95% interval excluded zero in **46/48** configurations. The direction of improvement is consistent, but the HAC false-positive rate remains materially above nominal.

By distribution and sample size, raw/HAC mean rejection rates were: Gaussian n=50, 12.30% / 7.19%; Gaussian n=100, 9.03% / 6.29%; Student-t(5) n=50, 11.38% / 7.54%; Student-t(5) n=100, 9.78% / 8.08%. HAC pointwise intervals wholly above 5% were respectively 8/12, 7/12, 11/12, and 12/12. All four raw block-length intervals in every distribution/sample-size group were wholly above 5%.

### All 16 unique raw-mean cells

| Distribution | n | Block length | Rejections / 1,000 | Rate | 95% Wilson MC interval |
|---|---:|---:|---:|---:|---:|
| GAUSSIAN | 50 | 4 | 114 | 11.40% | 9.58%–13.52% |
| GAUSSIAN | 50 | 8 | 115 | 11.50% | 9.67%–13.63% |
| GAUSSIAN | 50 | 12 | 123 | 12.30% | 10.41%–14.48% |
| GAUSSIAN | 50 | 16 | 140 | 14.00% | 11.99%–16.29% |
| GAUSSIAN | 100 | 4 | 97 | 9.70% | 8.02%–11.69% |
| GAUSSIAN | 100 | 8 | 84 | 8.40% | 6.84%–10.28% |
| GAUSSIAN | 100 | 12 | 87 | 8.70% | 7.11%–10.61% |
| GAUSSIAN | 100 | 16 | 93 | 9.30% | 7.65%–11.26% |
| STUDENT_T5 | 50 | 4 | 113 | 11.30% | 9.48%–13.41% |
| STUDENT_T5 | 50 | 8 | 105 | 10.50% | 8.75%–12.55% |
| STUDENT_T5 | 50 | 12 | 113 | 11.30% | 9.48%–13.41% |
| STUDENT_T5 | 50 | 16 | 124 | 12.40% | 10.50%–14.59% |
| STUDENT_T5 | 100 | 4 | 106 | 10.60% | 8.84%–12.66% |
| STUDENT_T5 | 100 | 8 | 94 | 9.40% | 7.74%–11.37% |
| STUDENT_T5 | 100 | 12 | 95 | 9.50% | 7.83%–11.48% |
| STUDENT_T5 | 100 | 16 | 96 | 9.60% | 7.93%–11.58% |

### All 48 HAC-studentized cells

| Distribution | n | Block length | HAC lag | Rejections / 1,000 | Rate | 95% Wilson MC interval |
|---|---:|---:|---:|---:|---:|---:|
| GAUSSIAN | 50 | 4 | 4 | 71 | 7.10% | 5.67%–8.86% |
| GAUSSIAN | 50 | 4 | 8 | 58 | 5.80% | 4.51%–7.42% |
| GAUSSIAN | 50 | 4 | 12 | 55 | 5.50% | 4.25%–7.09% |
| GAUSSIAN | 50 | 8 | 4 | 69 | 6.90% | 5.49%–8.64% |
| GAUSSIAN | 50 | 8 | 8 | 61 | 6.10% | 4.78%–7.76% |
| GAUSSIAN | 50 | 8 | 12 | 59 | 5.90% | 4.60%–7.54% |
| GAUSSIAN | 50 | 12 | 4 | 80 | 8.00% | 6.47%–9.85% |
| GAUSSIAN | 50 | 12 | 8 | 74 | 7.40% | 5.94%–9.19% |
| GAUSSIAN | 50 | 12 | 12 | 67 | 6.70% | 5.31%–8.42% |
| GAUSSIAN | 50 | 16 | 4 | 101 | 10.10% | 8.38%–12.12% |
| GAUSSIAN | 50 | 16 | 8 | 89 | 8.90% | 7.29%–10.83% |
| GAUSSIAN | 50 | 16 | 12 | 79 | 7.90% | 6.38%–9.74% |
| GAUSSIAN | 100 | 4 | 4 | 68 | 6.80% | 5.40%–8.53% |
| GAUSSIAN | 100 | 4 | 8 | 56 | 5.60% | 4.34%–7.20% |
| GAUSSIAN | 100 | 4 | 12 | 56 | 5.60% | 4.34%–7.20% |
| GAUSSIAN | 100 | 8 | 4 | 66 | 6.60% | 5.22%–8.31% |
| GAUSSIAN | 100 | 8 | 8 | 61 | 6.10% | 4.78%–7.76% |
| GAUSSIAN | 100 | 8 | 12 | 56 | 5.60% | 4.34%–7.20% |
| GAUSSIAN | 100 | 12 | 4 | 66 | 6.60% | 5.22%–8.31% |
| GAUSSIAN | 100 | 12 | 8 | 64 | 6.40% | 5.04%–8.09% |
| GAUSSIAN | 100 | 12 | 12 | 58 | 5.80% | 4.51%–7.42% |
| GAUSSIAN | 100 | 16 | 4 | 72 | 7.20% | 5.76%–8.97% |
| GAUSSIAN | 100 | 16 | 8 | 68 | 6.80% | 5.40%–8.53% |
| GAUSSIAN | 100 | 16 | 12 | 64 | 6.40% | 5.04%–8.09% |
| STUDENT_T5 | 50 | 4 | 4 | 78 | 7.80% | 6.29%–9.63% |
| STUDENT_T5 | 50 | 4 | 8 | 64 | 6.40% | 5.04%–8.09% |
| STUDENT_T5 | 50 | 4 | 12 | 62 | 6.20% | 4.87%–7.87% |
| STUDENT_T5 | 50 | 8 | 4 | 76 | 7.60% | 6.11%–9.41% |
| STUDENT_T5 | 50 | 8 | 8 | 66 | 6.60% | 5.22%–8.31% |
| STUDENT_T5 | 50 | 8 | 12 | 66 | 6.60% | 5.22%–8.31% |
| STUDENT_T5 | 50 | 12 | 4 | 85 | 8.50% | 6.93%–10.39% |
| STUDENT_T5 | 50 | 12 | 8 | 75 | 7.50% | 6.03%–9.30% |
| STUDENT_T5 | 50 | 12 | 12 | 72 | 7.20% | 5.76%–8.97% |
| STUDENT_T5 | 50 | 16 | 4 | 94 | 9.40% | 7.74%–11.37% |
| STUDENT_T5 | 50 | 16 | 8 | 86 | 8.60% | 7.02%–10.50% |
| STUDENT_T5 | 50 | 16 | 12 | 81 | 8.10% | 6.56%–9.96% |
| STUDENT_T5 | 100 | 4 | 4 | 81 | 8.10% | 6.56%–9.96% |
| STUDENT_T5 | 100 | 4 | 8 | 74 | 7.40% | 5.94%–9.19% |
| STUDENT_T5 | 100 | 4 | 12 | 76 | 7.60% | 6.11%–9.41% |
| STUDENT_T5 | 100 | 8 | 4 | 81 | 8.10% | 6.56%–9.96% |
| STUDENT_T5 | 100 | 8 | 8 | 77 | 7.70% | 6.20%–9.52% |
| STUDENT_T5 | 100 | 8 | 12 | 74 | 7.40% | 5.94%–9.19% |
| STUDENT_T5 | 100 | 12 | 4 | 94 | 9.40% | 7.74%–11.37% |
| STUDENT_T5 | 100 | 12 | 8 | 81 | 8.10% | 6.56%–9.96% |
| STUDENT_T5 | 100 | 12 | 12 | 76 | 7.60% | 6.11%–9.41% |
| STUDENT_T5 | 100 | 16 | 4 | 94 | 9.40% | 7.74%–11.37% |
| STUDENT_T5 | 100 | 16 | 8 | 83 | 8.30% | 6.75%–10.17% |
| STUDENT_T5 | 100 | 16 | 12 | 78 | 7.80% | 6.29%–9.63% |

The optimized-source repeat, run [46718718845](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46718718845), completed successfully on commit `87c83852b8e88a80bde12f2da0eb26d3e6b5fdbd`, artifact **15536275099** (SHA-256 `3a14f8d4e818ac55c15ddb16d8f1accf60d67e061f705a1acc90673aa9dd5a61`). Its scenario CSV and paired-comparison CSV are byte-for-byte identical to run 46711177288; the JSON `results` object is also identical, with only the run timestamp differing. This independently confirms that PR #67's bootstrap-draw reuse preserved the deterministic statistical outputs.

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

## Independent candidate gate calibration — result: FAIL

Run [46721464993](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46721464993) completed successfully as a computation, but its predeclared calibration screen **failed**. Artifact **15527846426** was generated from source commit `634a4a5c92c03e4dff5a02ba9df7eda36331dbbe`. The candidate remains isolated from production.

The frozen grid contained 16 scenarios: Gaussian and standardized Student-t(5) innovations; IID, AR(1) with rho=0.5, GARCH(1,1), and combined AR(1)+GARCH(1,1); sample sizes 100 and 250; 1,000 simulations and 499 bootstrap replicates per simulation; seed 8675309; volatility 0.5% per log event; 500 burn-in observations. The candidate used a circular block bootstrap-t on mean log return, block length `ceil(n^(1/3))`, and HAC bandwidth `floor(4 * (n / 100)^(2/9))` bounded to `[1,n-1]`.

The one-sided null tail was predeclared at 2.5%. The screen used Bonferroni-adjusted two-sided Wilson intervals across all 16 scenarios (family alpha 5%) and failed if any simultaneous lower bound exceeded 2.5%, or any observed false-qualification rate exceeded 5%.

| Distribution | Null process | n | False qualifications / 1,000 | Rate | Pointwise 95% Wilson CI | Bonferroni simultaneous 95% Wilson CI |
|---|---|---:|---:|---:|---:|---:|
| GAUSSIAN | IID | 100 | 25 | 2.500% | 1.699–3.665% | 1.401–4.421% |
| GAUSSIAN | IID | 250 | 28 | 2.800% | 1.944–4.017% | 1.620–4.797% |
| GAUSSIAN | AR(1) | 100 | 20 | 2.000% | 1.298–3.069% | 1.048–3.783% |
| GAUSSIAN | AR(1) | 250 | 29 | 2.900% | 2.027–4.134% | 1.694–4.921% |
| GAUSSIAN | GARCH(1,1) | 100 | 39 | 3.900% | 2.866–5.287% | 2.454–6.144% |
| GAUSSIAN | GARCH(1,1) | 250 | 33 | 3.300% | 2.359–4.598% | 1.994–5.415% |
| GAUSSIAN | AR(1)+GARCH(1,1) | 100 | 34 | 3.400% | 2.443–4.714% | 2.070–5.537% |
| GAUSSIAN | AR(1)+GARCH(1,1) | 250 | 30 | 3.000% | 2.109–4.250% | 1.768–5.045% |
| STUDENT_T5 | IID | 100 | 35 | 3.500% | 2.527–4.829% | 2.146–5.659% |
| STUDENT_T5 | IID | 250 | 27 | 2.700% | 1.862–3.900% | 1.547–4.672% |
| STUDENT_T5 | AR(1) | 100 | 37 | 3.700% | 2.696–5.058% | 2.299–5.902% |
| STUDENT_T5 | AR(1) | 250 | 28 | 2.800% | 1.944–4.017% | 1.620–4.797% |
| STUDENT_T5 | GARCH(1,1) | 100 | 28 | 2.800% | 1.944–4.017% | 1.620–4.797% |
| STUDENT_T5 | GARCH(1,1) | 250 | 25 | 2.500% | 1.699–3.665% | 1.401–4.421% |
| STUDENT_T5 | AR(1)+GARCH(1,1) | 100 | 41 | 4.100% | 3.036–5.515% | 2.610–6.385% |
| STUDENT_T5 | AR(1)+GARCH(1,1) | 250 | 36 | 3.600% | 2.612–4.944% | 2.222–5.781% |

Independent recomputation of all 16 pointwise and Bonferroni Wilson intervals from the integer counts matched the artifact to the reported precision. Observed rates ranged from 2.0% to 4.1% (mean 3.094%); no point estimate exceeded the looser 5% ceiling. Five of 16 pointwise lower bounds exceeded 2.5%. Crucially, one of 16 **simultaneous** lower bounds also exceeded 2.5%: Student-t(5) AR(1)+GARCH(1,1), n=100, with 41/1,000 false qualifications (4.1%) and simultaneous interval 2.610%–6.385%. Therefore the frozen screen status is `CALIBRATION_SCREEN_FAIL`.

This is a failed diagnostic screen, not evidence of strategy performance. Do not tune the method, block length, HAC bandwidth, or scenario selection against this confirmation grid. Any successor must be a separately specified method, developed on separate development simulations, then frozen and evaluated on a new seed/grid before its results are examined. The candidate remains diagnostic-only; production gate, qualification thresholds, risk controls and execution permissions are unchanged.

## Dependent-wild/Mammen candidate v2 — development screen: FAIL

PR [#73](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/pull/73) added a separate diagnostic-only dependent-wild bootstrap candidate. The development workflow [46727955306](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46727955306) completed successfully as a computation with artifact **15531771089** (SHA-256 `6be0c12ac8245fddd584a7d2a8d95c24f56349c53a7500f909f31ddea37145cc`) on source commit `ebdfa944eea54b05e42f1d5f253b86c89208556c`.

The candidate uses mean log returns, a Bartlett HAC standard error, and dependent Mammen moving-average multipliers with the same Bartlett covariance kernel. The one-sided alpha remains 2.5%. The predeclared development grid contains 16 scenarios (Gaussian and standardized Student-t(5); IID, AR(1) rho=0.5, GARCH(1,1), and combined AR(1)+GARCH(1,1); n=100 and 250), 400 simulations and 399 bootstrap replicates per scenario, seed 314159265. The frozen screen fails if any Bonferroni simultaneous Wilson lower bound exceeds 2.5% or any observed false-qualification rate exceeds 5%.

| Distribution | Process | n | False qualifications / 400 | Rate | Pointwise 95% Wilson CI | Bonferroni simultaneous 95% Wilson CI |
|---|---|---:|---:|---:|---:|---:|
| GAUSSIAN | IID | 100 | 10 | 2.50% | 1.36–4.54% | 1.02–6.01% |
| GAUSSIAN | IID | 250 | 10 | 2.50% | 1.36–4.54% | 1.02–6.01% |
| GAUSSIAN | AR(1) | 100 | 22 | 5.50% | 3.66–8.19% | 2.99–9.92% |
| GAUSSIAN | AR(1) | 250 | 26 | 6.50% | 4.47–9.35% | 3.71–11.15% |
| GAUSSIAN | GARCH(1,1) | 100 | 17 | 4.25% | 2.67–6.70% | 2.12–8.33% |
| GAUSSIAN | GARCH(1,1) | 250 | 7 | 1.75% | 0.85–3.57% | 0.60–4.96% |
| GAUSSIAN | AR(1)+GARCH(1,1) | 100 | 25 | 6.25% | 4.27–9.06% | 3.53–10.84% |
| GAUSSIAN | AR(1)+GARCH(1,1) | 250 | 25 | 6.25% | 4.27–9.06% | 3.53–10.84% |
| STUDENT_T5 | IID | 100 | 12 | 3.00% | 1.72–5.17% | 1.32–6.69% |
| STUDENT_T5 | IID | 250 | 11 | 2.75% | 1.54–4.86% | 1.16–6.35% |
| STUDENT_T5 | AR(1) | 100 | 19 | 4.75% | 3.06–7.30% | 2.46–8.97% |
| STUDENT_T5 | AR(1) | 250 | 22 | 5.50% | 3.66–8.19% | 2.99–9.92% |
| STUDENT_T5 | GARCH(1,1) | 100 | 17 | 4.25% | 2.67–6.70% | 2.12–8.33% |
| STUDENT_T5 | GARCH(1,1) | 250 | 16 | 4.00% | 2.48–6.40% | 1.95–8.01% |
| STUDENT_T5 | AR(1)+GARCH(1,1) | 100 | 20 | 5.00% | 3.26–7.60% | 2.63–9.29% |
| STUDENT_T5 | AR(1)+GARCH(1,1) | 250 | 14 | 3.50% | 2.10–5.79% | 1.63–7.36% |

Independent recomputation of the pointwise and Bonferroni Wilson intervals from the integer counts matched the artifact to the reported precision. The mean false-qualification rate was **4.266%**, with range **1.75%–6.50%**. Six of 16 simultaneous lower bounds exceeded the 2.5% target, and five of 16 observed rates exceeded 5%. The six simultaneous failures were Gaussian AR(1) at n=100/250, Gaussian AR(1)+GARCH at n=100/250, Student-t(5) AR(1) at n=250, and Student-t(5) AR(1)+GARCH at n=100. This is `CALIBRATION_SCREEN_FAIL`.

The separately predeclared independent-confirmation profile (seed 2718281828; 2,000 simulations × 999 bootstrap replicates) was **not launched**, because the development screen failed. This is deliberate: no confirmation resources are spent on a method that failed its development gate, and no parameters are being tuned against a confirmation set. Candidate v2 remains diagnostic-only and disconnected from production.

## HAC t-reference candidate v3 — development screen: FAIL

PR [#80](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/pull/80) added a third, separate diagnostic-only candidate. CI run [46731996954](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46731996954) passed. The predeclared development screen [46731894017](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46731894017) completed with artifact **15532333797** on source commit `0ec3ec8dc641c3383e03f4c62fb756e930bceacb`.

The method uses the mean log return, Newey-West/Bartlett HAC standard error, and a one-sided Student-t reference. Its degrees of freedom are fixed as `floor(n / (2 * HAC_lag + 1)) - 1`, where the HAC lag rule is `floor(4 * (n / 100)^(2/9))`, bounded to `[1,n-1]`. The t critical value uses a Cornish-Fisher expansion through order `df^-4`. This is a small-sample approximation motivated by dependence-width blocks, not an exact finite-sample result.

The fresh development grid used seed 141421356, 400 simulations per scenario, zero-mean log returns, 0.5% volatility per event, 500-step burn-in, Gaussian and standardized Student-t(5) innovations, IID/AR(1)/GARCH(1,1)/combined AR(1)+GARCH(1,1), and n=100/250 (16 scenarios). The candidate did not use bootstrap resampling. The one-sided target remained 2.5%; the screen used Bonferroni simultaneous Wilson intervals across the 16 scenarios and failed if any simultaneous lower endpoint exceeded 2.5% or any observed rate exceeded 5%.

| Distribution | Process | n | False qualifications / 400 | Rate | Pointwise 95% Wilson CI | Bonferroni simultaneous 95% Wilson CI |
|---|---|---:|---:|---:|---:|---:|
| GAUSSIAN | IID | 100 | 6 | 1.50% | 0.689–3.233% | 0.479–4.593% |
| GAUSSIAN | IID | 250 | 10 | 2.50% | 1.364–4.540% | 1.017–6.012% |
| GAUSSIAN | AR(1) | 100 | 14 | 3.50% | 2.096–5.789% | 1.629–7.358% |
| GAUSSIAN | AR(1) | 250 | 19 | 4.75% | 3.062–7.299% | 2.461–8.973% |
| GAUSSIAN | GARCH(1,1) | 100 | 8 | 2.00% | 1.017–3.896% | 0.737–5.315% |
| GAUSSIAN | GARCH(1,1) | 250 | 8 | 2.00% | 1.017–3.896% | 0.737–5.315% |
| GAUSSIAN | AR(1)+GARCH(1,1) | 100 | 17 | 4.25% | 2.670–6.700% | 2.121–8.334% |
| GAUSSIAN | AR(1)+GARCH(1,1) | 250 | 14 | 3.50% | 2.096–5.789% | 1.629–7.358% |
| STUDENT_T5 | IID | 100 | 1 | 0.25% | 0.044–1.402% | 0.024–2.602% |
| STUDENT_T5 | IID | 250 | 8 | 2.00% | 1.017–3.896% | 0.737–5.315% |
| STUDENT_T5 | AR(1) | 100 | 17 | 4.25% | 2.670–6.700% | 2.121–8.334% |
| STUDENT_T5 | AR(1) | 250 | 13 | 3.25% | 1.909–5.480% | 1.471–7.027% |
| STUDENT_T5 | GARCH(1,1) | 100 | 9 | 2.25% | 1.188–4.220% | 0.874–5.666% |
| STUDENT_T5 | GARCH(1,1) | 250 | 6 | 1.50% | 0.689–3.233% | 0.479–4.593% |
| STUDENT_T5 | AR(1)+GARCH(1,1) | 100 | 21 | 5.25% | 3.459–7.892% | 2.809–9.604% |
| STUDENT_T5 | AR(1)+GARCH(1,1) | 250 | 14 | 3.50% | 2.096–5.789% | 1.629–7.358% |

Independent recomputation of all 16 pointwise and Bonferroni Wilson intervals from integer counts matched the artifact exactly (maximum endpoint difference 0). The aggregate was 185/6,400 false qualifications (2.891%), with rates from 0.25% to 5.25%. One scenario failed the frozen screen: Student-t(5) AR(1)+GARCH(1,1), n=100, with 21/400 false qualifications (5.25%) and a simultaneous interval of 2.809%–9.604%. The candidate therefore remains `CALIBRATION_SCREEN_FAIL`.

No independent confirmation was launched because the predeclared development screen failed. Do not change the HAC lag, degrees-of-freedom rule, or scenario grid in response to this result and do not promote the candidate. It remains diagnostic-only and disconnected from production. The candidate's development result is not market evidence.

## Self-normalized candidate v4 — independent confirmation: FAIL

PR [#82](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/pull/82) merged the isolated self-normalized partial-sum-bridge candidate at `50ddfde604194f0ecf267c946185bc90fe891d71`. Main-branch CI [46734356760](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46734356760) passed.

The authoritative main-branch development screen [46734356857](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46734356857), artifact **15535220782**, passed its frozen 16-scenario screen: 159/6,400 false qualifications (2.484%), scenario rates 1.50%–3.75%, no Bonferroni simultaneous Wilson lower endpoint above 2.5%, and no observed scenario rate above 5%.

The automated independent confirmation [46734477317](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46734477317), artifact **15534863306**, used the predeclared independent seed 3141592653, 2,000 simulations per scenario, and 32,000 simulations total. It **failed**: two of 16 simultaneous Wilson lower endpoints exceed the 2.5% target. The development pass therefore did not replicate.

| Distribution | Process | n | False qualifications / 2,000 | Rate | Pointwise 95% Wilson CI | Bonferroni simultaneous 95% Wilson CI |
|---|---|---:|---:|---:|---:|---:|
| GAUSSIAN | IID | 100 | 52 | 2.60% | 1.988–3.394% | 1.737–3.875% |
| GAUSSIAN | IID | 250 | 44 | 2.20% | 1.643–2.940% | 1.419–3.397% |
| GAUSSIAN | AR(1) | 100 | 82 | 4.10% | 3.315–5.061% | 2.977–5.622% |
| GAUSSIAN | AR(1) | 250 | 50 | 2.50% | 1.901–3.281% | 1.657–3.756% |
| GAUSSIAN | GARCH(1,1) | 100 | 46 | 2.30% | 1.729–3.054% | 1.497–3.517% |
| GAUSSIAN | GARCH(1,1) | 250 | 37 | 1.85% | 1.345–2.539% | 1.147–2.972% |
| GAUSSIAN | AR(1)+GARCH(1,1) | 100 | 76 | 3.80% | 3.047–4.730% | 2.724–5.277% |
| GAUSSIAN | AR(1)+GARCH(1,1) | 250 | 52 | 2.60% | 1.988–3.394% | 1.737–3.875% |
| STUDENT_T5 | IID | 100 | 48 | 2.40% | 1.815–3.168% | 1.577–3.637% |
| STUDENT_T5 | IID | 250 | 51 | 2.55% | 1.945–3.337% | 1.697–3.816% |
| STUDENT_T5 | AR(1) | 100 | 57 | 2.85% | 2.206–3.675% | 1.939–4.171% |
| STUDENT_T5 | AR(1) | 250 | 55 | 2.75% | 2.119–3.562% | 1.858–4.053% |
| STUDENT_T5 | GARCH(1,1) | 100 | 48 | 2.40% | 1.815–3.168% | 1.577–3.637% |
| STUDENT_T5 | GARCH(1,1) | 250 | 37 | 1.85% | 1.345–2.539% | 1.147–2.972% |
| STUDENT_T5 | AR(1)+GARCH(1,1) | 100 | 55 | 2.75% | 2.119–3.562% | 1.858–4.053% |
| STUDENT_T5 | AR(1)+GARCH(1,1) | 250 | 44 | 2.20% | 1.643–2.940% | 1.419–3.397% |

The two failing cells are Gaussian AR(1), n=100 (82/2,000 = 4.10%; simultaneous interval 2.977%–5.622%) and Gaussian AR(1)+GARCH(1,1), n=100 (76/2,000 = 3.80%; simultaneous interval 2.724%–5.277%). The aggregate rate is 834/32,000 = 2.606%, but aggregate performance does not override cell-wise failure.

I independently recomputed all 32 pointwise and simultaneous Wilson endpoints from the integer counts; the maximum endpoint difference from the artifact was zero. The initial development artifact `15532329604` is superseded and must not be used: its Wilson margin omitted the normal critical-value multiplier. The corrected runner includes that multiplier, has a regression test, and the authoritative development artifact is `15535220782`.

No parameters, critical values, sample-size grid, or scenario definitions were changed after confirmation. Candidate v4 remains `CALIBRATION_SCREEN_FAIL`, diagnostic-only, and disconnected from production. This result is synthetic null evidence only, not market evidence.

## Workflow hardening

PR [#61](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/pull/61) was merged as commit `8677c53e1e8b0be57756791ac4ef948a55ba6a8a`. It:

- disables cancel-in-progress for the long-running high-precision bootstrap confirmation;
- enables manual workflow dispatch; and
- sets the predeclared confirmation workload to 1,000 simulations and 1,999 bootstrap replicates.

The post-merge M2 CI completed successfully. The new high-precision run is tracked at [46711177288](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46711177288).

## Least-favourable finite-sample HAC candidate v5 — development and independent synthetic confirmation: PASS

PR [#85](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/pull/85) added a separate diagnostic candidate using a mean-log-return HAC statistic with least-favourable finite-sample critical values. It is not connected to production.

Development run [46737808296](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46737808296), artifact **15536338460**, completed 54 predeclared scenarios: Gaussian, standardized Student-t(5), and standardized Student-t(3); IID, AR(1) rho=0.5/0.75, GARCH(1,1), and combined AR(1)+GARCH(1,1); sample sizes 100, 250, and 500. Each of 54 calibration cells used 3,000 simulations; a separate 2,000-simulation-per-cell holdout used a distinct seed.

The frozen critical values were 3.7748544542915323 (n=100), 3.372077837920979 (n=250), and 3.1692089484085564 (n=500). The holdout false-qualification rates ranged from 0% to 1.8%; the maximum was 36/2,000 (1.8%) for Gaussian AR(1) rho=0.75 plus GARCH(1,1), n=250. No cell had a Bonferroni simultaneous Wilson lower bound above 2.5%, and no observed rate exceeded 5%. I independently recomputed all 54 pointwise and simultaneous Wilson intervals with zero endpoint discrepancy and verified that each critical value equals the maximum of the 18 calibration-cell upper order statistics for that sample size. The exact binomial upper-order rank was 2,954/3,000 for each sample size.

The independent confirmation completed in run [46738504887](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46738504887), artifact **15535284262**, using 5,000 simulations per scenario and seed 3,030,303. Across 270,000 null simulations there were 1,396 false qualifications (0.517% aggregate); per-cell rates ranged from 0% to 1.64%. The maximum was 82/5,000 (1.64%) for Gaussian AR(1) rho=0.75, n=250. The largest Bonferroni simultaneous Wilson upper endpoint across all 54 cells was 2.3495%, below the 2.5% one-sided target; all 54 simultaneous intervals were entirely below 2.5%, and no observed rate exceeded 5%. I independently recomputed every pointwise and simultaneous Wilson endpoint with zero numerical discrepancy.

The first execution, run 46738469841, completed the same frozen simulation seed and printed the same 1,396 total false qualifications, but its artifact upload failed because of a workflow-name escaping defect. The successful artifact-recovery run 46738504887 used the same seed and unchanged script/configuration; these two runs are one confirmation dataset, not two independent replications.

This is **synthetic null calibration evidence only** for the frozen 54-cell generator family. The separately predeclared power study [46739549260](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46739549260), artifact 15535074968, evaluated 216 positive-drift alternatives (2,000 simulations each; 432,000 total). Average estimated power across the 18 distribution/process cells was 0.78%, 1.73%, 7.76%, and 42.58% at n=100 for drifts 0.00025, 0.0005, 0.001, and 0.002; 1.58%, 5.10%, 30.03%, and 79.91% at n=250; and 2.50%, 13.50%, 56.42%, and 94.94% at n=500. These are hypothetical per-observation log-return drifts, not market returns. The candidate is poorly powered for small effects and is intentionally conservative; critical values were not adjusted. All 216 pointwise Wilson intervals were independently recomputed (maximum endpoint discrepancy below 3e-16). Candidate v5 remains diagnostic-only and disconnected from production; market validity and actual strategy performance are still unknown.

## Required next steps

1. The optimized-source repeat [46718718845](https://github.com/kandatadiwa/KVR-RAPID-FIRE-MILLION-MAKER-M2/actions/runs/46718718845) is complete: CSV and paired CSV are byte-identical to run 46711177288, and JSON scenario results are identical apart from creation time. No further repeat is needed for this optimization.
2. Keep candidates v1–v4 failed and isolated. Candidate v5 passed the frozen 54-cell synthetic null confirmation; its separate power study shows low sensitivity to small hypothetical drifts. It remains diagnostic-only pending actual market-data validation and a reviewed release decision. Do not change its critical values or method in response to confirmation or power data.
3. Retain the existing percentile gate and raw/HAC p-values as uncalibrated. Candidate v5 is a separately calibrated synthetic-null candidate, but it is not connected to production and must not replace the production gate without a further reviewed release decision.
4. Continue M2 market-data evidence work using the new regime-stratified walk-forward outputs: obtain actual closed M1 history, explicit per-symbol spread/commission/slippage assumptions, verify held-out boundaries and sample sizes, and assess cost stress and multiple-testing only after individual inference is calibrated. Actual local MT5/Deriv DEMO data is still required for empirical conclusions.

**Safety boundary:** These experiments do not modify production p-values, qualification thresholds, strategy parameters, risk limits, or execution permissions. Research qualification is not authorization to trade.
