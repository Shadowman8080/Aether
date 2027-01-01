GitHub Secure Open Source Fund — application answers (ready to paste)

Form: https://forms.office.com/r/YN3MWEKQ5m
Program page: https://github.com/open-source/github-secure-open-source-fund
Repo: https://github.com/Shadowman8080/Aether

How to use this file:
- The form has 35 questions. The answers follow the form numbering.
- Name, email, country and handle are filled from your public GitHub profile
  and commit history. Check them before you send.
- A short list of personal questions is still marked [YOU]. Answer those
  truthfully; I could not know them.
- Every project fact comes from your public repo, README and docs. Keep it that
  way: reviewers open the repo.
- Send the form yourself; I cannot submit it for you.

Still needed from you:
- [YOU-1] City and state (the form requires both).
- [YOU-2] GitHub Sponsors: are you signed up yet? (Yes / No)
- [YOU-3] Any security training or certificates you have, or "None".
- [YOU-4] Do you self-identify as an underrepresented person in tech? (optional)
- [YOU-5] Confirm funding to date is $0.
- [YOU-6] LinkedIn and X links, or "N/A".

---

## Contact and project basics (questions 1–10)

1. Email Address: donjffrs@gmail.com [from your public commits — confirm]
2. First name: Donald
3. Last name: Jeffers
4. City: Great Falls
5. State or Province: Montana
6. Country: United States
7. What is your GitHub Handle? `@Shadowman8080`
8. What is your project? Please include the functionality the project provides
   and the type of project (application or library).

   

Aether Linux is an application/operating system distribution built entirely from
pinned upstream source. Nothing is unpacked from another distribution and no
prebuilt distro is bootstrapped. The current snapshot is 0.3, for x86_64.

It is a full desktop system: KDE Plasma and Qt built from source; a graphical
installer with manual disk partitioning and optional LUKS2 encryption; a
package-manager chain built from source (dpkg 1.23.11, apt 3.3.3, PackageKit
1.4.0, Discover 6.7.4; 459 packages are dpkg-owned); and a systemd-based boot
with a UEFI Secure Boot chain (signed shim, signed GRUB, signed unified kernel
image) that uses Aether's own PK/KEK/db keys.

Aether also has its own applications: Nimbrel, an on-device AI assistant that
runs the Qwen2.5 0.5B model with no network access and no shell; Aether Repair
and Aether Restore, which check critical system files and apply safe repairs
with a local AI planner plus a rule-based safety net; Aether Security Center,
which shows what is protected, unverified and unsupported; AuraSearch and
Vector for search and app browsing; and a server edition and a signed TUF
update client in source.

The project's own code is GPL-3.0-or-later. The docs are explicit about what is
verified, what is unverified and what is not done.

9. What is the repository URL?
   https://github.com/Shadowman8080/Aether
10. What is the license for this project? GPL-3.0 (own code and assets are
    GPL-3.0-or-later; some base components, such as the Linux kernel, keep
    their own licenses — see docs/licensing.md).

## Team (questions 11–16)

11. How large is the core team? 1 — a solo maintainer.
12. Other maintainers or contributors to join you? None.
13. Are you, or others, working in open source full-time on this project? No —
    I am an independent developer and work on Aether in my spare time.
14. Are you signed up for GitHub Sponsors? [YOU-2]
15. Does your project have a Security Lead or Committee? Yes. The maintainer,
    @Shadowman8080, is the security lead. `GOVERNANCE.md` and `SECURITY.md` in
    the repo describe the role and the report handling process. [Replace both
    files in the repo with the versions from this chat before you submit.]
16. Have you or the core team participated in any security training? If so,
    please describe.

[YOU-3]. Real work you can cite (do not claim training you did not have): you
designed and built the Secure Boot chain, AppArmor and nftables defaults, LUKS2
installer integration, the signed TUF update client, and the AI containment
model (no network, no shell, fixed catalog, human confirmation, audit log).

## Security level (questions 17–18)

17. Level of general security understanding for the applying project?
    **Intermediate** (options: Beginner / Intermediate / Advanced). Reason: the
    project has a real security design (Secure Boot with its own keys, LUKS2,
    AppArmor, nftables default-deny, hardened kernel options, signed updates,
    PAM lockout) and CI security regression tests; it still lacks a written
    threat model, fuzzing, and production key custody and revocation.
18. Level of AI security understanding for the applying project?
    **Intermediate** (options: Beginner / Intermediate / Advanced). Reason: the
    project runs a local model (Qwen2.5 0.5B) with deliberate limits: no
    network, no shell, no vision, a fixed repair catalog, human confirmation
    for Pilot actions, an audit log, and a rule-based safety net when the model
    is wrong. Still missing: systematic prompt-injection testing and model
    supply-chain verification. [Choose Beginner if you feel less sure here;
    both are honest.]

## Your security plans (questions 19–23)

19. If accepted into the program, which area of security are you most
    interested in exploring further?

Supply-chain and update security (production TUF trust, key custody, rotation
and revocation, TPM), application confinement (AppArmor profiles for desktop
apps), and the safety boundaries of an on-device AI assistant that can propose
system actions.

20. What would be the external impact if this project had a security issue?
    Please describe.

Aether is a full desktop operating system that people install on a disk and use
daily. A flaw in the installer, disk partitioning or LUKS2 setup could expose
user data or destroy it. A flaw in the update client or the Secure Boot chain
could let a tampered update or boot loader run on the machine. A flaw in the
desktop applications, or in the still-unconfined parts of the desktop, could
let a local attacker reach the user's session, files or credentials. A flaw in
Nimbrel, Aether Repair or Pilot could make the AI assistant take an unsafe
action, even with no shell or network access. Because Aether builds every
package from source and publishes those build recipes, a build-system flaw could
also affect every image made from them.

21. What in your opinion would be the positive impact of security improvements
    of your project on the broader ecosystem?

The results are public and reusable: a documented from-source Secure Boot chain
with its own key hierarchy, a TUF-based signed update client, AppArmor
confinement for a KDE Plasma desktop, an installer with LUKS2 and pre-flight
checks, a containment design for an on-device AI assistant with an audit log,
and a CI regression suite for package signatures, metadata and privacy. Other
from-source distributions, small teams that build their own images, and
projects that ship local AI assistants can study and reuse the design and the
tests (GPL-3.0). Every fix also protects users of the published snapshots.

22. Has your project had any reported security issues (CVEs, other security
    vulnerabilities)? Please share.

No CVE has been filed, and no vulnerability report has been received to date.
The project has not had an external security audit. The README and
`docs/verification.md` list the known gaps and unverified areas: production
update trust is not configured, production Secure Boot key custody and
revocation are incomplete, most desktop apps are still unconfined by AppArmor,
and all testing so far ran on virtual or emulated hardware. [Change this if
you have received any report.]

23. Do you have an existing sponsorship or funding strategy?

The project has no outside funding so far. I maintain Aether in my own time and
have received $0. I am setting up GitHub Sponsors, and I am applying to this
fund to pay for a focused block of security work. [Edit if Sponsors is not set
up or if anything changed.]

## Background and admin (questions 24–35)

24. Do you self-identify as an underrepresented person in tech? Please share.
    [YOU-4]
25. Were you referred by an organization or individual? No.
26. Please enter any URLs of websites or social media accounts associated with
    your project:
    - https://github.com/Shadowman8080/Aether
    - https://shadowman8080.github.io/Aether/
    - https://aetherlinux.org
    - https://github.com/Shadowman8080/Aether/releases
27. What is your role in the project?
    Creator, sole maintainer and security lead. I built the from-source build
    system and image pipeline, the installer, the Secure Boot chain, the signed
    update client, the desktop applications (Vector, AuraSearch, greeter, power
    menu), Nimbrel, Aether Repair and Restore, and the security and update
    components. I also write the verification docs that state what is and is
    not verified.
28. How much funding have you received to date? $0 [YOU-5]
29. How will the funding help you and your project achieve better security
    outcomes?

The funding lets me spend focused time on security instead of only moving the
project forward. With it and the 3-week program I will:

1. Write a public threat model for the main attack surfaces: the installer and
   LUKS2 setup, the update client and TUF repository, the Secure Boot chain,
   AppArmor and nftables defaults, Nimbrel/Aether Repair/Pilot, and the
   build-from-source supply chain.
2. Turn on production-grade update trust: a real TUF root and role keys, offline
   key handling, a documented rotation and revocation process, and a test that
   rejects a tampered or expired repository.
3. Write and enable AppArmor profiles for the main desktop applications, with
   tests that fail when a denied access is needed, so more of the desktop is
   confined instead of unconfined.
4. Add fuzzing and negative tests for update metadata, package signature
   verification, installer pre-flight checks and the repair planner's catalog
   handling, and fix what they find.
5. Keep `SECURITY.md`, private vulnerability reporting and the CI security
   checks (CodeQL, secret scanning, Dependabot) active and fix their findings.

A finished result looks like this: a public threat model, a production TUF
trust setup with revocation tests, AppArmor profiles for the main desktop apps,
a fuzzing suite in CI, and a public report of the fixes made. [Pick 3 to 5
items you can really finish in about three weeks, and drop the rest if needed.]

30. Application Type: General Application
31. If Referred Application: N/A
32. Do you have an open source project you would like to nominate? N/A
33. If you have a personal LinkedIn profile, what is the URL? [YOU-6]
34. If you have a personal X (formerly Twitter) profile, what is the URL?
    [YOU-6]
35. Agreement box: choose "I agree" after you have checked every answer above.

---

## Strong, true points to keep

- Everything is built from pinned upstream source, with published corresponding
  source and build recipes (GPL-3.0 duties met).
- A real UEFI Secure Boot chain with its own PK/KEK/db, LUKS2, AppArmor,
  nftables default-deny and a hardened kernel.
- A signed update client with TUF in source, plus a 459-package dpkg-owned
  package chain built from source.
- An on-device AI assistant with deliberate limits (no network, no shell, fixed
  catalog, human confirmation, audit log) and a rule-based safety net.
- Unusually honest docs: verified / not verified / not done.

## Weak point to know

The fund asks for "demonstrated community traction and adoption". The repo has
1 star, 0 forks and one maintainer so far. Do not claim users or adoption you
cannot show. You can show honestly: a project active since September 2026,
several public development snapshots with large ISO and source assets, a public
website, full documentation, CI workflows, and a detailed change log.
