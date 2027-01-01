# Aether update policy

Confirmed by the user on 2026-09-28:

- Check for updates automatically.
- Ask before installing updates, including security updates.
- Do not restart automatically to finish an update.
- Keep development downloads private in Cloudflare R2.
- Never distribute the R2 publisher credential in an ISO, VM image, or client configuration.

## Current implementation status

The policy above is recorded and enforced by the client. The development update
service is configured for `https://updates.aetherlinux.org/aether` on the
`aether-updates` R2 bucket, under the `aether/` prefix. Existing objects under
the legacy `development/` prefix are left untouched. The development TUF root
and OpenPGP package-signing key are bootstrap trust only; their private keys
are kept outside the repository and images, and no production release keys
have been created.

The `apt-root` build root has the dpkg/apt chain, Plasma Discover, Aether
Repair/Restore, open-vm-tools desktop integration, and the `aether-updates`
package (`0.3.3-2aether1`). Its 459-package database passes the package
ownership gate with manifest digest
`ce0433c94d321116d7515f7aba8f6da78138fe1581097374f70c5d5045831435` and no
unowned critical files. `aether-update` verifies the pinned trust files and
the signed HTTPS repository; it checks automatically on a timer, asks before
installing, installs into a separate system copy, and never restarts
automatically. The update package installs the timer and the desktop health
service that commits a successful trial boot.

The published `0.3.3-dev.20261129` ISO (rebuilt on 1 January 2027 from the
31 December package root) is built from `apt-root` and reassembled with the
image's GRUB modules. It includes
the package manager, the 459-package database, the updater package and pinned
development trust, Aether Repair/Restore and open-vm-tools userspace. It can
check the development repository at `https://updates.aetherlinux.org/aether`.
The TUF root and OpenPGP key remain development bootstrap trust only; no
production release keys exist, so production OS update trust is not configured.
The one-day timestamp must be refreshed manually before expiry; no scheduler is
installed on the build host.

The 456 base packages still carry no dependency metadata, and no apt repository
is attached. Do not attach Arch or Ubuntu binary repositories or perform an
unplanned package upgrade against this base. KDE Discover remains a local
package frontend until repository dependencies and interrupted-update recovery
are fully tested.

OS update work must preserve the current user disk and be tested on a separate
image first. Build with all available CPUs. Verify capacity before starting
another image build.
