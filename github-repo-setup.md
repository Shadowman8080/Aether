Aether repo setup on GitHub — checklist (Shadowman8080/Aether)

Repo: https://github.com/Shadowman8080/Aether


Fix the two uploaded files first

Your uploads landed in the repo, but they need to be replaced:


GOVERNANCE.md is empty (0 bytes). Replace it with the file from this chat.
SECURITY.md contains text from a different project (Aether Linux 2.8, aetherd, SELinux, A/B updates). Replace it with the file from this chat; the new one matches Shadowman8080/Aether (0.3, Secure Boot, LUKS2, AppArmor, Nimbrel, TUF updates).

To replace a file on GitHub: open the file in the repo, click the pencil (Edit), select all, paste the new text, click Commit changes.


What the repo already has

Description, 9 topics, website link (https://shadowman8080.github.io/Aether/), README in English, CHANGELOG, CONTRIBUTING, CODE_OF_CONDUCT, LICENSE (GPL-3.0), many docs, screenshots and videos, releases (0.3.0 through 0.3.3-dev), CI workflows (regressions.yml, image-smoke.yml).


1. Turn on GitHub security features

On the repo page, click Settings:


Code security (left menu) → turn on:
Private vulnerability reporting (this is what SECURITY.md points to);
Dependabot alerts;
Secret scanning and push protection (if shown for this repo).
Rules → Rulesets → New branch ruleset for main:
block force pushes and deletion of main;
require a pull request before merging (1 approval is not possible with a solo maintainer — that is fine, just keep the PR step).
Code security → CodeQL: click Set up and choose Default.

2. Set up GitHub Sponsors

Go to https://github.com/sponsors and follow the steps. The fund pays through GitHub Sponsors, so this is required. You need a bank account or Stripe account in a supported country (the USA is supported).


3. Check the repo About box

The description and topics are already good. Optional extra topics: secure-boot, reproducible-builds, supply-chain, apparmor, tuf.


4. Fill and send the fund form

Form: https://forms.office.com/r/YN3MWEKQ5m (same form as the "Apply now" button on the fund page).


Open github-sos-fund-answers.md and fill every [BRACKET] with true answers.
Answer the Yes/No and level questions as marked.
Tick the agreement box, then Submit. Applications are open all year; one application counts for all future rounds.

Honest note on your weak point

The fund asks for "demonstrated community traction and adoption". The repo has 1 star and 0 forks so far. Do not invent users. What you can show honestly: a project active since late September 2026, several public development snapshots with large ISO and source assets, a public website, full docs, CI workflows and a detailed change log. To improve your chances before or after applying: post the project where Linux and security people read (for example r/linux, Hacker News, OSNews, DistroWatch), answer questions, fix reported issues, and let downloads grow.

