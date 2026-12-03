# What if: ASM-DA-001 vs ASM-DA-002 (Doku-Assistent)

> Research prototype, not legal or regulatory advice. Both assessments are reasoned and conditional on their stated assumptions; neither is a classification decision.

**ASM-DA-002 asks:** What if the intended purpose is the one described in the instructions for use (DA-IFU-001 §2): diagnosis suggestions that the physician uses when deciding on treatment? How does the assessment change compared with ASM-DA-001?

## Assumptions of ASM-DA-001

- A1: The intended purpose is the one stated in DA-IP-001 §2: documentation support with ICD-10-GM code proposals, not a basis for diagnostic or therapeutic decisions.
- A2: The manufacturer's classification of the software as a medical device of class IIa (DA-IP-001 §5) is taken as given and not derived here. (ASM-DA-002 derives the class under MDR Rule 11 for the intended purpose described in the IFU.)
- A3: Following A2, the device's conformity assessment under the MDR involves a notified body. This is an assumption, not verified against ingested provisions.

## Assumptions of ASM-DA-002

- B1: The intended purpose includes providing diagnosis suggestions with ICD-10-GM codes that the treating physician uses when deciding on the further treatment of the patient, as written in DA-IFU-001 §2.
- B2: The severity of harm that a wrong treatment decision based on a wrong suggestion could cause has not been assessed in the technical file; it is therefore open whether such decisions may cause a serious or irreversible deterioration of a person's state of health.
- B3: As in ASM-DA-001, the conformity assessment under the MDR is assumed to involve a notified body for the resulting class; the MDR conformity assessment procedures are not ingested, so this is not verified here.

## Legal basis cited

Only in ASM-DA-001:
- DA-IP-001 v1.0 §5
- MDR Art. 10(1)

Only in ASM-DA-002:
- AI Act Art. 14(1)
- DA-IFU-001 v1.0 §2
- MDR Annex I §3
- MDR Annex VIII §6.3
- MDR Art. 2, point (12)

Cited by both:
- AI Act Annex I, point 11
- AI Act Art. 113, point (c)(ii)
- AI Act Art. 16, point (a)
- AI Act Art. 6(1)(a)
- AI Act Art. 6(1)(b)
- DA-IP-001 v1.0 §2

## Conclusions

- **ASM-DA-001:** If assumptions A1-A3 hold, Doku-Assistent is assessed as a high-risk AI system under AI Act Art. 6(1), and the requirements of the assessed provisions below apply to its provider (AI Act) and manufacturer (MDR). This is a reasoned assessment for a research prototype, not a legal determination.
- **ASM-DA-002:** If B1-B3 hold, Doku-Assistent is software under MDR Rule 11 in class IIa or higher (the class depends on the unassessed severity, B2) and a high-risk AI system under AI Act Art. 6(1). The requirement scope does not change, but the technical file must resolve the intended-purpose contradiction and assess risks of treatment decisions. This is a reasoned assessment for a research prototype, not a legal determination.

## Effect on the assessed requirements

Scope only in ASM-DA-001: none; only in ASM-DA-002: none.

Statuses ASM-DA-001: {'covered': 36, 'outdated': 3, 'partial': 14, 'gap': 9, 'not_applicable': 3}
Statuses ASM-DA-002: {'covered': 36, 'outdated': 3, 'partial': 14, 'gap': 9, 'not_applicable': 3}

No requirement changes status: the requirement set and the evidence are the same, so the difference lies in the classification basis and its consequences named in the reasoning of ASM-DA-002.

## Reasoning of ASM-DA-002

- Under MDR Art. 2(12), the intended purpose is the use intended according to the data supplied by the manufacturer, including the instructions for use. B1 is therefore not only hypothetical: as long as the IFU says so, it is part of the intended purpose, and it contradicts DA-IP-001 §2. [mdr:art_2.pt_12; section:DA-IFU-001@1.0#2; section:DA-IP-001@1.0#2]
- Under Rule 11 (MDR Annex VIII, Section 6.3), software intended to provide information used to take decisions with diagnosis or therapeutic purposes is class IIa, class IIb if such decisions may cause a serious deterioration of a person's state of health or a surgical intervention, and class III if they may cause death or an irreversible deterioration. With B1 the software falls under this rule; with B2 open, the class is IIa or higher, not determined. [mdr:anx_VIII.sec_6.3; section:DA-IFU-001@1.0#2]
- With B3, the device is a product covered by Annex I point 11 that undergoes third-party conformity assessment, so it is high-risk under AI Act Art. 6(1); the provider must ensure compliance with Chapter III Section 2 (Art. 16(a)), applicable from the date in Art. 113 point (c)(ii). [ai_act:art_6.par_1.pt_a; ai_act:art_6.par_1.pt_b; ai_act:anx_I.pt_11; ai_act:art_16.pt_a; ai_act:art_113.pt_c.subpt_ii]
- Compared with ASM-DA-001, the high-risk conclusion is reached from a derivation under the stored Rule 11 text instead of the manufacturer's own class, but the class may be higher than the claimed IIa. The assessed AI Act and MDR requirements stay the same; their evidence must then cover treatment-decision use, for example risk estimation for wrong treatment decisions under MDR Annex I §3 and human oversight under AI Act Art. 14. [mdr:anx_I.sec_3; ai_act:art_14.par_1]
