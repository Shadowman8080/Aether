# Aether update policy

Confirmed by the user on 2026-09-28:

- Check for updates automatically.
- Ask before installing updates, including security updates.
- Do not restart automatically to finish an update.
- Keep development downloads private in Cloudflare R2.
- Never distribute the R2 publisher credential in an ISO, VM image, or client configuration.

## Verified implementation status

This is a recorded product decision, not an installed update service.

The dpkg and apt chain is built and shipped. `proof-chain.sh` installs, verifies and removes real signed `.deb` packages in a disposable root, and rejects unsigned, modified and database-tampered cases. Any signing key it uses is a temporary development key, not a production trust root.

The 0.3.3 desktop root contains a dpkg-written ownership database of 456 packages. It contains no pacman, Flatpak or OSTree, and no package repository is attached to it. The old synthetic database has been retired. The chain packages do not carry dependency metadata yet, so do not attach Arch or Ubuntu repositories or perform a package upgrade against this base.

R2 currently holds private installer artifacts, not a usable operating-system update repository. The publisher credential must remain on the build VM. The source tree includes a fail-closed ownership/dependency migration tool, and the updater refuses a synthetic database. The x86_64 desktop build root now carries a dpkg-recorded database of 456 repackaged components and passes the ownership audit with manifest digest `c41de58252476cca7e34bb32d88c66b1666548eab24cc84f6fd8f0686b17ace4`; the published 0.3.3 ISO was rebuilt on that root. Package upgrades remain unsupported because no repository is attached and the chain packages lack `Depends` metadata. Client read access, production signing and trust provisioning, interrupted-update recovery, and desktop notification integration remain to be implemented and tested before automatic checks can be enabled.

OS update work must preserve the current user disk and be tested on a separate image first. Build with all available CPUs. The build VM had 2.7 GiB available at the most recent inspection; verify capacity before starting another image build.
