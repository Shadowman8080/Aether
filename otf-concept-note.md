OTF Internet Freedom Fund — draft concept note (Shadowman8080/Aether)

Form: https://apply.opentech.fund/internet-freedom-fund-concept-note/ Guide: https://docs.opentech.fund/otf-application-guidebook/appendix-i-concept-note-guide Rolling deadline. Reviewed at the start of the month after you submit.


Notes before you paste:

OTF pays for work that helps people who face censorship, surveillance or digital repression. A general desktop OS is not enough by itself. Only go ahead if that goal is real for your project and your users.
OTF pays by contract, after you deliver agreed results. It is not a lump sum.
It wants a specific user group, not "everyone".
No OTF rule bans AI help with the form. Still, check each question and change anything that is not true. Fill in every [BRACKET].
Amounts: OTF accepts $10,000 to $900,000. Most awards are $50,000 to $200,000 for 6 to 12 months. As a solo developer, ask for what you can really deliver. A smaller, clear request is better.


Project Title

Aether Linux: a verifiable, from-source desktop with a private on-device AI assistant


Describe your project in 1-3 sentences.

We will harden Aether Linux, an independent Linux distribution built entirely from pinned upstream source, so that users who handle sensitive information can verify the system they run: signed Secure Boot from shim to kernel, a signed update chain with real production trust and revocation, encrypted disks, and a local AI assistant that never sends data to a network. The main work is production update and key trust, a threat model, AppArmor confinement for the desktop, and reproducible build verification.


What problem will your project address?

[NEED YOUR FACTS HERE. Do not claim users or incidents you cannot show.]


Mainstream desktop systems are hard to verify: they mix large binary components from many sources, and users cannot easily check that the software they run matches public source. Cloud AI assistants send user data to remote servers, which can be watched or blocked. Aether addresses this on the technical level: (1) every package in the base system is compiled from pinned upstream source, with published build recipes and corresponding source; (2) a UEFI Secure Boot chain (signed shim, signed GRUB, signed unified kernel image) with Aether's own keys; (3) LUKS2 disk encryption, AppArmor, nftables default-deny and a hardened kernel; (4) an on-device AI assistant (Nimbrel, Qwen2.5 0.5B) with no network access, no shell and no vision, plus Aether Repair with a fixed repair catalog and a rule-based safety net; (5) a signed update client backed by a TUF repository.


The change we want: a user can install a build, verify its hash and signature, and know that the system they run is the system built from the public source.


If this project is funded, what form will it take?

Technology development. [Pick this category on the form.]


Give a brief overview of the activities in this project.

[Choose the work you can finish in the period. Cut or add items to match the budget.]


Production update trust: a real TUF root and role keys, offline key handling, a documented rotation and revocation process, and tests that reject tampered or expired repositories.
Secure Boot production readiness: key custody, rotation and revocation workflow, TPM enrollment where feasible, and physical hardware test instructions.
Threat model and AppArmor confinement: document the main attack surfaces and confine the main desktop applications with tested profiles.
Reproducible builds: make the build recipes reproducible, publish the steps, and add a CI check that fails on any difference.
Testing and disclosure: fuzz the update client, package verification and installer pre-flight checks; publish a vulnerability disclosure process.
User documentation in English (and [OTHER LANGUAGE]) for at-risk users: how to verify a build, how to check the security settings, how to update safely.

Are there similar projects that exist already? How is your project different or complementary?

Other projects cover parts of this: Debian and Fedora (wide reach, large dependency trees, binary packages from archives); Qubes OS (strong compartmentalisation, heavy hardware needs); Tails (live, anonymous use, not a daily desktop); postmarketOS (Linux on phones). For local AI, most assistants are cloud services.


Aether is different in that every base package is built from pinned upstream source by its own recipes, the Secure Boot chain uses its own key hierarchy, and the on-device AI assistant is designed with no network and no shell. It is complementary: it does not aim to replace existing distributions, and its build recipes, Secure Boot setup and AI containment design can be studied and reused.


How long do you estimate activities will take?

[PICK ONE, e.g. 6 months]


How much funding do you estimate you will need? (USD)

[PICK A NUMBER. Base it on your own rate and hours. Do not copy without checking.]


Who would benefit from this project?

[THIS ANSWER MUST BE SPECIFIC. "Everyone" is not accepted. Fill in what you can show. OTF prefers real, narrow impact to broad claims.]


Journalists, researchers, activists and students who handle sensitive sources or data on a laptop and want a desktop they can verify and use encrypted.
Users who want a local AI assistant because they cannot or will not send their questions to a cloud service.
Technicians and community groups who can rebuild, check and install the system for people at risk.

Where are your intended users, or audiences located?

[EDIT to match the truth, e.g. the United States and English-speaking users first, then other regions.]


What is your name?

[YOUR NAME OR PSEUDONYM. A pseudonym is allowed.]


What email address should we use to contact you?

Donjffrs@gmail.com


Why are you, and your team members, the right people to work on this project?

[ANSWER YOURSELF, honestly. Facts you can use: you are the creator and sole maintainer of Aether Linux. You built the from-source build system and image pipeline, the installer with LUKS2 and manual partitioning, the Secure Boot chain with Aether's own PK/KEK/db keys, the signed TUF update client, the desktop applications, Nimbrel, Aether Repair and Restore, and the security components. Add your background and prior projects.]


What is your proposed start date for this project?

As soon as posible



Honest fit check before you submit

OTF's test: does this help people facing censorship or surveillance? If your real goal is general OS development, OTF reviewers will see that and decline. The GitHub fund is the better match for plain security work.
Do not ask both funds for the same work. GitHub's $10,000 is for security training and a few weeks of security work. OTF is for the longer internet-freedom program.
OTF is paid by US government funds, as a contract. Expect legal and financial review if you pass.
A concept note is short. You can send it now and write the full proposal only if invited. You get a reply by email.