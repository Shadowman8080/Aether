# Aether Repair — automatic repair and system restore

Aether Repair checks a small set of critical desktop and system files, services
and boot files. If something is damaged, it asks the local on-device AI model to
pick a repair from a fixed catalog. It validates that answer and applies the
repair automatically. You do not need to edit configuration files or type
recovery commands.

Aether Repair also saves **restore points** of the critical files. If a wrong
program or a bad change breaks the desktop, `aether-repair restore` asks the
local model to choose a verified restore point and returns the files to that
earlier working state.

The model is a planner, not a command runner. It gets no shell, no network
socket and no access to user files. If the model is not available or its answer
is not valid, a rule-based plan applies the same safe repairs. Any issue the
model misses is also repaired by that rule-based safety net.

## What it checks

- Critical desktop and system files in `/usr/share/aether-repair/baseline.json`:
  Plasma, LightDM, the Aether session helpers, key Qt and KDE libraries, and
  core configuration files. Each file is checked for existence, size and
  SHA-256 digest.
- LightDM configuration sanity and the `display-manager.service` alias.
- Failed services that Aether can restart: `lightdm.service`,
  `NetworkManager.service` and `systemd-resolved.service`.
- Unfinished package work reported by `dpkg --audit`.
- On installed systems, missing initramfs images and the
  `aether-mkinitramfs` tool.

Only issues that have a repair in the catalog are reported. The checks are
read-only and do not include home directories, logs, network details or
secrets.

## What it can repair

Every action is built from a fixed list. The model never sends command text.

| Action | Effect |
| --- | --- |
| `restore_point` | Restore the critical files recorded in one verified restore point after its manifest and every source digest are checked. |
| `restore_file` | Restore one allowlisted file from the read-only repair store after its pinned SHA-256 is checked. |
| `restart_service` | Restart one of the allowed services when it has failed or is inactive. |
| `enable_display_manager` | Enable `lightdm.service` when the display-manager alias is missing or broken. |
| `finish_package_setup` | Run `dpkg --configure -a` when package work is unfinished. |
| `rebuild_initramfs` | Build a missing initramfs for a kernel that has one. |

## Restore points and AI restore

- A restore point records the critical files from an earlier working state:
  digest, size, mode and symlink target. Unchanged files come from the pristine
  store; changed files get a verified copy in `/var/lib/aether/restore/`.
- Points are created automatically when a healthy check finds changed files,
  before and after a repair, and as a safety point before and after a restore.
  Create a manual point with `sudo aether-repair snapshot`.
- `aether-repair restore` uses the local AI model to choose a restore point and
  other catalog actions when the system has issues. If the model is unavailable
  or its reply is invalid, the rule-based plan uses the newest healthy point.
  `aether-repair restore --point ID` restores one named point without the model.
- Every restore checks the complete point before it changes a file. A damaged
  point or a tampered copy fails closed. Files outside the critical list and
  installed applications are not changed.
- The newest 5 automatic points are kept. Manual points are never removed
  automatically. On live media, points last only for the current session.

## The local AI planner

- Model: **Qwen2.5 0.5B Instruct (Q4_K_M)**, Apache-2.0, pinned by revision and
  SHA-256.
- Engine: llama.cpp built for baseline x86-64, with optional CPU instruction
  sets disabled.
- The engine starts on demand from a root-only Unix socket and runs as the
  unprivileged `aether-repair` user. It has no network access and exits after
  45 seconds idle.
- The repair tool sends only the sanitized issue list and the action catalog.
  It does not send file contents or logs.
- Decoding is limited by a JSON schema built from the issues. Every reply is
  validated again. Unknown actions, unknown files or units, missing parameters
  and invalid JSON are rejected, and the rule-based plan is used.

## Commands

```sh
aether-repair status            # last result and planner
aether-repair check             # read-only check; exit 0 healthy, 2 issues
aether-repair repair            # check, plan, repair now (root)
aether-repair repair --no-ai    # rule-based only
aether-repair repair --dry-run  # show the plan, change nothing
aether-repair snapshot          # create a restore point (root)
aether-restore-ui              # open the desktop window
aether-repair restore --list    # list restore points
aether-repair restore           # plan with local AI and restore (root)
aether-repair restore --point ID  # restore to one named point (root)
aether-repair restore --dry-run   # show the plan, change nothing
```

`aether-repair.timer` runs `aether-repair auto` 3 minutes after boot and every
12 hours, with a 2 minute random delay. The result is written to
`/var/lib/aether/repair/last-run.json`. After an automatic repair, a desktop
notice is shown at the next login. To turn automatic repair off, create
`/etc/aether-repair-disabled`.

## Desktop app

Open **Aether Restore** from the application menu or search for "restore".
The window uses `kdialog` and asks for confirmation before each change. The
local AI planner and all checks stay in the `aether-repair` command.

- **Create a restore point now** runs `aether-repair snapshot`.
- **Restore with the local AI planner** runs `aether-repair restore`. The
  local model chooses a verified restore point, and a safety point is saved
  before any change.
- **Restore a saved restore point** lists the saved points, asks for one, and
  runs `aether-repair restore --point ID`.
- **View restore points** shows the saved points.

The app runs those fixed commands as administrator through `pkexec` with the
polkit action `org.aether.repair.manage`. It does not use a shell. The app is
in the published 0.3.3 ISO.

## Screenshot

![aether-repair status in the live session after the automatic repair test](../media/screenshots/38-repair-status.png)

`aether-repair status` in the live session after the automatic repair test. A
test-only service corrupted two files, and `aether-repair.timer` ran the repair
with the local AI planner. The test service is not in the release ISO.

## Limits

- It restores files from the pristine copies in the image and from saved
  restore points. It cannot repair a bootloader, a damaged filesystem, an
  encrypted volume or missing kernel packages.
- Restore points cover only the critical file set. They do not remove installed
  applications, change the package database or touch user home files.
- On the live ISO, `/` is a disposable overlay. Repairs and restore points last
  only for the current session.
- Restarting `lightdm.service` ends the current graphical session. The tool
  plans that action only when LightDM is failed or inactive.
- The 0.5B model is small. Its diagnosis text can be wrong. Every action is
  checked against the detected issues, and the rule-based safety net runs
  after the AI plan.
- The baseline, pristine store and restore points are root-owned. An attacker
  who can change all of them can defeat this repair. This is an availability
  feature, not a security boundary.

Implementation notes: [`../src/repair/README.md`](../src/repair/README.md).
Live test record: [Verification](verification.md).
