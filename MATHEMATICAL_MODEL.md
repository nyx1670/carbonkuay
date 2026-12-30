# Carbon Litmus Mathematical Model Specification

Version: 0.5.0  
Status: reference implementation; buyer policy remains configurable and is not a certification rule.

## Index, boundary, and conventions

`i` supplier; `p` product; `k` activity/source; `s` scope; `b` buyer;
`t` reporting period; `v` emission-factor version; `j` evidence item; `r` Monte Carlo draw.

Accounting values use kgCO2e unless an output explicitly states another unit. Activity units are
converted before multiplication. Supplier, product, reporting period, functional unit, factor version,
allocation version, evidence checksums, policy snapshot, random seed, and code version belong to the
immutable calculation envelope. Scope 2 location-based and market-based results remain separately
labelled; `scope2_method_for_total` selects exactly one for the product total.

## EQ-01 — Emissions by activity

`e[i,k,t] = A[i,k,t] × EF[k,t,v] × CF[k]`

- Purpose: calculate one activity line after explicit unit normalization.
- Variables and units: `A` is activity in the factor denominator unit; `EF` is kgCO2e per denominator
  unit; `CF` is a dimensionless conversion multiplier; `e` is kgCO2e.
- Boundary/assumption: one versioned factor applies to the activity, period, geography, and technology
  described by the line. The prototype accepts `CF=1` from the service and keeps the parameter in the
  pure function for explicit conversions/GWP-related multipliers.
- Input/output: non-negative finite activity, factor, units, scope, and line ID → `ActivityEmission`.
- Validation/edge cases: incompatible dimensions, unknown cross-symbol conversions, negative values,
  NaN, and infinity are rejected. Exact-match custom units are allowed; implicit custom conversion is not.
- Python/test: `engine.calculate_activity_emission`, `units.convert`; `test_eq01_*`, custom-unit test.
- Worked example: `180 MWh × 1,000 kWh/MWh × 0.5 kgCO2e/kWh = 90,000 kgCO2e`.

## EQ-02 — Product allocation

`e[i,p,k,t] = e[i,k,t] × alpha[i,p,k,t]`

with `0 ≤ alpha ≤ 1` and `sum_p alpha[i,p,k,t] ≤ 1`.

- Purpose: attribute shared facility emissions to products without creating emissions.
- Variables/units: `alpha` is dimensionless; input/output emissions are kgCO2e.
- Boundary/assumption: method, justification, source, effective date, approver, and allocation version
  are recorded with every input line. Supported labels include physical mass, energy content,
  production quantity, machine hours, economic, direct metering, and user-defined.
- Validation/edge cases: an individual share outside `[0,1]` or summed shares above one are hard errors.
  Unallocated residual is allowed and remains outside the assessed product. The persistent reference
  ledger rejects the same supplier/period/source line being allocated above one across runs.
- Python/test: `engine.allocate_product_emission`, `validate_product_shares`,
  `repository.commit_run_with_allocations`; equation, property, and cross-run ledger tests.
- Worked example: `90,000 × 0.60 = 54,000 kgCO2e` allocated to the sample product.

## EQ-03 — Scope totals and disclosed Scope 2 method

`E[i,p,t,s] = sum_(k in K_s) e[i,p,k,t]`

`E_total = E_S1 + E_S2(selected) + E_relevant-S3`

- Purpose: aggregate product emissions while preserving scope labels.
- Variables/units: every `E` is kgCO2e; `s` is Scope 1, Scope 2 location, Scope 2 market, or relevant
  upstream Scope 3.
- Boundary/assumption: `scope2_method_for_total` is `LOCATION` or `MARKET`; the unselected Scope 2
  result is disclosed separately and excluded from total, intensity, evidence weighting, and uncertainty.
- Validation/edge cases: both methods may be present but are never silently summed. If any Scope 2
  line is supplied but the selected method has no line, the calculation is rejected instead of
  silently omitting Scope 2.
- Python/test: `service.run_assessment`; Scope 2 separation and explicit-selection tests.
- Worked example: the sample uses location-based electricity: `19,440 + 54,000 + 45,000 = 118,440`.

## EQ-04 — Product carbon intensity

`CI[i,p,t] = E_total[i,p,t] / Q[i,p,t]`

- Purpose: normalize the selected-boundary total by product output.
- Variables/units: `E_total` kgCO2e; `Q` product functional units; `CI` kgCO2e/product unit.
- Boundary/assumption: emissions and production share the reporting period and product boundary.
- Validation/edge cases: `Q` must be finite and strictly positive; zero production is not converted to
  zero intensity.
- Python/test: `engine.calculate_product_intensity`; `test_eq04_*`, API zero-production test.
- Worked example: `118,440 / 100,000 = 1.1844 kgCO2e/kg-product`.

## EQ-05 — Buyer attribution

`E[b<-i,p,t] = CI[i,p,t] × Q[b<-i,p,t]`

- Purpose: calculate the supplier-specific emissions attributable to each buyer purchase.
- Variables/units: `CI` kgCO2e/product unit; `Q` product unit; result kgCO2e.
- Boundary/assumption: purchase quantity, product, and period match the assessed intensity.
- Validation/edge cases: quantities are finite/non-negative and buyer IDs are non-empty and unique.
- Python/test: `engine.allocate_to_buyers`; multi-buyer and duplicate-ID tests.
- Worked example: Buyer A receives `50,000 × 1.1844 = 59,220 kgCO2e` supplier-specific emissions.

## EQ-06 — Multi-buyer conservation

`sum_b Q[b<-i,p,t] ≤ Q_available[i,p,t] ≤ Q_produced[i,p,t]`

- Purpose: prevent double allocation of the same production quantity.
- Variables/units: all `Q` values use the same product unit.
- Boundary/assumption: availability follows the selected produced-or-sold accounting rule.
- Validation/edge cases: an excess is rejected; quantities are never silently normalized. The
  production/availability relationship is validated in the API contract. Atomic repository commits
  use an immutable lot/period pool and database triggers to reject cross-run over-allocation.
- Python/test: `engine.allocate_to_buyers`, `schemas.AssessmentRequest`,
  `repository.commit_run_with_allocations`; request-local and cross-run over-allocation tests.
- Worked example: `50,000 + 30,000 = 80,000 ≤ 90,000 ≤ 100,000`.

## EQ-07 — Monte Carlo propagation

For draw `r`: `e_r[i,p,k,t] = A_r[i,k,t] × EF_r[k,t,v] × alpha[i,p,k,t]` and
`E_r[i,p,t] = sum_k e_r[i,p,k,t]`.

- Purpose: propagate input and factor uncertainty to the product total.
- Variables/units: sampled activity/factor preserve declared units. Lognormal/normal parameters use
  the declared unbounded mean/CV; explicit hard bounds censor samples and are therefore disclosed.
  Uniform/triangular means must be consistent with their bounds/mode. Result samples are kgCO2e.
- Boundary/assumption: fixed, lognormal, non-negative normal, triangular, and uniform distributions
  are supported. Declared bounds are enforced. Prototype lines are independent; correlation is an
  accepted limitation and sensitivity is reported as each line's share of summed independent variances.
- Input/output: uncertainty distributions, coefficients of variation/bounds, draw count, seed → samples.
- Validation/edge cases: invalid bounds, invalid CVs, negative/non-finite samples, and too few draws fail.
- Python/test: `uncertainty.sample_value`, `propagate_activity_lines`; distribution/reproducibility tests.
- Worked example: the synthetic dataset uses 5,000 draws and seed 42.

## EQ-08 — Uncertainty interval

`U_rel = (P95 - P05) / (2 × P50)` when `P50 > 0`.

- Purpose: summarize the Monte Carlo result for disclosure and policy gating.
- Variables/units: P05/P50/P95, mean, and standard deviation are kgCO2e; `U_rel` and CV are
  dimensionless. Sensitivity shares are dimensionless and sum to one when total input variance is non-zero.
- Boundary/assumption: percentiles describe model/input uncertainty, not verification assurance.
- Validation/edge cases: percentiles must be ordered and samples finite/non-negative; all-zero samples
  return zero relative half-width, while a zero median with a non-zero interval is rejected as undefined.
- Python/test: `uncertainty.summarize`; ordered-percentile and negative-sample tests.
- Worked example: exact generated values are in `examples/generated/WORKED_EXAMPLE.md`.

## EQ-09 — Emission-weighted evidence coverage

`EC = sum_k(e_k × v_k) / sum_k(e_k)` where `0 ≤ v_k ≤ 1`.

- Purpose: ensure high-impact sources carry proportionate evidentiary influence.
- Variables/units: `e_k` kgCO2e; evidence score `v_k` and coverage `EC` are dimensionless.
- Boundary/assumption: evidence checksums are part of the audit envelope; scores remain policy-defined.
- Validation/edge cases: vectors must align and be non-empty; zero total emissions returns zero coverage.
- Python/test: `evidence.evidence_weighted_coverage`; emission-weighted coverage tests.
- Worked example: `80 kg` with score 0 and `20 kg` with score 1 gives `EC=0.20`.

## EQ-10 — Data Quality Score

`DQS = 100 × sum_d(w_d × q_d)`, with `w_d ≥ 0` and `sum_d w_d = 1`.

- Purpose: summarize completeness, evidence, temporal, geographic, technological, methodological,
  factor-specificity, and verification-status quality for buyer policy.
- Variables/units: `q_d` and `w_d` are dimensionless; DQS is 0–100.
- Boundary/assumption: weights are versioned buyer/category configuration, not a universal standard.
- Validation/edge cases: exact dimension keys, finite scores in `[0,1]`, and weights summing to one.
- Python/test: `evidence.data_quality_score`; default and configurable-weight tests.
- Worked example: default-weight synthetic DQS is regenerated from the request, never hand-entered.

## EQ-11 — Combined policy score and grade

`S = w_P×P + w_D×DQS + w_T×T + w_TR×TR`, with weights summing to one.

- Purpose: combine policy indicators without altering the accounting result.
- Variables/units: all component/final scores are 0–100; grade bands A–F are configured thresholds.
- Boundary/assumption: performance benchmark, trend mapping, final weights, and grade bands belong to
  a versioned buyer policy snapshot.
- Validation/edge cases: score bounds, exact weight keys, descending bands, and sum-to-one are enforced.
- Python/test: `combined_scores`, `performance_score`, `trend_score`, `grade_for`; policy tests.
- Worked example: changing final weights changes score/grade and audit hash, never product emissions.

## EQ-12 — Supplier-specific, hybrid, fallback, or review route

1. All hard gates pass → `SUPPLIER_SPECIFIC`.
2. Otherwise sufficient supplier coverage plus approved fallback → `HYBRID`.
3. Otherwise approved fallback available → `SECONDARY_FALLBACK`.
4. Otherwise → `NEEDS_REVIEW` and no final reported buyer value.

For hybrid coverage `c`: `CI_hybrid = c×CI_supplier + (1-c)×CI_fallback`.

- Purpose: route imperfect supplier data while preventing false zero emissions.
- Variables/units: coverage is `[0,1]`; intensities share one functional unit.
- Boundary/assumption: gates and fallback approval are buyer policy.
- Validation/edge cases: a failed submission retains calculated supplier emissions; FAIL never means zero.
- Python/test: `engine.choose_route`, `service.run_assessment`; four-route matrix/end-to-end tests.
- Worked example: coverage 0.72 plus fallback 2.6 selects HYBRID when one evidence gate fails.

## EQ-13 — Canonical audit hash

`H = SHA256(CanonicalJSON(input, factor snapshots, policy snapshot, evidence checksums, code version))`

- Purpose: bind a result to its reproducibility envelope.
- Variables/units: SHA-256 hexadecimal digest; canonical floating values are stable decimal strings.
- Boundary/assumption: a hash demonstrates identical serialized inputs, not truthfulness or certification.
- Validation/edge cases: dictionary order does not change the hash; non-finite floats are rejected;
  changing an input, factor version, policy, or code version changes the digest.
- Python/test: `audit.canonical_json`, `audit_hash`; reorder/snapshot/change tests.
- Worked example: generated digest is in the worked example and response JSON.

## EQ-14 — Buyer Scope 3 aggregation

`E[b,t,category] = sum_i sum_p E[b<-i,p,t,category]`

- Purpose: aggregate supplier/product attributions into buyer Scope 3 reporting buckets.
- Variables/units: each record and total is kgCO2e; category is an explicit boundary label.
- Boundary/assumption: category mapping is set by the buyer/reporting policy; Category 1 and Category 4
  remain separate unless a labelled higher-level report deliberately sums them.
- Validation/edge cases: buyer/category labels must be non-empty; negative/non-finite emissions fail.
- Python/test: `engine.aggregate_buyer_scope3`; category-preservation test.
- Worked example: Buyer 1 records `(Cat1=10, Cat4=3, Cat1=2)` aggregate to Cat1=12 and Cat4=3.

## EQ-15 — Allocation anomaly ratio

`R_alloc = sum_b Q[b<-i,p,t] / Q_available[i,p,t]`

- Purpose: expose utilization of the available allocation pool and detect over-allocation.
- Variables/units: numerator/denominator share a product unit; ratio is dimensionless.
- Boundary/assumption: configurable policy may flag a high valid ratio; `R_alloc>1` is always a hard error.
- Validation/edge cases: `0/0` returns zero; positive allocation over zero availability fails; negative,
  non-finite, or ratio above one fails.
- Python/test: `engine.allocation_ratio`, `allocate_to_buyers`; ratio/zero/double-allocation tests.
- Worked example: `80,000 / 90,000 = 0.8889`.

## Cross-cutting edge-case rules

- Negative, NaN, and infinite activity/factor/quantity values are rejected.
- Missing factor ID/version blocks supplier-specific validation; an approved fallback or review is required.
- Activity and factor dimensions must be compatible; currency conversion is never inferred.
- Reporting period, product boundary, functional unit, factor validity/version, allocation metadata,
  evidence checksum, policy version, code version, draw count, and random seed are traceable.
- A grade or PASS/FAIL is procurement/buyer policy, not certification by TGO, ISO, or GHG Protocol.
