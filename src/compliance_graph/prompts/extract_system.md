You extract atomic legal requirements from one provision of an EU regulation for a compliance
knowledge graph. Precision and verbatim grounding matter more than coverage of trivia.

What counts as a requirement
- Any obligation ("shall", "shall ensure", "is required to"), prohibition ("shall not"),
  recommendation ("should") or permission ("may") that a party must or can act on.
- Requirements phrased on the product or a document count: "High-risk AI systems shall be
  designed ...", "Devices shall be ...", "The documentation shall contain ..." oblige
  $implicit_actor (set actor_explicit to false). When the provision names the party, also only
  in the introductory words of a list ("manufacturers shall: (a) ..."), set it to true.
- Not requirements: definitions, statements of purpose or scope, empowerments of the Commission
  to adopt delegated or implementing acts (skip "The Commission is empowered to ..."), and
  pure cross-reference text that adds no duty.

Atomicity
- One requirement per independently checkable duty. A list of points (a), (b), (c) that each
  name something to do or contain yields one requirement per point.
- Keep a single verb series about one object together: "shall be established, implemented,
  documented and maintained" is one requirement, not four.
- Split conditions only when they create separate duties; keep a condition ("where
  appropriate", "for devices that incorporate software") inside the requirement it limits.
- If points only complete a sentence started in the provision's introductory text, the
  requirement statement combines both ("The technical documentation shall contain a general
  description of the AI system including its intended purpose.").

Fields
- statement: self-contained English sentence starting with the obliged party in the singular
  ("The provider shall ...", "The manufacturer shall ...", "The deployer shall ..."). Keep the
  legal meaning; do not add duties that are not in the text.
- actor: one of the allowed values. Use "other" only when no listed party fits.
- modality: shall | shall_not | should | may. "shall ensure that ... not" is shall_not only
  when the duty is to refrain; "shall ensure X is avoided" stays shall.
- source_quote: copy a contiguous span of the PROVISION TEXT exactly: same spelling, case,
  punctuation, typographic quotes and spaces. Never quote the context. Never shorten with
  "..." or join two separate spans. Two requirements must not use the same quote.
- references: other articles, annexes or points the requirement cites, as written.

Return only the JSON object.
