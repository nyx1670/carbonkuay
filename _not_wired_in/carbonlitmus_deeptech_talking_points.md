# Carbon Litmus — Deep-Tech Core: Live Defense Talking Points

**Rule for delivery:** say these in your own words, not verbatim — memorized-sounding answers read as scripted and lose credibility fast with investors. Know the *argument*, not the sentence.

---

## The one-line answer, if you only remember one thing

> "Anyone can multiply activity by an emission factor. What's hard — and what we spent months on — is everything that happens when that number has to survive an actual audit: gamed evidence, double-counted buyers, silently wrong assumptions, and a policy layer that isn't allowed to touch the accounting. That's the deep-tech core."

---

## Per-pillar quick defenses

**Emission-weighted evidence**
A naive verification score counts documents. Ours weights by how much emissions each document actually covers — so nobody can inflate their score by uploading a stack of small receipts while their biggest source stays unverified. That's a design decision born from knowing how these systems get gamed, not a library you import.

**Monte Carlo uncertainty**
The technique is textbook. What isn't: we support five distinct uncertainty distributions with real bound enforcement, and we know exactly when a result is mathematically undefined rather than just noisy — we reject it instead of guessing. Most tools that claim an uncertainty range are running one hardcoded ±10%.

**Multi-buyer ledger**
The double-counting fix isn't a formula, it's a database-level guarantee: allocated can never exceed available, enforced transactionally — not application logic a bug could quietly slip past.

**Immutable audit hash**
This is what turns "trust us" into "check it yourself." Every result is a hash of the input, the factor version, the policy version, and the code version. Change any one, the hash changes. Most carbon tools hand you a number with zero path back to how it was produced.

---

## The tough questions they'll actually ask

**"Is this patented?"**
No, and that's deliberate. The individual techniques — Monte Carlo, hashing — are public knowledge; a patent claim over them wouldn't survive scrutiny, and we'd rather be straight about that than have it uncovered in diligence. What we protect is the accumulated judgment in the edge cases, held as trade secret, improving faster than anyone copying the visible surface can catch up.

**"Couldn't a competitor rebuild this in a weekend?"**
They could rebuild the happy path in a weekend. They could not rebuild the parts you only discover by getting burned in production — what happens when a factor is missing, when someone tries to over-allocate, when uncertainty is genuinely undefined rather than just wide. That's not an algorithm gap. It's an experience gap.

**"Why not just use a consultancy, or a spreadsheet?"**
A consultancy's number is a PDF you have to trust. Ours is a hash you can verify. That's the whole pitch in one sentence.

**"How do you know your numbers are actually correct?"**
Every one of our equations maps to a specific function and a specific test — unit tests, property tests, reproducibility tests. That traceability is what we show an auditor. We don't ask them to trust us; we give them something to check.

**"What if TGO or GHG Protocol releases their own official tool?"**
Good — that's what we want. An official standard doesn't compete with us, it's the spec we build to. Compliance requirements don't kill calculation-engine companies; they create the demand for one rigorous enough to actually pass an audit.

**"What's your moat once someone bigger enters?"**
Two things that compound: accumulated edge-case correctness, and the multi-buyer network effect — once two companies in the same supply chain are both on the platform, their data makes each other's numbers better automatically. That's not something a competitor copies by reading our docs.

---

## Closing stakes line

> "This doesn't matter because of the math. It matters because Scope 3 numbers are about to carry real financial weight — procurement decisions, compliance, eventually capital. A number nobody can verify isn't a product, it's a liability waiting to happen. We built the version you can actually check."
