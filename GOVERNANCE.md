Governance

This document describes who makes decisions for Aether Linux and how.


Maintainer

Maintainer and security lead: @Shadowman8080

The maintainer reviews changes, cuts releases and is the final decision maker for the project. The maintainer is also the security lead: they receive and handle vulnerability reports as described in SECURITY.md.


Contributing

Anyone can report bugs, open issues, propose ideas and send pull requests. See CONTRIBUTING.md for what is accepted and how to build and test. Security problems must follow SECURITY.md and must not be posted as public issues.


Contributions are accepted under GPL-3.0-or-later, matching this repository. Code linked against GPL-2.0-only libraries is not accepted. See docs/licensing.md.


How decisions are made

Everyday changes: open an issue or pull request, discuss it there, and the maintainer merges it when it is correct, tested and fits the project.
Larger changes (new subsystems, build or security model changes, new defaults): open an issue first and wait for the maintainer to agree before writing a large amount of code.
Changes that weaken an honest limitation or a security default are not accepted. The project's rule is: state what is verified, what is unverified and what is not done.
Security fixes are handled privately with the reporter, then released and noted in the change log and release notes.
If there is no clear agreement, the maintainer decides and records the reason in the issue or pull request.

Becoming a maintainer

Contributors who send good, lasting work and show good judgement can be invited to become a co-maintainer. A new maintainer can merge changes and help with releases. The current maintainer makes the invitation and records it in this document.


Releases

Aether uses 0.3.x development snapshot versions (for example 0.3.3-dev). These are development snapshots, not a distribution release.
Release notes state what was verified, what was not verified and what is not done.
Published source archives meet the GPL-3.0 corresponding-source requirement.
Secure Boot private keys stay outside the repository and outside every image.

Code of conduct

All participation follows CODE_OF_CONDUCT.md in this repository. It applies to issues, pull requests and every community space.


Funding

Any funds or sponsorship received for the project are used for security and maintenance work on Aether Linux.


Changes to this document

Changes are made by pull request or commit by the maintainer and explained in the commit message.
