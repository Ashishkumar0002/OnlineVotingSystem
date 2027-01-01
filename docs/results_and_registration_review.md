# Scope and limitations

The candidate registration previously collected phone, birth date and Aadhaar without using them for candidate verification. This patch removes those unused inputs; nominations still require admin approval. This is not identity or legal eligibility verification. Voter birth date must be valid and not in the future. No election-wide age threshold was specified in the app documentation; a valid age policy and as-of date need explicit requirements.

The existing ballot schema links voter identity to candidate selection. A true secret ballot requires a reviewed migration and architecture: an independent single-use participation authorization and anonymized ballots with no voter identifier, avoiding correlation via logs or exact timestamps; careful threat model, migration and audit procedures. This patch does not claim anonymity and does not change existing votes.

Existing tracked database artifacts require separate owner-directed incident response (review scope, revoke or rotate affected credentials if applicable, and agree a safe removal/history, retention and disclosure plan); ignoring new local database files does not remove tracked artifacts. No real data was read, copied or modified.

No deployment or migration was performed.
