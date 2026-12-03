# Planted-gap eval (synthetic Doku-Assistent technical file)

> Research prototype, not legal or regulatory advice. The technical file and the answer key were written together by the project author (Claude); the evidence-linking and contradiction judgements were made by separate agents that did not see the key.

- Judged by: evidence: openai:gpt-6-luna (run 20261203T120427Z-evidence-89dada-54b1bf, not stored), contradiction: openai:gpt-6-luna (run 20261203T121320Z-contradiction-2dc887-d0fd03, not stored)
- Code: `4a244bd`

## Results

| Check | Detected | Strict |
|---|---:|---:|
| Planted gaps found (no current full evidence) | 4/5 | 2/5 |
| Outdated evidence found (superseded document, or replaced model/dataset) | 3/5 | 3/5 |
| Documented controls covered (no false gap) | 14/19 | 13/19 |
| Planted contradictions found | 1/1 | – |

*Strict*: every requirement matched by the entry has exactly the expected status (for gaps: not even partial evidence was proposed).

Findings outside the answer key (not errors by definition; to inspect): 0 contradiction(s), 1 gap and 0 outdated requirement(s).

## Per entry

| Entry | Kind | Provision | Matched requirement statuses | Correct |
|---|---|---|---|---|
| G1 | gap | MDR anx_I.sec_17.4 | partial | yes |
| G2 | gap | AI Act art_14.par_4.pt_e | covered | **no** |
| G3a | gap | AI Act art_12.par_1 | gap | yes |
| G3b | gap | AI Act art_12.par_2 | partial, partial, gap | yes |
| G4 | gap | AI Act art_10.par_2 “biases” | gap, gap | yes |
| O1 | outdated | AI Act art_9.par_2.pt_c | partial | **no** |
| O2 | outdated | MDR anx_I.sec_3 “production phase” | outdated | yes |
| O3 | outdated | MDR anx_I.sec_3 “amend control measures” | outdated | yes |
| O4 | outdated | AI Act art_10.par_2.pt_b | partial | **no** |
| O5 | outdated | AI Act art_10.par_2.pt_e | outdated | yes |
| C01 | covered | AI Act art_9.par_1 | covered | yes |
| C02 | covered | AI Act art_9.par_2.pt_a | partial | **no** |
| C03 | covered | AI Act art_9.par_2.pt_b | covered | yes |
| C04 | covered | AI Act art_9.par_2.pt_d | covered | yes |
| C06 | covered | AI Act art_10.par_2.pt_c | covered | yes |
| C07 | covered | AI Act art_11.par_1 “drawn up before” | covered | yes |
| C08 | covered | AI Act art_14.par_1 | covered | yes |
| C09 | covered | AI Act art_14.par_4.pt_a | partial | **no** |
| C10 | covered | AI Act art_14.par_4.pt_b | covered | yes |
| C11 | covered | AI Act art_14.par_4.pt_c | covered | yes |
| C12 | covered | AI Act art_14.par_4.pt_d | partial | **no** |
| C13 | covered | AI Act art_15.par_1 | partial | **no** |
| C14 | covered | MDR anx_I.sec_3 “risk management system” | covered | yes |
| C15 | covered | MDR anx_I.sec_3.pt_a | covered | yes |
| C16 | covered | MDR anx_I.sec_3.pt_b | covered | yes |
| C17 | covered | MDR anx_I.sec_3.pt_c | covered | yes |
| C18 | covered | MDR anx_I.sec_4 “inform users” | covered | yes |
| C19 | covered | MDR anx_I.sec_17.1 | partial, covered | yes |
| C20 | covered | MDR anx_I.sec_17.2 | partial | **no** |
| X1 | contradiction | DA-IP-001 §2 vs DA-IFU-001 §2 | – | yes |

## Gaps and outdated findings outside the answer key

- gap: AI Act Art. 11(1) — The provider that is an SME, including a start-up, or an SMC and opts to provide the information required in Annex IV in a simplified manner shall use the simplified technical documentation form established by the Commission.
