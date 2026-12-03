# Gap report: Doku-Assistent

> Research prototype, not legal or regulatory advice and not a substitute for a notified body or regulatory expert. The technical file is synthetic. Every finding below is machine-proposed (status *proposed*) until a person reviews it.

Assessment `ASM-DA-001`: Which AI Act and MDR requirements must the Doku-Assistent technical file evidence for the assessed topics, and where is evidence missing, outdated or contradictory?

**Assumptions**

- A1: The intended purpose is the one stated in DA-IP-001 §2: documentation support with ICD-10-GM code proposals, not a basis for diagnostic or therapeutic decisions.
- A2: The manufacturer's classification of the software as a medical device of class IIa (DA-IP-001 §5) is taken as given and not derived here. (ASM-DA-002 derives the class under MDR Rule 11 for the intended purpose described in the IFU.)
- A3: Following A2, the device's conformity assessment under the MDR involves a notified body. This is an assumption, not verified against ingested provisions.

**Conclusion (conditional on the assumptions):** If assumptions A1-A3 hold, Doku-Assistent is assessed as a high-risk AI system under AI Act Art. 6(1), and the requirements of the assessed provisions below apply to its provider (AI Act) and manufacturer (MDR). This is a reasoned assessment for a research prototype, not a legal determination.

Evidence and contradictions judged by: contradiction: claude-code-agent:claude-opus-5-5, evidence: claude-code-agent:claude-opus-5-5, overlap: claude-code-agent:claude-opus-5-5.

## Summary

| Regulation | Requirements | Gap | Outdated | Partial | Covered | Not assessed | Not applicable |
|---|---:|---:|---:|---:|---:|---:|---:|
| AI Act | 43 | 8 | 3 | 8 | 21 | 0 | 3 |
| MDR | 22 | 1 | 2 | 6 | 13 | 0 | 0 |
| **All** | 65 | 9 | 5 | 14 | 34 | 0 | 3 |

Applicability: The gap analysis checks obligations of the product's provider (AI Act) and manufacturer (MDR). Duties of other parties (Commission, notified bodies, Member States) and permissions ('may') cannot be missing from a technical file; they are reported as not applicable.

Contradictions between current documents: **1**.

## Contradictions

- **DA-IFU-001 v1.0 §2** vs **DA-IP-001 v1.0 §2** (proposed): The instructions for use present diagnosis suggestions as input for treatment decisions, while the intended purpose states the software provides no diagnoses and is not a basis for diagnostic or therapeutic decisions.
  - A: “so that the treating physician can use these suggestions when deciding on the further treatment of the patient”
  - B: “is not intended to be used as a basis for diagnostic or therapeutic decisions”

## Gaps: no evidence in any document version (9)

| Provision | Requirement |
|---|---|
| AI Act Art. 10(2)(f) | The provider shall ensure that the data governance and management practices concern examination in view of possible biases that are likely to affect the health… |
| AI Act Art. 10(2)(g) | The provider shall ensure that the data governance and management practices concern appropriate measures to detect, prevent and mitigate possible biases identi… |
| AI Act Art. 11(1) | The provider that is an SME, including a start-up, or an SMC and opts to provide the information required in Annex IV in a simplified manner shall use the simp… |
| AI Act Art. 12(1) | The provider shall ensure that high-risk AI systems technically allow for the automatic recording of events (logs) over the lifetime of the system. |
| AI Act Art. 12(2)(a) | The provider shall ensure that the logging capabilities of a high-risk AI system enable the recording of events relevant for identifying situations that may re… |
| AI Act Art. 12(2)(b) | The provider shall ensure that the logging capabilities of a high-risk AI system enable the recording of events relevant for facilitating the post-market monit… |
| AI Act Art. 12(2)(c) | The provider shall ensure that the logging capabilities of a high-risk AI system enable the recording of events relevant for monitoring the operation of high-r… |
| AI Act Art. 14(4)(e) | The provider shall provide the high-risk AI system to the deployer in such a way that natural persons assigned human oversight are enabled to intervene in its … |
| MDR Annex I §17.4 | The manufacturer shall set out minimum requirements concerning hardware, IT networks characteristics and IT security measures, including protection against una… |

## Outdated: evidence only in superseded document versions or about replaced model/dataset versions (5)

| Provision | Requirement | Evidence |
|---|---|---|
| AI Act Art. 9(2)(c) | The provider shall include in the risk management system the evaluation of other risks possibly arising, based on the analysis of data gathered from the post-m… | DA-RMF-001 v1.0 §6 (full, superseded by DA-RMF-001@1.1) |
| AI Act Art. 10(2)(b) | The provider shall ensure that the data governance and management practices concern data collection processes and the origin of data, and in the case of person… | DA-DG-001 v1.0 §2 (full, stale: describes dataset synthetic-encounters v1.0 (superseded 2026-11-15 by v2.0)) |
| AI Act Art. 10(2)(e) | The provider shall ensure that the data governance and management practices concern an assessment of the availability, quantity and suitability of the data set… | DA-DG-001 v1.0 §5 (full, stale: describes dataset synthetic-encounters v1.0 (superseded 2026-11-15 by v2.0)) |
| MDR Annex I §3(e) | The manufacturer shall, in carrying out risk management, evaluate the impact of information from the production phase and, in particular, from the post-market … | DA-RMF-001 v1.0 §6 (full, superseded by DA-RMF-001@1.1) |
| MDR Annex I §3(f) | The manufacturer shall, based on the evaluation of the impact of the information referred to in point (e), if necessary amend control measures in line with the… | DA-RMF-001 v1.0 §6 (full, superseded by DA-RMF-001@1.1) |

## Partially evidenced (14)

| Provision | Requirement | Evidence |
|---|---|---|
| AI Act Art. 9(5) | The provider shall, with a view to eliminating or reducing risks related to the use of the high-risk AI system, give due consideration to the technical knowled… | DA-IP-001 v1.0 §3 (partial) |
| AI Act Art. 10(2) | The provider shall subject training, validation and testing data sets to data governance and management practices appropriate for the intended purpose of the h… | DA-DG-001 v1.0 §1 (partial) |
| AI Act Art. 11(1) | The provider shall draw up the technical documentation in such a way as to demonstrate that the high-risk AI system complies with the requirements of this Sect… | DA-TD-001 v1.0 §3 (partial) |
| AI Act Art. 13(1) | The provider shall ensure an appropriate type and degree of transparency with a view to achieving compliance with the relevant obligations of the provider and … | DA-HO-001 v1.0 §2 (partial) |
| AI Act Art. 14(4)(d) | The provider shall provide the high-risk AI system to the deployer in such a way that natural persons assigned human oversight are enabled to decide, in any pa… | DA-HO-001 v1.0 §1 (partial) |
| AI Act Art. 15(1) | The provider shall design and develop high-risk AI systems so that they achieve an appropriate level of accuracy, robustness and cybersecurity and perform cons… | DA-ARC-001 v1.0 §4 (partial); DA-ARC-001 v1.0 §3 (partial) |
| AI Act Art. 15(5) | The provider shall ensure that the technical solutions aiming to ensure the cybersecurity of high-risk AI systems are appropriate to the relevant circumstances… | DA-ARC-001 v1.0 §4 (partial) |
| AI Act Art. 15(5) | The provider shall ensure that the technical solutions to address AI-specific vulnerabilities include, where appropriate, measures to prevent, detect, respond … | DA-ARC-001 v1.0 §4 (partial); DA-SDP-001 v1.0 §3 (partial) |
| MDR Annex I §1 | The manufacturer shall design and manufacture devices in such a way that, during normal conditions of use, they are suitable for their intended purpose. | DA-DG-001 v1.0 §1 (partial) |
| MDR Annex I §1 | The manufacturer shall ensure that devices are safe and effective. | DA-ARC-001 v1.0 §3 (partial); DA-RMF-001 v1.1 §5 (partial) |
| MDR Annex I §1 | The manufacturer shall ensure that devices do not compromise the clinical condition or the safety of patients, or the safety and health of users or, where appl… | DA-RMF-001 v1.1 §5 (partial) |
| MDR Annex I §4 | The manufacturer shall ensure that risk control measures adopted for the design and manufacture of the devices conform to safety principles, taking account of … | DA-RMF-001 v1.1 §5 (partial) |
| MDR Annex I §4 | The manufacturer shall manage risks so that the residual risk associated with each hazard as well as the overall residual risk is judged acceptable. | DA-RMF-001 v1.1 §5 (partial) |
| MDR Annex I §17.2 | The manufacturer shall develop and manufacture the software of devices that incorporate software, or software that is a device in itself, in accordance with th… | DA-SDP-001 v1.0 §3 (partial); DA-SDP-001 v1.0 §2 (partial); DA-RMF-001 v1.1 §1 (partial); DA-SDP-001 v1.0 §1 (partial) |

## Covered (34)

| Provision | Requirement | Evidence |
|---|---|---|
| AI Act Art. 9(1) | The provider shall establish, implement, document and maintain a risk management system in relation to high-risk AI systems. | DA-RMF-001 v1.1 §1 (full); DA-RMF-001 v1.1 §2 (partial) |
| AI Act Art. 9(2) | The provider shall plan and run the risk management system as a continuous iterative process throughout the entire lifecycle of the high-risk AI system, with r… | DA-RMF-001 v1.1 §2 (partial); DA-RMF-001 v1.1 §1 (full); DA-SDP-001 v1.0 §2 (partial) |
| AI Act Art. 9(2)(a) | The provider shall include in the risk management system the identification and analysis of the known and reasonably foreseeable risks the high-risk AI system … | DA-RMF-001 v1.1 §3 (full) |
| AI Act Art. 9(2)(b) | The provider shall include in the risk management system the estimation and evaluation of the risks that may emerge when the high-risk AI system is used in acc… | DA-RMF-001 v1.1 §4 (full) |
| AI Act Art. 9(2)(d) | The provider shall include in the risk management system the adoption of appropriate and targeted risk management measures designed to address the risks identi… | DA-RMF-001 v1.1 §5 (full) |
| AI Act Art. 9(5) | The provider shall ensure that the risk management measures are such that the relevant residual risk associated with each hazard, as well as the overall residu… | DA-RMF-001 v1.1 §5 (full) |
| AI Act Art. 9(5)(a) | The provider shall ensure, in identifying the most appropriate risk management measures, the elimination or reduction of risks identified and evaluated pursuan… | DA-RMF-001 v1.1 §5 (full) |
| AI Act Art. 9(5)(b) | The provider shall ensure, where appropriate, the implementation of adequate mitigation and control measures addressing risks that cannot be eliminated. | DA-RMF-001 v1.1 §5 (full) |
| AI Act Art. 9(5)(c) | The provider shall ensure the provision of information required pursuant to Article 13 and, where appropriate, training to deployers. | DA-HO-001 v1.0 §3 (partial); DA-RMF-001 v1.1 §5 (full); DA-HO-001 v1.0 §2 (partial) |
| AI Act Art. 10(2)(a) | The provider shall ensure that the data governance and management practices concern the relevant design choices. | DA-DG-001 v1.0 §1 (full) |
| AI Act Art. 10(2)(c) | The provider shall ensure that the data governance and management practices concern relevant data-preparation processing operations, such as annotation, labell… | DA-DG-001 v1.0 §3 (full) |
| AI Act Art. 10(2)(d) | The provider shall ensure that the data governance and management practices concern the formulation of assumptions, in particular with respect to the informati… | DA-DG-001 v1.0 §4 (full) |
| AI Act Art. 10(2)(h) | The provider shall ensure that the data governance and management practices concern the identification of relevant data gaps or shortcomings that prevent compl… | DA-DG-001 v1.0 §6 (full) |
| AI Act Art. 11(1) | The provider shall draw up the technical documentation of a high-risk AI system before that system is placed on the market or put into service and shall keep i… | DA-TD-001 v1.0 §1 (full) |
| AI Act Art. 11(1) | The provider shall ensure that the technical documentation contains, at a minimum, the elements set out in Annex IV. | DA-TD-001 v1.0 §2 (full) |
| AI Act Art. 13(1) | The provider shall design and develop high-risk AI systems in such a way that their operation is sufficiently transparent to enable deployers to interpret the … | DA-HO-001 v1.0 §2 (partial); DA-HO-001 v1.0 §4 (full) |
| AI Act Art. 14(1) | The provider shall design and develop high-risk AI systems, including with appropriate human-machine interface tools, so that they can be effectively overseen … | DA-HO-001 v1.0 §1 (full); DA-HO-001 v1.0 §2 (partial); DA-RMF-001 v1.1 §5 (partial) |
| AI Act Art. 14(4)(a) | The provider shall provide the high-risk AI system to the deployer in such a way that natural persons assigned human oversight are enabled, as appropriate and … | DA-HO-001 v1.0 §2 (full) |
| AI Act Art. 14(4)(b) | The provider shall provide the high-risk AI system to the deployer in such a way that natural persons assigned human oversight are enabled to remain aware of t… | DA-HO-001 v1.0 §3 (full) |
| AI Act Art. 14(4)(c) | The provider shall provide the high-risk AI system to the deployer in such a way that natural persons assigned human oversight are enabled to correctly interpr… | DA-HO-001 v1.0 §4 (full); DA-HO-001 v1.0 §1 (partial) |
| AI Act Art. 15(5) | The provider shall ensure that high-risk AI systems are resilient against attempts by unauthorised third parties to alter their use, outputs or performance by … | DA-ARC-001 v1.0 §4 (full); DA-SDP-001 v1.0 §3 (partial) |
| MDR Annex I §1 | The manufacturer shall ensure that devices achieve the performance intended by the manufacturer. | DA-ARC-001 v1.0 §3 (full) |
| MDR Annex I §3 | The manufacturer shall establish, implement, document and maintain a risk management system. | DA-RMF-001 v1.1 §1 (full) |
| MDR Annex I §3 | The manufacturer shall carry out risk management as a continuous iterative process throughout the entire lifecycle of a device, with regular systematic updatin… | DA-RMF-001 v1.1 §1 (full) |
| MDR Annex I §3(a) | The manufacturer shall, in carrying out risk management, establish and document a risk management plan for each device. | DA-RMF-001 v1.1 §2 (full) |
| MDR Annex I §3(b) | The manufacturer shall, in carrying out risk management, identify and analyse the known and foreseeable hazards associated with each device. | DA-RMF-001 v1.1 §3 (full) |
| MDR Annex I §3(c) | The manufacturer shall, in carrying out risk management, estimate and evaluate the risks associated with, and occurring during, the intended use and during rea… | DA-RMF-001 v1.1 §4 (full) |
| MDR Annex I §3(d) | The manufacturer shall, in carrying out risk management, eliminate or control the risks referred to in point (c) in accordance with the requirements of Section… | DA-RMF-001 v1.1 §5 (full) |
| MDR Annex I §4(a) | The manufacturer shall, as the first priority in selecting the most appropriate solutions, eliminate or reduce risks as far as possible through safe design and… | DA-RMF-001 v1.1 §5 (full) |
| MDR Annex I §4(b) | The manufacturer shall, as the second priority, where appropriate take adequate protection measures, including alarms if necessary, in relation to risks that c… | DA-RMF-001 v1.1 §5 (full) |
| MDR Annex I §4(c) | The manufacturer shall, as the third priority, provide information for safety (warnings/precautions/contra-indications) and, where appropriate, training to use… | DA-HO-001 v1.0 §2 (partial); DA-RMF-001 v1.1 §5 (partial); DA-HO-001 v1.0 §3 (partial); DA-IFU-001 v1.0 §5 (full); DA-IP-001 v1.0 §3 (partial) |
| MDR Annex I §4 | The manufacturer shall inform users of any residual risks. | DA-IFU-001 v1.0 §5 (full); DA-HO-001 v1.0 §2 (partial) |
| MDR Annex I §17.1 | The manufacturer shall design devices that incorporate electronic programmable systems, including software, or software that are devices in themselves, to ensu… | DA-ARC-001 v1.0 §2 (full) |
| MDR Annex I §17.1 | The manufacturer shall adopt appropriate means to eliminate or reduce as far as possible consequent risks or impairment of performance in the event of a single… | DA-ARC-001 v1.0 §2 (full) |

## Not applicable (other party's duty or a permission) (3)

| Provision | Requirement |
|---|---|
| AI Act Art. 11(1) | The provider that is an SME, including a start-up, or an SMC may provide the elements of the technical documentation specified in Annex IV in a simplified mann… |
| AI Act Art. 11(1) | The Commission shall establish a simplified technical documentation form targeted at the needs of SMEs, including start-ups, and SMCs. |
| AI Act Art. 11(1) | The notified body shall accept the simplified technical documentation form for the purposes of the conformity assessment. |
