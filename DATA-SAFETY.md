# Data safety for development

This repository is intended for demonstration and training. Use only fabricated, non-identifying data in examples, tests, and screenshots. Never commit real personal information, identity documents, database records, or credentials.

- Keep API keys and passwords in private local configuration or deployment secrets, not in source or example files.
- Review staged filenames and changes before committing. Do not force-add ignored local runtime artifacts.
- Generate test records locally using artificial fixtures. Keep local databases and runtime uploads outside version control.

If real data or a live credential is accidentally committed, stop sharing the affected material and follow the repository owner's approved remediation procedure. Ignoring a file does not remove it from existing commits.
