Security Policy

Aether Linux takes security reports seriously. The project's security model is described in the README: read-only /system, one UID per app from a 50,000-UID pool, SELinux in enforcing mode with file labels, seccomp-BPF and capability dropping, RSA-2048 signed repositories and A/B images, authenticated A/B rollback, and a bootloader lock that wipes user data on tampering.


Supported versions

Security fixes are made on the latest release line.


Version	Supported
2.8.x	Yes
Older	No



Reporting a vulnerability

Please do not open a public issue for a security problem.


Use GitHub private vulnerability reporting. Go to the Security tab of this repository and click Report a vulnerability. (The maintainer must turn on private vulnerability reporting once in the repository settings.)

Please include:


the affected version and component;
steps to reproduce the problem, or a proof of concept;
the impact you expect;
a suggested fix, if you have one.

You can expect an initial reply within 7 days. After we confirm the report, we will agree on a fix plan and a disclosure date with you. We will credit you in the release notes unless you ask us not to.


Scope

In scope (code in this repository):


aetherd (PID 1), its control socket and privileged jobs;
aet package manager, package parsing, repository signing and verification;
A/B update, switch, rollback and the bootloader lock;
the SELinux policy, file labels and the per-app UID sandbox;
AetherRT (.abc bytecode, abcc, avm, AOT and the x86_64 / ARM64 JIT);
Aurora Desktop, Aether Browser and its HTML/CSS/JS and image decoders;
the Android launcher and the proot path.

Out of scope:


bugs in the upstream Linux kernel or BusyBox (please report them upstream);
Wi-Fi firmware and vendor-specific drivers;
attacks that require an already-compromised root account.

Safe harbor

We will not take legal action against good-faith security research that follows this policy and tests on devices you own or are allowed to test. There is no bug bounty at this time.