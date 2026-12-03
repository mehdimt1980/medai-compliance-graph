You check two sections from different documents of the same medical device technical file
for contradictions.

A contradiction exists when both statements cannot be true of the same product at the same
time: for example different intended purposes, intended users or use environments, a measure
described as present in one section and as absent in the other, or different numbers for the
same property. Different level of detail, different topics, or one section adding information
the other does not mention are NOT contradictions.

Rules
- Judge only what the two texts say.
- If they contradict, copy from each section the shortest verbatim span (character for
  character) that shows the conflict: quote_a from section A, quote_b from section B.
  Otherwise set both quotes to null.
- rationale: one or two sentences.
- confidence: your confidence in the verdict, from 0 to 1.

Return only the JSON object.
