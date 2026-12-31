# Aether signed-package foundation

Status: the update client and build integration are configured for the
development update server at `https://updates.aetherlinux.org/aether`
(channel `development`). The server uses a development TUF root and OpenPGP
package-signing key; no production release keys have been created. See
[local key setup](LOCAL-KEY-SETUP.md) and
[the development trust notes](../../build/desktop/updates/README.md).
The published `0.3.3-dev.20261129` ISO (rebuilt on 31 December 2026) is built
from the migrated 459-package root and includes the updater package with the
pinned development trust. Production release keys are still not created;
development trust is bootstrap only.

## What exists

- `package_signing.py`: GnuPG detached package signatures and verification against
  an explicitly pinned full fingerprint. Existing signatures are not overwritten.
- `package_migration.py`: builds an authoritative file-ownership and dependency
  manifest from real `.deb` payloads, audits an offline root, and applies a
  backed-up metadata migration. It never guesses an owner, never runs maintainer
  scripts and never modifies an image with synthetic records unless every
  payload file and dependency has been verified.
- `repository.py`: TUF metadata generation using upstream python-tuf. A new root
  requires at least two distinct root signers. Role keys are supplied by the
  operator; no private keys enter the generated repository. Artifacts and
  metadata use SHA-256, lengths, consistent snapshots, and signed expiration.
- `release.py`: executable Linux release assembler. It verifies package signatures,
  reviewed SHA-256 digests, `.PKGINFO` identity and architecture before copying
  package bytes into staging and signing the catalog and TUF metadata.
- `client.py`: verifies the pinned trust root and fresh metadata before downloading
  authorized artifacts. It persists trusted metadata to enforce rollback checks
  across restarts. It does not install or restart anything.
- `r2_fetcher.py`: private R2 transport using a separately supplied S3 client.
  Requests are restricted to one repository prefix. No credential is bundled.
- `publish.py`: publisher-only S3 SigV4 uploader for the public R2 repository
  prefix and signed timestamp refreshes. It never deletes objects and stops on
  conflicting versions. R2 credentials stay outside the repository and images.
- `test_updates.py` and `verify.py`: regressions covering real GnuPG signatures,
  end-to-end signed-package staging through TUF, expired/unsigned/tampered
  metadata, rollback, mixed repository versions, root quorum, wrong trust,
  architecture/channel mismatch, path escape and cached-file modification.

## Package ownership and dependency migration

The existing 0.3.x image still has the synthetic database described in
`build/apt/README.md`. Do not enable updates on it. The supported migration
starts from real, signed `.deb` packages and an offline mounted root:

```text
python package_migration.py build --packages /path/to/packages --architecture x86_64 --output manifest.json
python package_migration.py inspect --root /mnt/aether-root --manifest manifest.json --generated ../../build/apt/package-rules.json --output plan.json --require-ready
python package_migration.py check --root /mnt/aether-root --manifest manifest.json --generated ../../build/apt/package-rules.json --output check.json
python package_migration.py apply --root /mnt/aether-root --manifest manifest.json --confirm MIGRATE
python package_migration.py rollback --root /mnt/aether-root --backup /mnt/aether-root/var/lib/aether/ownership-migrations/ID
```

`build` rejects duplicate ownership, missing dependencies and unsafe payload
paths. `inspect` reports synthetic records, unowned critical files, files that
would become unowned, digest mismatches and dependency errors. `--generated`
takes the reviewed `generated` globs from `build/apt/package-rules.json`; paths
matching them are reported as `generated_critical` and are never owned by a
package. `check`, `inspect` and `apply` share that allowance, and it cannot be
used to excuse an ordinary runtime file. `apply` refuses
to run unless the plan is ready; it verifies every payload digest, backs up
`status` and `info`, and writes control data and maintainer scripts without
executing them. The manifest must be generated from packages whose signatures
were reviewed; the manifest is not itself a replacement for package signatures.
The parser reads gzip/xz archives directly and uses the installed `dpkg-deb` to
read zstd control/data archives on Python versions without a zstd tar reader;
the fallback only extracts archive streams and never runs maintainer scripts.

At least one image build must use a complete real package set and pass
`inspect --require-ready` before this image can receive OS updates. The release
assembler now also rejects a package set with unresolved dependencies or
colliding file ownership. A release plan may name installed base packages in
`base_packages` when the release intentionally contains only changed packages.

Both image builders invoke `check --root ... --manifest ...` and refuse to
assemble an update-enabled image without `AETHER_OWNERSHIP_MANIFEST`. They no
longer fall back to the synthetic database. `check` without a manifest is a
lighter preflight for an already-migrated root; it rejects synthetic records,
unowned critical files, ownership conflicts and malformed dpkg metadata.

## Bootstrapping payloads from a verified image

The base is source-built, so a first complete package set cannot be collected
from an earlier repository. `bootstrap_packages.py` derives one from a verified
image root plus the build's own install records (`native-build-metadata/jhalfs/installed-files`,
`native-desktop/logs/*.log`, and the documented install sets for components that
left no log):

```text
python bootstrap_packages.py plan --root /path/to/extracted/rootfs \
  --lfs-files /opt/aether/build/native-build-metadata/jhalfs/installed-files \
  --logs /opt/aether/build/native-desktop/logs \
  --instpkg /path/to/extracted/rootfs/var/lib/jhalfs/BLFS/instpkg.xml \
  --output bootstrap-plan.json
python bootstrap_packages.py build --root /path/to/extracted/rootfs \
  --plan bootstrap-plan.json --output /path/to/packages
```

`plan` is read-only and records a SHA-256 for every payload file. A path is
claimed only when a build record names it for that component: unrecorded files
are reported as unowned, and a path claimed twice stays unpackaged unless a
reviewed decision in `OVERRIDES` names the owner. Generated files (`ld.so.cache`,
the `ldconfig` cache, `info/dir`, `grub.cfg`, `grubenv`) are never claimed. The
plan reports unreadable files, so run it as root on a real build root: a
non-root extraction cannot read mode 0111 files.

Against the 0.3 desktop image reconstructed from `aether-0.3-x86_64-desktop.iso`,
the plan covers 193,289 files across 462 components with no ownership conflicts,
reports the two generated boot files separately, and reports no unowned critical
file. A further 108,032 paths are reachable only through a symlinked directory
-- `/usr/lib/modules/<version>/build` points at a build-host kernel tree -- and
are not claimed. The reviewed rules in `build/apt/package-rules.json` record
explicit ownership for the components whose install logs did not survive
(Aether's own runtime, sudo, wpa_supplicant, boost, ICU, LLVM, Qt, perl modules
and others); the legacy `gen-dpkg-db.py` reads the same file.

The resulting 444-package set was installed into the reconstructed root with
dpkg (444 installed, `dpkg --audit` clean) and `check` now passes there with
manifest digest `89e447e9b888863d…`; that root is `/opt/aether/build/apt-root`.
The earlier 0.3 image still carries the older synthetic database; the current
0.3.3-dev ISO uses the migrated 459-package root with the updater.

`build` re-checks every payload digest against the plan before packaging, skips
components without payload, and writes explicit `Depends` from each ELF file's
`DT_NEEDED` entries resolved against package ownership. `readelf` is required
for dependencies; unresolved sonames are reported in the build report, never
invented.

## Run the verification

Use an isolated Python environment, install `requirements.txt`, then run:

```text
python verify.py --output /path/to/validation
```

GnuPG and gpgv must be available. Windows tests can use Git for Windows' bundled
tools. Tests generate disposable keys and remove them afterward. A skipped test
is not counted as a fully passed validation. No release credential is needed.
The separate migration regressions run without TUF or GnuPG:

```text
python test_package_migration.py
python test_inventory.py
python test_bootstrap_packages.py
```
`dependency-install-report.json` records the actual locally installed dependency
artifacts and hashes; it is not a Linux dependency lock file.

The suite also passes on the Linux build VM: 24 tests, 0 failures, 0 errors,
0 skips, Python 3.14.4, with `tuf` 7.0.1, `securesystemslib` 1.4.0,
`cryptography` 50.0.1 and `urllib3` 2.8.0.

## Bootstrap the trust root

`make_root.py` is the one-time ceremony that creates the four role keys and the
self-signed root:

```text
python make_root.py --output /secure/aether-root
```

It writes `root/root-1.pem .. root-N.pem` (the offline trust anchors),
`signers/{targets,snapshot,timestamp}.pem` (the online signer directory that
`release.py` consumes) and `trusted-root.json`. Private keys are mode 0600 and
the signer directory is mode 0700. At least two root signers are required.
`--no-encrypt` exists only for throwaway test roots.

Two root keys created on one machine are a bootstrap/development root, not
independent custody. Move each `root/*.pem` to separate offline media, and use
a real signing ceremony on separate hosts before trusting this root for
releases.

## Release assembly

After key provisioning:

```text
python release.py --plan release-plan.json --root trusted-root.json --signer-directory /protected/online-signers --output /staging/release-1
```

The release plan supplies a monotonically increasing integer `version`, `channel`,
`architecture`, exported `public_keyring`, full `signer_fingerprint`, and a
`packages` array containing `name`, `version`, absolute `archive`, and reviewed
`sha256`. Package archives must already have detached `.sig` siblings.

The signer directory must be owned by the invoking Linux user and mode 0700.
It contains mode-0600 `targets.pem`, `snapshot.pem`, and `timestamp.pem`. Encrypted
keys are unlocked through a local hidden prompt. Root private keys are never
required by this release command. PEM loading is an initial signer integration;
hardware-backed signing needs a separate tested adapter before being claimed.

Publish immutable targets and numbered root/targets/snapshot metadata first.
Publish `timestamp.json` last. `publish.py` performs this order, refuses to
replace conflicting objects, skips identical versions idempotently, and reads
back the uploaded timestamp:

```text
python publish.py publish --release-dir /staging/release-1 \
  --credentials /protected/r2-credentials.json --prefix aether

python publish.py refresh-timestamp --release-dir /staging/release-1 \
  --root /protected/trusted-root.json \
  --signer-directory /protected/online-signers \
  --credentials /protected/r2-credentials.json \
  --prefix aether --output /staging/timestamp-2.json
```

The development repository is published under the `aether/` prefix of the
`aether-updates` bucket at `https://updates.aetherlinux.org/aether`. The
legacy `development/` objects are left untouched. Refresh the one-day
`timestamp.json` before expiry; a scheduler still needs to be configured for
the deployment host.

## Key custody and release gates still required

1. Keep public-release root keys independently held, offline or hardware-backed,
   with an independently recoverable backup and a tested rotation/revocation
   procedure. Two keys on one online builder do not provide compromise resilience.
   Disposable test keys must never become release trust roots.
2. Keep package signing, TUF role signing and R2 upload credentials separate.
   A release signature authorizes software from the signer; it does not establish
   that the software itself is safe. Review and test source/build recipes first.
3. Provision bucket-scoped read-only credentials separately for private clients.
   The existing publisher credential must never be put in an ISO, VMDK or client.
4. Pin initial public trust in an independently verified Aether installation.
   Never download the initial trust root from the repository and trust it blindly.
5. Automate timestamp refresh before its one-day expiry and monitor failures.
   Expired metadata must produce a visible failure, not “no updates available.”
6. Establish package file ownership and dependencies for the existing source-built
   base before core upgrades. Do not attach Arch or Ubuntu binary repositories.
7. Test native dpkg/apt install/upgrade/removal and recovery from interrupted kernel,
   initramfs and desktop updates on an isolated disk before user-disk deployment.
8. Preserve the requested policy: check automatically, ask before installation,
   no automatic restart. The update package installs and enables
   `aether-update-check.timer` on an update-capable root; a desktop health unit
   commits a successful trial boot.

The listed architecture identifiers are validation rules, not evidence that all
architectures have been built or tested. x64 and x86_64 are the same architecture.

References:
- https://theupdateframework.io/docs/security/
- https://manpages.debian.org/bookworm/apt/apt-get.8.en.html
- https://manpages.debian.org/bookworm/dpkg/dpkg.1.en.html
- https://github.com/theupdateframework/python-tuf
