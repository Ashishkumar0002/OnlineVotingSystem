# Demo election eligibility: 18 on election start date

The owner approved the demonstration rule: voters must be aged 18 or older on the election's start date. For February 29 birthdays, this demo uses March 1 as the anniversary in nonleap years. This is a demo policy, not a claim of legal compliance.

The existing application has a single-election schema and no election entity or existing start-date setting. Configure the authoritative start date once via the environment variable ELECTION_START_DATE (strict ISO YYYY-MM-DD) before using voter registration or voting. There is intentionally no default date or separate age/policy JSON to fill in. For synthetic testing only, e.g. ELECTION_START_DATE=2026-01-01. Do not use that example for an actual election. Missing/invalid configuration blocks voter signup, OTP access and new ballot casting, but does not modify historical records/results.

The age check is enforced on voter signup, voting flow creation, OTP access and ballot submission. Registration still rejects invalid or future DOBs. The stored birth date must remain unchanged during the atomic voter claim. A changed configured start date invalidates old voting sessions. An 18th birthday on the configured start date is eligible; a birthday the next day is not.

Changing the configured date does not create a new election, reset participation, alter prior votes or permit already-voted users to vote again. A separate new contest would require an independently reviewed architecture and data isolation. No schema change, data migration, deployment or actual election configuration is included. An authorized operator must provide the real demo start date before use.
