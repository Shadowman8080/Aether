# Development update-server configuration

This directory configures the Aether update client for the development update
server at `https://updates.aetherlinux.org/aether` (channel `development`).

`trust/` contains public trust material only:

- `trusted-root.json`: the current development TUF root (root version 1).
- `package-signers.gpg`: the public OpenPGP package-signing key.
- `repository.json`: the client repository URL, channel and full package-signing
  key fingerprint.
- `ca-certificates.crt`: the CA bundle used for HTTPS verification.

`app/` contains deployed copies of the files from `src/updates` and
`src/controlcenter/aether-system-admin` that `configure-updates.py` installs.
Keep them in sync with `src/updates` when the updater changes.

The TUF keys and OpenPGP secret key used to create this development trust are
kept outside the repository and are not part of any image. They are
development/bootstrap keys only: the two root keys were generated on one
machine and the OpenPGP key is unprotected for automated development signing.
They are not production trust roots. Production releases require independently
held offline root keys and a real signing ceremony; see
`src/updates/LOCAL-KEY-SETUP.md`.

`build/desktop/scripts/configure-updates.py` installs the client, vendor
dependencies, pinned trust files, systemd units and desktop notifier into an
offline Aether root. `install-desktop-boot.sh` mounts
`/opt/aether/build/updates-vendor` at `/run/updates-vendor` for that script.
The vendor directory contains the pinned dependencies from
`src/updates/requirements.txt`:

- `tuf==7.0.1`
- `securesystemslib==1.4.0`
- `cryptography==50.0.1` (manylinux wheel; statically links its crypto library)
- `cffi==2.1.1`, `pycparser==3.0`
- `urllib3==2.8.0`

The `apt-root` build root also has an `aether-updates` package with the same
files and a 459-package ownership manifest:
`/home/don/aether-recover/ownership-manifest-iso.json` (digest
`ce0433c94d321116d7515f7aba8f6da78138fe1581097374f70c5d5045831435`). The
published `0.3.3-dev.20261129` ISO (rebuilt on 1 January 2027 from this root)
is built from this root with the updater and pinned development trust. The trust remains
bootstrap-only; production keys are not created, and the timestamp refresh is
manual (no scheduler is installed).

## Publish and refresh

Run the publisher on the build Linux host with `PYTHONPATH` pointing at the
update dependencies (or an installed copy):

```sh
python3 src/updates/publish.py publish \
  --release-dir /home/don/aether-updates-releases/release-1 \
  --credentials /path/to/r2-credentials.json --prefix aether
```

`timestamp.json` expires after one day. Refresh it before expiry; the command
prints the new expiry time and uploads only the newly signed timestamp:

```sh
python3 src/updates/publish.py refresh-timestamp \
  --release-dir /home/don/aether-updates-releases/release-1 \
  --root /home/don/.aether-signing-dev/trusted-root.json \
  --signer-directory /home/don/.aether-signing-dev/signers \
  --credentials /path/to/r2-credentials.json \
  --prefix aether \
  --output /home/don/aether-updates-releases/timestamp-2.json
```

Never put R2 credentials, private TUF keys or the OpenPGP secret key in this
directory, the repository, an ISO or a client image.
