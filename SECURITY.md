Security Policy

Aether Linux takes security reports seriously. Aether is a development snapshot
(0.3 line). It is not audited, not certified, and it is honest about what is
still unverified.

Aether's security work includes: a kernel built with nftables, AppArmor, Yama,
Landlock and hardened memory options; nftables default-deny networking; a UEFI
Secure Boot chain (signed shim, signed GRUB, signed unified kernel image)
with Aether's own PK/KEK/db; optional LUKS2 root encryption; a signed update
client backed by a TUF repository; PAM lockout; and an on-device AI assistant
(Nimbrel) with no network access, no shell and a fixed catalog for repair
actions.

## Supported versions

Security fixes go to the latest development snapshot on `main` and the latest
published 0.3.x snapshot.

| Version | Supported |
|---|---|
| 0.3.x development snapshots | Yes |
| Older snapshots | No |

## Reporting a vulnerability

Please do **not** open a public issue for a security problem.

- Use GitHub private vulnerability reporting: open the **Security** tab of this
  repository and click **Report a vulnerability**. (The maintainer must turn on
  private vulnerability reporting once in the repository settings.)

Please include:

- the affected component and snapshot or release tag;
- steps to reproduce the problem, or a proof of concept;
- the impact you expect;
- a suggested fix, if you have one.

You can expect an initial reply within 7 days. After we confirm the report, we
will agree on a fix plan and a disclosure date with you. We will credit you in
the release notes or change log unless you ask us not to.

## Scope

In scope (Aether's own code, build recipes, configuration and patches in this
repository):

- the installer (partitioning, LUKS2 setup, user creation, first-boot steps);
- the signed update client and TUF repository handling in `src/updates/`;
- Secure Boot chain setup and Aether key enrollment;
- AppArmor profiles, nftables rules, PAM settings and backup credential
  handling in `src/security/`;
- Nimbrel, the on-device AI client, gateway and engine wiring, and the Aether
  Repair planner and safety net in `src/nimbrel/` and `src/repair/`;
- Pilot and Beam in `src/pilot/` and `src/beam/`;
- Aether desktop applications in `src/desktop/` (Vector, AuraSearch, greeter,
  power menu, Settings integration);
- the server edition catalog and installer in `src/server/`;
- build scripts and Aether-authored patches that affect the security of the
  built image.

Out of scope (report upstream instead):

- bugs in upstream projects (Linux kernel, systemd, KDE Plasma, Qt, dpkg, apt,
  PackageKit, Discover, GRUB, shim and others) that are not caused by an Aether
  patch or configuration;
- firmware, hardware drivers and microcode;
- attacks that require an already-compromised root account;
- findings that only apply to a development update repository with bootstrap
  trust, unless they also affect production trust once configured.

## Known limits

These are already documented in the README and `docs/verification.md`, and are
not new reports by themselves: production update trust is not configured,
production Secure Boot key custody, rotation and revocation are not complete,
TPM attestation is not implemented, most desktop applications are still
unconfined by AppArmor, `/boot` is not encrypted, and every test so far ran on
virtual or emulated hardware.

## Safe harbor

We will not take legal action against good-faith security research that follows
this policy and tests on devices you own or are allowed to test. There is no bug
bounty at this time.
