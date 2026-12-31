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

The `apt-root` build root has the dpkg/apt chain, Plasma Discover, and the
`aether-updates` package (`0.3.3-2aether1`). Its 457-package database passes
the package ownership gate with manifest digest
`ee7d896a2967e346812bb47880a86f999d2f31486844c4bc17293313fc3a2dbe` and no
unowned critical files. `aether-update` verifies the pinned trust files and
the signed HTTPS repository; it checks automatically on a timer, asks before
installing, installs into a separate system copy, and never restarts
automatically. The update package installs the timer and the desktop health
service that commits a successful trial boot.

The currently published desktop ISO was built from the separate
`desktop-system` raw image. It does not include the package manager database or
the updater package, and it cannot receive updates. A new ISO must be built
from a migrated root with the updater before the public image supports updates.

The 456 base packages still carry no dependency metadata. Do not attach Arch or
Ubuntu binary repositories or perform an unplanned package upgrade against
this base. KDE Discover remains a local package frontend until repository
dependencies and interrupted-update recovery are fully tested.

OS update work must preserve the current user disk and be tested on a separate
image first. Build with all available CPUs. Verify capacity before starting
another image build.
