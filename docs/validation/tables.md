### R1 on the generated history (237 labelled days with a 7+ day baseline; 58 early days skipped)

| Pattern | Days | Precision | Recall |
|---|---|---|---|
| physical_loss | 11 | 0.909 | 0.909 |
| billing_artifact | 7 | 1.0 | 1.0 |
| demand_surge | 4 | 0.5 | 0.75 |
| normal | 215 | 0.991 | 0.981 |

Confusion (rows = tag, columns = R1 pattern):

| tag \ R1 | physical_loss | billing_artifact | demand_surge | normal |
|---|---|---|---|---|
| physical_loss | 10 | 0 | 0 | 1 |
| billing_artifact | 0 | 7 | 0 | 0 |
| demand_surge | 0 | 0 | 3 | 1 |
| normal | 1 | 0 | 3 | 211 |

False physical-loss flags on ordinary generated days: **1 of 215**.

### R1 on every real tagged row (9 of 10 match the tag)

| DMA | Day | Source | Tag | R1 pattern | Match |
|---|---|---|---|---|---|
| BRD-005 | 2025-12-02 | holdout | physical_leak_onset | physical_loss | yes |
| DHN-003 | 2025-11-30 | original | billing_batch_artifact | billing_artifact | yes |
| GUL-014 | 2025-12-01 | original | physical_leak_onset | physical_loss | yes |
| JTR-002 | 2025-12-02 | scenario_a | billing_batch_artifact | billing_artifact | yes |
| MDP-007 | 2025-11-29 | original | heat_demand_surge | demand_surge | yes |
| MDP-007 | 2025-11-30 | original | physical_leak_onset | physical_loss | yes |
| MDP-007 | 2025-12-01 | original | physical_leak_onset | physical_loss | yes |
| MDP-007 | 2025-12-02 | scenario_d | physical_leak_onset | physical_loss | yes |
| MDP-007 | 2025-12-03 | scenario_d | heat_demand_surge | multi_cause | **no** |
| UTT-011 | 2025-12-02 | holdout | ok | normal | yes |

### Billing artifacts with the `billing_batch` flag removed

| DMA | Day | Source | With flag | Without flag |
|---|---|---|---|---|
| BRD-005 | 2025-10-31 | generated | billing_artifact | billing_artifact |
| DHN-003 | 2025-10-31 | generated | billing_artifact | billing_artifact |
| DHN-003 | 2025-11-30 | original | billing_artifact | billing_artifact |
| GUL-014 | 2025-10-31 | generated | billing_artifact | billing_artifact |
| JTR-002 | 2025-12-02 | scenario_a | billing_artifact | billing_artifact |
| MDP-007 | 2025-10-31 | generated | billing_artifact | normal |
| MDP-019 | 2025-10-31 | generated | billing_artifact | billing_artifact |
| MOT-012 | 2025-10-31 | generated | billing_artifact | normal |
| UTT-011 | 2025-10-31 | generated | billing_artifact | billing_artifact |

### Detection delay

| DMA | Data | Leak starts (tag) | First flagged | Delay | Pattern | NF vs baseline | CUSUM onset / alarm |
|---|---|---|---|---|---|---|---|
| UTT-011 | generated | 2025-11-05 | 2025-11-06 | 1 d | physical_loss | 1.259 | 2025-11-05 / 2025-11-06 |
| MOT-012 | generated | 2025-11-18 | 2025-11-18 | 0 d | physical_loss | 1.143 | 2025-11-13 / 2025-11-16 |
| MDP-007 | provided | 2025-11-30 | 2025-11-30 | 0 d | physical_loss | 1.52 | 2025-11-29 / 2025-11-30 |
| GUL-014 | provided | 2025-12-01 | 2025-12-01 | 0 d | physical_loss | 1.178 | 2025-11-29 / 2025-11-30 |

GUL-014 day by day (provided rows):

| Day | R1 pattern | NF vs baseline | CUSUM onset / alarm |
|---|---|---|---|
| 2025-11-28 | normal | 1.0 | None / None |
| 2025-11-29 | normal | 1.049 | None / None |
| 2025-11-30 | physical_loss | 1.088 | 2025-11-29 / 2025-11-30 |
| 2025-12-01 | physical_loss | 1.178 | 2025-11-29 / 2025-11-30 |

### R2 night-flow-share component: learned vs hand-set (AUC for physical loss)

| Rows | n | Leak rows | AUC learned | AUC hand-set |
|---|---|---|---|---|
| generated (in sample for the learned model) | 237 | 11 | 1.0 | 0.996 |
| real tagged rows (out of sample) | 10 | 5 | 0.84 | 0.96 |

### R3 on the 15 real reports

| Check | Result |
|---|---|
| Language (detected vs hand label) | 15 / 15 (the pack's own labels: 12 / 15) |
| DMA resolution | 15 / 15 |
| Intent | 15 / 15 |
| Duplicate pairs, pack's duplicate_of used | precision 1.0, recall 1.0 (11 of 11 true pairs, 11 predicted) |
| Duplicate pairs, duplicate_of **hidden** | precision 1.0, recall 0.545 (6 of 11 true pairs, 6 predicted) |
| Same-incident pairs, duplicate_of used | precision 1.0, recall 1.0 (48 of 48 true pairs, 48 predicted) |
| Same-incident pairs, duplicate_of **hidden** | precision 1.0, recall 1.0 (48 of 48 true pairs, 48 predicted) |
| Incidents found with duplicate_of hidden | 4 (hand label: 4) |

| Report | Pack lang | Detected | True | DMA (method) | True DMA | Intent | True intent |
|---|---|---|---|---|---|---|---|
| RPT-1001 | bn | bn | bn | GUL-014 (hint) | GUL-014 | low_pressure | low_pressure |
| RPT-1002 | en | en | en | GUL-014 (hint) | GUL-014 | low_pressure | low_pressure |
| RPT-1003 | mixed | bn | bn | GUL-014 (hint) | GUL-014 | no_water | no_water |
| RPT-1010 | en | mixed | mixed | MDP-007 (hint) | MDP-007 | low_pressure | low_pressure |
| RPT-1020 | en | mixed | mixed | DHN-003 (hint) | DHN-003 | low_pressure | low_pressure |
| RPT-B-0001 | bn | bn | bn | DHN-003 (hint) | DHN-003 | no_water | no_water |
| RPT-B-0002 | bn | bn | bn | DHN-003 (hint) | DHN-003 | no_water | no_water |
| RPT-B-0003 | en | en | en | DHN-003 (hint) | DHN-003 | no_water | no_water |
| RPT-B-0004 | bn | bn | bn | DHN-003 (hint) | DHN-003 | low_pressure | low_pressure |
| RPT-B-0005 | en | en | en | DHN-003 (gazetteer) | DHN-003 | no_water | no_water |
| RPT-B-0006 | bn | bn | bn | DHN-003 (hint) | DHN-003 | no_water | no_water |
| RPT-B-0007 | en | en | en | DHN-003 (gazetteer) | DHN-003 | low_pressure | low_pressure |
| RPT-B-0008 | bn | bn | bn | DHN-003 (hint) | DHN-003 | no_water | no_water |
| RPT-B-0009 | en | en | en | DHN-003 (gazetteer) | DHN-003 | other | other |
| RPT-B-0010 | bn | bn | bn | DHN-003 (hint) | DHN-003 | no_water | no_water |

### Ranking quality on the real data states (out of sample)

P@2 = share of the top 2 that is relevant (out of 1 when only one DMA is relevant). Gap = lowest priority of a relevant DMA vs highest priority of any other DMA (learned ranker).

| State | Relevant | Learned: top 3 | P@2 | MRR | Gap | Fallback: top 3 | P@2 | MRR | Trap DMA rank (learned / fallback) |
|---|---|---|---|---|---|---|---|---|---|
| baseline | GUL-014, MDP-007 | MDP-007, GUL-014, JTR-002 | 1.0 | 1.0 | 103.15 vs 2.43 | MDP-007, GUL-014, JTR-002 | 1.0 | 1.0 | - |
| A billing spike | GUL-014, MDP-007 | GUL-014, MDP-007, JTR-002 | 1.0 | 1.0 | 88.95 vs 2.56 | GUL-014, MDP-007, JTR-002 | 1.0 | 1.0 | JTR-002 #3 / #3 |
| B report flood | GUL-014, MDP-007 | MDP-007, GUL-014, DHN-003 | 1.0 | 1.0 | 103.15 vs 2.62 | MDP-007, GUL-014, DHN-003 | 1.0 | 1.0 | DHN-003 #3 / #3 |
| C stale pressure | GUL-014, MDP-007 | MDP-007, GUL-014, JTR-002 | 1.0 | 1.0 | 89.7 vs 2.43 | MDP-007, GUL-014, JTR-002 | 1.0 | 1.0 | - |
| B + C | GUL-014, MDP-007 | MDP-007, GUL-014, DHN-003 | 1.0 | 1.0 | 89.7 vs 2.62 | MDP-007, GUL-014, DHN-003 | 1.0 | 1.0 | DHN-003 #3 / #3 |
| D combined stress | GUL-014, MDP-007 | MDP-007, GUL-014, JTR-002 | 1.0 | 1.0 | 82.13 vs 2.93 | MDP-007, GUL-014, JTR-002 | 1.0 | 1.0 | - |
| E case closure | MDP-007 | MDP-007, GUL-014, JTR-002 | 1.0 | 1.0 | 88.95 vs 3.15 | MDP-007, GUL-014, JTR-002 | 1.0 | 1.0 | - |
| holdout | BRD-005, GUL-014, MDP-007 | GUL-014, MDP-007, BRD-005 | 1.0 | 1.0 | 68.12 vs 2.56 | GUL-014, MDP-007, BRD-005 | 1.0 | 1.0 | - |

Generated leak days (11 days, UTT-011 and MOT-012; in sample for the learned ranker): learned MRR 1.0, top-1 11, top-2 11; fallback MRR 1.0, top-1 11, top-2 11.

| Day | Leak DMA | Rank (learned) | Rank (fallback) |
|---|---|---|---|
| 2025-11-05 | UTT-011 | 1 | 1 |
| 2025-11-06 | UTT-011 | 1 | 1 |
| 2025-11-07 | UTT-011 | 1 | 1 |
| 2025-11-08 | UTT-011 | 1 | 1 |
| 2025-11-09 | UTT-011 | 1 | 1 |
| 2025-11-10 | UTT-011 | 1 | 1 |
| 2025-11-11 | UTT-011 | 1 | 1 |
| 2025-11-18 | MOT-012 | 1 | 1 |
| 2025-11-19 | MOT-012 | 1 | 1 |
| 2025-11-20 | MOT-012 | 1 | 1 |
| 2025-11-21 | MOT-012 | 1 | 1 |

### Ablation: each role switched off in turn

Cell = top 3 (P@2 / MRR); **bold** when the top 2 changed; Δ = DMAs whose rank changed (of 8).

| State | All roles | without R1 flow | without R2 pressure+WO | without R3 reports | without R4 impact |
|---|---|---|---|---|---|
| baseline | MDP-007, GUL-014, JTR-002 (1.0 / 1.0) | **GUL-014, MDP-007, JTR-002 (1.0 / 1.0)** Δ2 | MDP-007, GUL-014, BRD-005 (1.0 / 1.0) Δ4 | MDP-007, GUL-014, JTR-002 (1.0 / 1.0) Δ0 | MDP-007, GUL-014, JTR-002 (1.0 / 1.0) Δ0 |
| A billing spike | GUL-014, MDP-007, JTR-002 (1.0 / 1.0) | GUL-014, MDP-007, JTR-002 (1.0 / 1.0) Δ0 | **MDP-007, GUL-014, BRD-005 (1.0 / 1.0)** Δ6 | **MDP-007, GUL-014, JTR-002 (1.0 / 1.0)** Δ2 | **MDP-007, GUL-014, JTR-002 (1.0 / 1.0)** Δ2 |
| B report flood | MDP-007, GUL-014, DHN-003 (1.0 / 1.0) | **GUL-014, MDP-007, JTR-002 (1.0 / 1.0)** Δ4 | MDP-007, GUL-014, DHN-003 (1.0 / 1.0) Δ4 | MDP-007, GUL-014, JTR-002 (1.0 / 1.0) Δ2 | MDP-007, GUL-014, DHN-003 (1.0 / 1.0) Δ0 |
| C stale pressure | MDP-007, GUL-014, JTR-002 (1.0 / 1.0) | **GUL-014, JTR-002, MDP-007 (0.5 / 1.0)** Δ3 | MDP-007, GUL-014, BRD-005 (1.0 / 1.0) Δ4 | MDP-007, GUL-014, JTR-002 (1.0 / 1.0) Δ0 | MDP-007, GUL-014, JTR-002 (1.0 / 1.0) Δ0 |
| B + C | MDP-007, GUL-014, DHN-003 (1.0 / 1.0) | **GUL-014, JTR-002, DHN-003 (0.5 / 1.0)** Δ3 | MDP-007, GUL-014, DHN-003 (1.0 / 1.0) Δ4 | MDP-007, GUL-014, JTR-002 (1.0 / 1.0) Δ2 | MDP-007, GUL-014, DHN-003 (1.0 / 1.0) Δ0 |
| D combined stress | MDP-007, GUL-014, JTR-002 (1.0 / 1.0) | **GUL-014, JTR-002, MDP-007 (0.5 / 1.0)** Δ3 | MDP-007, GUL-014, BRD-005 (1.0 / 1.0) Δ4 | MDP-007, GUL-014, JTR-002 (1.0 / 1.0) Δ0 | MDP-007, GUL-014, JTR-002 (1.0 / 1.0) Δ0 |
| E case closure | MDP-007, GUL-014, JTR-002 (1.0 / 1.0) | **MDP-007, JTR-002, GUL-014 (1.0 / 1.0)** Δ2 | MDP-007, GUL-014, BRD-005 (1.0 / 1.0) Δ4 | **MDP-007, JTR-002, GUL-014 (1.0 / 1.0)** Δ2 | MDP-007, GUL-014, JTR-002 (1.0 / 1.0) Δ0 |
| holdout | GUL-014, MDP-007, BRD-005 (1.0 / 1.0) | GUL-014, MDP-007, BRD-005 (1.0 / 1.0) Δ4 | **MDP-007, BRD-005, GUL-014 (1.0 / 1.0)** Δ8 | **MDP-007, GUL-014, BRD-005 (1.0 / 1.0)** Δ2 | **MDP-007, BRD-005, GUL-014 (1.0 / 1.0)** Δ3 |
