# Carbon Litmus — The 15 Equations: Origin, Function, Variables

A reference for understanding what each equation does and where it actually comes from —
useful both for building real intuition and for answering "which parts are ours" questions.

## Quick-scan summary

| EQ | Name | Tier | Primary reference |
|----|------|------|--------------------|
| 01 | Emissions by activity | Standard | GHG Protocol (activity × factor method) |
| 02 | Product allocation | Standard | GHG Protocol Product Standard (allocation methods) |
| 03 | Scope totals, Scope 2 dual reporting | Standard | GHG Protocol Corporate Standard + Scope 2 Guidance |
| 04 | Product carbon intensity | Standard | ISO 14067 (declared/functional unit) |
| 05 | Buyer attribution | Standard | GHG Protocol Scope 3 Standard, Category 1 |
| 06 | Multi-buyer conservation | Standard concept, CL formalization | GHG Protocol "no double counting" principle |
| 07 | Monte Carlo propagation | Standard | JCGM 101:2008 (GUM Supplement 1) |
| 08 | Uncertainty interval | Standard concept, CL formalization | JCGM/IPCC coverage-interval convention |
| 09 | Emission-weighted evidence coverage | **Carbon Litmus-specific** | none |
| 10 | Data Quality Score | Standard concept, CL formalization | LCA data-quality pedigree matrix |
| 11 | Combined policy score and grade | **Carbon Litmus-specific** (buyer policy) | none |
| 12 | Route selection (4-tier + hybrid blend) | Standard concept, CL formalization | GHG Protocol Scope 3 method hierarchy |
| 13 | Canonical audit hash | Standard (mechanism) | SHA-256 (NIST FIPS 180-4) + canonical JSON pattern |
| 14 | Buyer Scope 3 aggregation | Standard | GHG Protocol Scope 3 Standard (category structure) |
| 15 | Allocation anomaly ratio | **Carbon Litmus-specific** | none (general utilization-ratio pattern) |

**Reading the tiers**: roughly a third of these are pure GHG Protocol/ISO conformance — you don't get credit for "inventing" them, but you do need to implement them correctly, which is its own real work. The "CL formalization" tier is where a standard states a *principle* qualitatively and Carbon Litmus turned it into an exact, enforceable formula or threshold. The "CL-specific" tier — EQ-09, EQ-11, EQ-15, and the DQS-of-EQ-10's specific weights — is the genuinely original design work, and matches almost exactly what we identified as the real trade-secret material in the moat conversation.

---

## EQ-01 — Emissions by activity

**Formula**: `e[i,k,t] = A[i,k,t] × EF[k,t,v] × CF[k]`

**Reference**: GHG Protocol Corporate Accounting and Reporting Standard — this is *the* foundational activity-data × emission-factor method used across virtually every GHG accounting framework (also IPCC Guidelines, ISO 14064-1, TGO's own CFO/CFP methodology).

**Function**: Converts one activity (how much electricity, fuel, or material was used) into a CO2e emissions figure.

**Variables**:
- `A` — activity data: how much of something happened (e.g. 180 MWh of electricity)
- `EF` — emission factor: CO2e released per unit of activity (e.g. 0.5 kgCO2e/kWh)
- `CF` — conversion factor: a dimensionless multiplier, reserved for GWP conversion when a factor is expressed in a raw gas rather than already in CO2e (currently unused/=1 in the prototype)
- `i,k,t,v` — supplier, activity/source, reporting period, factor version (indices, not quantities)

---

## EQ-02 — Product allocation

**Formula**: `e[i,p,k,t] = e[i,k,t] × alpha[i,p,k,t]`, with `0 ≤ alpha ≤ 1` and `Σ_p alpha ≤ 1`

**Reference**: GHG Protocol Product Life Cycle Accounting and Reporting Standard — explicitly names allocation methods (physical/mass, energy content, economic, etc.) matching this equation's supported labels almost exactly.

**Function**: Splits emissions from a shared source (e.g. one factory serving multiple products) across those products, without inventing or losing any emissions in the split.

**Variables**:
- `alpha` — allocation share: the fraction of one activity line's emissions attributed to product `p` (dimensionless, 0 to 1)
- `p` — product (index)

---

## EQ-03 — Scope totals and Scope 2 method disclosure

**Formula**: `E[i,p,t,s] = Σ_(k∈K_s) e[i,p,k,t]`; `E_total = E_S1 + E_S2(selected) + E_relevant-S3`

**Reference**: GHG Protocol Corporate Standard (the Scope 1/2/3 framework itself) + GHG Protocol Scope 2 Guidance (2015), which specifically mandates *dual* reporting of Scope 2 — location-based and market-based, kept separate, with the reporting company selecting one as its primary total.

**Function**: Sums activity-line emissions into scope buckets, and enforces that Scope 2's two methods are never silently merged.

**Variables**:
- `s` — scope: Scope 1, Scope 2 (location-based), Scope 2 (market-based), or relevant upstream Scope 3
- `K_s` — the set of activity lines belonging to scope `s`
- `E[i,p,t,s]` — total emissions for one scope bucket

---

## EQ-04 — Product carbon intensity

**Formula**: `CI[i,p,t] = E_total[i,p,t] / Q[i,p,t]`

**Reference**: ISO 14067 (Product Carbon Footprint) requires results expressed per declared/functional unit; ISO 14040/14044 (LCA) establish the functional-unit concept generally.

**Function**: Normalizes total emissions by how much was produced, so results are comparable across activities of different sizes.

**Variables**:
- `Q` — production quantity (the functional unit, e.g. kg of product)
- `CI` — carbon intensity: emissions per unit produced (kgCO2e/unit)

---

## EQ-05 — Buyer attribution

**Formula**: `E[b←i,p,t] = CI[i,p,t] × Q[b←i,p,t]`

**Reference**: GHG Protocol Corporate Value Chain (Scope 3) Standard, Category 1 (Purchased Goods and Services) — this is verbatim the textbook "supplier-specific method" formula GHG Protocol gives.

**Function**: Attributes a specific buyer's share of a supplier's emissions, based on how much that buyer purchased.

**Variables**:
- `b` — buyer (index)
- `Q[b←i,p,t]` — quantity buyer `b` purchased from supplier `i`
- `E[b←i,p,t]` — emissions attributed to that specific buyer purchase

---

## EQ-06 — Multi-buyer conservation

**Formula**: `Σ_b Q[b←i,p,t] ≤ Q_available[i,p,t] ≤ Q_produced[i,p,t]`

**Reference**: No standard supplies this exact inequality — GHG Protocol's principle is qualitative ("avoid double counting"). This is Carbon Litmus's own translation of that principle into an enforceable constraint, backed by database-level transactional enforcement.

**Function**: Guarantees buyers collectively can never be allocated more than what was actually produced/available — the actual double-counting fix.

**Variables**:
- `Q_available` — quantity available to allocate this period (per the chosen produced-or-sold accounting rule)
- `Q_produced` — total quantity actually produced

---

## EQ-07 — Monte Carlo propagation

**Formula**: For draw `r`: `e_r[i,p,k,t] = A_r[i,k,t] × EF_r[k,t,v] × alpha[i,p,k,t]`, summed to `E_r[i,p,t]`

**Reference**: JCGM 101:2008 ("Supplement 1 to the GUM — Propagation of distributions using a Monte Carlo method") — the standard metrology reference for exactly this technique. Also IPCC's own Tier 2 recommended method for national GHG inventory uncertainty.

**Function**: Simulates many possible outcomes by resampling activity and factor values from their declared uncertainty distributions, to see the range of plausible results rather than one point estimate.

**Variables**:
- `r` — one Monte Carlo draw/realization (index)
- `A_r`, `EF_r` — activity and factor values sampled for that draw from their declared distributions
- `E_r` — total emissions for that one realization

---

## EQ-08 — Uncertainty interval

**Formula**: `U_rel = (P95 − P05) / (2 × P50)`, when `P50 > 0`

**Reference**: The percentile/coverage-interval convention follows JCGM/GUM practice and mirrors IPCC's standard "±% around a central estimate" uncertainty reporting. The exact ratio formula itself is a reasonable, standard-*style* derived statistic rather than one verbatim from a single named source — worth being precise that this specific normalization isn't itself a cited external formula.

**Function**: Compresses the full Monte Carlo output distribution into one summary number describing how wide the uncertainty band is, relative to the central estimate.

**Variables**:
- `P05, P50, P95` — the 5th/50th/95th percentiles of the simulated output distribution
- `U_rel` — relative half-width (dimensionless)

---

## EQ-09 — Emission-weighted evidence coverage

**Formula**: `EC = Σ_k(e_k × v_k) / Σ_k(e_k)`, where `0 ≤ v_k ≤ 1`

**Reference**: None. This is the clearest genuinely-original equation in the set — a standard mathematical *construction* (weighted average) applied to solve a problem Carbon Litmus specifically identified: a naive "% of activities with evidence" score is gameable.

**Function**: Weights evidence quality by how much emissions each activity line represents, not by document count — so padding coverage with many small, low-value receipts can't inflate the score while the biggest source stays unverified.

**Variables**:
- `v_k` — evidence quality score for activity line `k` (0 to 1)
- `EC` — overall coverage score (0 to 1), weighted by each line's emissions `e_k`

---

## EQ-10 — Data Quality Score

**Formula**: `DQS = 100 × Σ_d(w_d × q_d)`, with `w_d ≥ 0` and `Σ_d w_d = 1`

**Reference**: The general approach — a weighted composite score across quality dimensions like completeness, temporal match, geographic match, technological representativeness — is the LCA "data quality pedigree matrix" convention (originating with Weidema & Wesnæs, adopted into GHG Protocol's Scope 3 Technical Guidance and ISO 14044's data quality requirements). The *specific* 8 dimensions and default weights used here are Carbon Litmus/buyer-policy configuration, not mandated by the standard.

**Function**: Summarizes overall data quality as one 0-100 score, from multiple weighted quality dimensions.

**Variables**:
- `d` — one quality dimension (e.g. completeness, temporal match)
- `q_d` — the score for that dimension (0 to 1)
- `w_d` — the weight assigned to that dimension

---

## EQ-11 — Combined policy score and grade

**Formula**: `S = w_P×P + w_D×DQS + w_T×T + w_TR×TR`

**Reference**: None — explicitly identified in the spec itself as buyer policy, not accounting or a standard.

**Function**: Combines performance, data quality, trend, and traceability into a single configurable score, mapped to a letter grade by policy-set thresholds.

**Variables**:
- `P` — performance score (vs. a benchmark)
- `DQS` — data quality score from EQ-10
- `T` — trend score
- `TR` — traceability score
- `w_P, w_D, w_T, w_TR` — policy-configured weights summing to 1

---

## EQ-12 — Route selection (4-tier + hybrid blend)

**Logic**: gates pass → `SUPPLIER_SPECIFIC`; else sufficient coverage + fallback → `HYBRID`; else fallback available → `SECONDARY_FALLBACK`; else → `NEEDS_REVIEW`.
**Hybrid blend**: `CI_hybrid = c × CI_supplier + (1−c) × CI_fallback`

**Reference**: The four-tier hierarchy (supplier-specific > hybrid > average-data/secondary > can't-calculate) is GHG Protocol's own named methodology ranking for Scope 3 Category 1, described in the Scope 3 Technical Guidance almost exactly this way. The specific gate thresholds and the linear hybrid-blend formula are Carbon Litmus's own implementation choices.

**Function**: Decides which calculation method to use per case, and blends supplier and fallback data proportionally when coverage is partial.

**Variables**:
- `c` — supplier-data coverage fraction (0 to 1)
- `CI_supplier`, `CI_fallback` — intensity computed from supplier-specific vs. fallback/average data

---

## EQ-13 — Canonical audit hash

**Formula**: `H = SHA256(CanonicalJSON(input, factor snapshots, policy snapshot, evidence checksums, code version))`

**Reference**: SHA-256 is a public NIST standard (FIPS 180-4) — not invented here at all. Canonical JSON serialization (deterministic, order-independent, before hashing) is a well-known general software pattern, also not carbon-specific. What's Carbon Litmus's own choice is *which fields* get bundled into the envelope.

**Function**: Produces a fingerprint of exactly what went into a result — any change to the input, factor version, policy, or code changes the hash.

**Variables**:
- `H` — the resulting hex digest (64 characters)
- `CanonicalJSON(...)` — the stable, order-independent serialization of everything bundled together

---

## EQ-14 — Buyer Scope 3 aggregation

**Formula**: `E[b,t,category] = Σ_i Σ_p E[b←i,p,t,category]`

**Reference**: GHG Protocol Scope 3 Standard's 15-category structure — a reporting company sums a category (e.g. Category 1) across all its suppliers, and reports each category separately rather than merged. Standard structure; the summation itself is basic aggregation.

**Function**: Rolls up all of a buyer's individual supplier/product attributions into their total Scope 3 footprint, per category.

**Variables**:
- `category` — one of GHG Protocol's 15 Scope 3 categories (e.g. Category 1, Category 4)
- the double sum aggregates across every supplier `i` and every product `p` that buyer `b` purchased

---

## EQ-15 — Allocation anomaly ratio

**Formula**: `R_alloc = Σ_b Q[b←i,p,t] / Q_available[i,p,t]`

**Reference**: None from GHG Protocol/ISO — a utilization-ratio pattern common in operations/inventory management, applied by Carbon Litmus specifically to monitor the EQ-06 constraint as an inspectable number rather than just a pass/fail boolean.

**Function**: Exposes how much of the available allocation pool has been used, and flags over-allocation (ratio above 1) as an anomaly.

**Variables**:
- `R_alloc` — allocation ratio (0 to 1 normally; above 1 is always a hard error)
