# Extraction scored against the answer keys

Scored 18 of 18 documents (300 rows, 1800 cells). Offline: no API call was made.

## Headline

**Silent errors: 1 of 300 rows (0.3%; 95% Wilson interval 0.1% to 1.9%).** A silent error is a row with a wrong cell that the validator accepted with no flag.
Cells matching the key: 1798 of 1800. Rows with a wrong cell: 2 of 300.

## 1. Field accuracy

Share of cells that match the key exactly (amounts compared as paise), with the 95% Wilson score interval.

### All documents (18 documents, 300 rows)

| Field | Correct | Share | 95% interval |
|---|---|---|---|
| date | 300/300 | 100.0% | 98.7% to 100.0% |
| narration | 299/300 | 99.7% | 98.1% to 99.9% |
| ref_no | 300/300 | 100.0% | 98.7% to 100.0% |
| debit | 300/300 | 100.0% | 98.7% to 100.0% |
| credit | 299/300 | 99.7% | 98.1% to 99.9% |
| balance | 300/300 | 100.0% | 98.7% to 100.0% |
| all fields | 1798/1800 | 99.9% | 99.6% to 100.0% |

### English, clean (3 documents, 50 rows)

| Field | Correct | Share | 95% interval |
|---|---|---|---|
| date | 50/50 | 100.0% | 92.9% to 100.0% |
| narration | 50/50 | 100.0% | 92.9% to 100.0% |
| ref_no | 50/50 | 100.0% | 92.9% to 100.0% |
| debit | 50/50 | 100.0% | 92.9% to 100.0% |
| credit | 50/50 | 100.0% | 92.9% to 100.0% |
| balance | 50/50 | 100.0% | 92.9% to 100.0% |
| all fields | 300/300 | 100.0% | 98.7% to 100.0% |

### English, scanned (3 documents, 50 rows)

| Field | Correct | Share | 95% interval |
|---|---|---|---|
| date | 50/50 | 100.0% | 92.9% to 100.0% |
| narration | 50/50 | 100.0% | 92.9% to 100.0% |
| ref_no | 50/50 | 100.0% | 92.9% to 100.0% |
| debit | 50/50 | 100.0% | 92.9% to 100.0% |
| credit | 50/50 | 100.0% | 92.9% to 100.0% |
| balance | 50/50 | 100.0% | 92.9% to 100.0% |
| all fields | 300/300 | 100.0% | 98.7% to 100.0% |

### Hindi, clean (3 documents, 50 rows)

| Field | Correct | Share | 95% interval |
|---|---|---|---|
| date | 50/50 | 100.0% | 92.9% to 100.0% |
| narration | 50/50 | 100.0% | 92.9% to 100.0% |
| ref_no | 50/50 | 100.0% | 92.9% to 100.0% |
| debit | 50/50 | 100.0% | 92.9% to 100.0% |
| credit | 50/50 | 100.0% | 92.9% to 100.0% |
| balance | 50/50 | 100.0% | 92.9% to 100.0% |
| all fields | 300/300 | 100.0% | 98.7% to 100.0% |

### Hindi, scanned (3 documents, 50 rows)

| Field | Correct | Share | 95% interval |
|---|---|---|---|
| date | 50/50 | 100.0% | 92.9% to 100.0% |
| narration | 50/50 | 100.0% | 92.9% to 100.0% |
| ref_no | 50/50 | 100.0% | 92.9% to 100.0% |
| debit | 50/50 | 100.0% | 92.9% to 100.0% |
| credit | 49/50 | 98.0% | 89.5% to 99.6% |
| balance | 50/50 | 100.0% | 92.9% to 100.0% |
| all fields | 299/300 | 99.7% | 98.1% to 99.9% |

### Bengali, clean (3 documents, 50 rows)

| Field | Correct | Share | 95% interval |
|---|---|---|---|
| date | 50/50 | 100.0% | 92.9% to 100.0% |
| narration | 50/50 | 100.0% | 92.9% to 100.0% |
| ref_no | 50/50 | 100.0% | 92.9% to 100.0% |
| debit | 50/50 | 100.0% | 92.9% to 100.0% |
| credit | 50/50 | 100.0% | 92.9% to 100.0% |
| balance | 50/50 | 100.0% | 92.9% to 100.0% |
| all fields | 300/300 | 100.0% | 98.7% to 100.0% |

### Bengali, scanned (3 documents, 50 rows)

| Field | Correct | Share | 95% interval |
|---|---|---|---|
| date | 50/50 | 100.0% | 92.9% to 100.0% |
| narration | 49/50 | 98.0% | 89.5% to 99.6% |
| ref_no | 50/50 | 100.0% | 92.9% to 100.0% |
| debit | 50/50 | 100.0% | 92.9% to 100.0% |
| credit | 50/50 | 100.0% | 92.9% to 100.0% |
| balance | 50/50 | 100.0% | 92.9% to 100.0% |
| all fields | 299/300 | 99.7% | 98.1% to 99.9% |

## 2. Mismatched cells

2 cells differ from the key. null is a blank cell.

| File | Serial | Field | Key | Extracted | Validator |
|---|---|---|---|---|---|
| seed42_hi_scanned | 17 | credit | null | "1,340.99" | quarantined (BOTH_DEBIT_AND_CREDIT) |
| seed42_bn_scanned | 16 | narration | "IMPS/RZP291422089/RAZORPAY/SETTLEMENT" | "IMPS/RZP29142202089/RAZORPAY/SETTLEMENT" | accepted clean |

## 3. Gap detection

Each statement is missing one line, so one row must be flagged with the size of the missing amount. Exact means the validator raised a chain break on the key's row, for the key's amount, and on no other row.

**Exact in 18 of 18 documents.**

| Document | Key gap | Validator flagged | Exact | Other findings |
|---|---|---|---|---|
| seed7_en_clean | row 1, 21,063.93 | row 1, 21,063.93 | yes | - |
| seed7_en_scanned | row 1, 21,063.93 | row 1, 21,063.93 | yes | - |
| seed7_hi_clean | row 1, 21,063.93 | row 1, 21,063.93 | yes | - |
| seed7_hi_scanned | row 1, 21,063.93 | row 1, 21,063.93 | yes | - |
| seed7_bn_clean | row 1, 21,063.93 | row 1, 21,063.93 | yes | - |
| seed7_bn_scanned | row 1, 21,063.93 | row 1, 21,063.93 | yes | - |
| seed42_en_clean | row 13, 7,227.29 | row 13, 7,227.29 | yes | - |
| seed42_en_scanned | row 13, 7,227.29 | row 13, 7,227.29 | yes | - |
| seed42_hi_clean | row 13, 7,227.29 | row 13, 7,227.29 | yes | - |
| seed42_hi_scanned | row 13, 7,227.29 | row 13, 7,227.29 | yes | row 17 quarantined (BOTH_DEBIT_AND_CREDIT) |
| seed42_bn_clean | row 13, 7,227.29 | row 13, 7,227.29 | yes | - |
| seed42_bn_scanned | row 13, 7,227.29 | row 13, 7,227.29 | yes | - |
| seed2026_en_clean | row 8, 13,103.92 | row 8, 13,103.92 | yes | - |
| seed2026_en_scanned | row 8, 13,103.92 | row 8, 13,103.92 | yes | - |
| seed2026_hi_clean | row 8, 13,103.92 | row 8, 13,103.92 | yes | - |
| seed2026_hi_scanned | row 8, 13,103.92 | row 8, 13,103.92 | yes | - |
| seed2026_bn_clean | row 8, 13,103.92 | row 8, 13,103.92 | yes | - |
| seed2026_bn_scanned | row 8, 13,103.92 | row 8, 13,103.92 | yes | - |

## 4. Silent errors

**Silent errors: 1 of 300 rows (0.3%; 95% Wilson interval 0.1% to 1.9%).** A silent error is a row with a wrong cell that the validator accepted with no flag.

What the validator did with each row:

| Validator verdict | Rows with a wrong cell | Rows with every cell right |
|---|---|---|
| accepted clean | 1 | 280 |
| accepted with a flag | 0 | 18 |
| quarantined | 1 | 0 |
| not extracted | 0 | 0 |

Silent errors by field: narration 1.

| File | Serial | Wrong fields |
|---|---|---|
| seed42_bn_scanned | 16 | narration |

Rows that were right but flagged or held back: 18; 18 of them on the key's gap row (expected), 0 false alarms.

## 5. Confidence

Sarvam's per-field confidence on the six scored fields of each transaction row, for right and wrong cells. A filled cell has text in it; a blank one is null. The opening and closing balances carry a confidence too; they are not scored here.

| Cells | Count | Confidence (value x count) | Mean |
|---|---|---|---|
| right, filled | 1433 | 1 x 1433 | 1.000 |
| right, blank | 365 | 0 x 365 | 0.000 |
| wrong, filled | 2 | 1 x 2 | 1.000 |
| wrong, blank | 0 | - | - |

Every filled cell, right or wrong, carries the same confidence (1). Confidence did not separate the wrong cells from the right ones.

Blank cells and filled cells carry different confidences (0 against 1): here confidence tells whether a cell has text in it, not whether the text is right.

## Limits of this evaluation

- The documents are synthetic, generated by this repository from seeded data. The scanned condition is mildly degraded (a small rotation, uneven lighting, slight blur, light noise, JPEG compression). Real statements are messier and more varied, so these numbers do not predict accuracy on them.
- The 18 documents are 3 statements rendered in 3 languages and 2 conditions, so the same transactions recur in every group and the cells are not independent draws. The Wilson intervals treat them as independent, so they are narrower than they should be.
- The validator checks the balance chain, which covers amounts and balances. It cannot see a wrong date, narration or reference that is still well formed (inferred from how the check works; section 4 is the evidence). Only a key finds those, and a real statement has no key.
