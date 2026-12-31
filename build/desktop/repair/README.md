# Aether Repair - automatic system repair with a local AI planner

Aether Repair checks a set of critical desktop and system files, services and
boot files. When something is broken it asks the bundled on-device AI model to
choose a repair from a small fixed catalog, validates that answer, and applies
the repair automatically. The user does not have to edit configuration or type
recovery commands.

The model is a planner, not a command runner. It never receives a shell, a
network socket, or user files. If the model is unavailable or its answer is
invalid, a deterministic rule-based plan repairs the same issues. Any issue the
model misses is also fixed by that rule-based safety net.

Aether Repair also keeps **restore points** of the critical files and provides
`aether-repair restore`. If a new program or a bad configuration breaks the
system, the local AI planner can choose a verified restore point from a fixed
catalog and return the files to that earlier working state.

## What is checked

- **Critical files** in `/usr/share/aether-repair/baseline.json`: desktop
  binaries (`plasmashell`, KWin, startplasma, KRunner, ksmserver, Konsole,
  Dolphin), LightDM, the Aether greeter and session helpers, key Qt 6 and KF 6
  libraries, and the core LightDM, Xorg, Plasma, NetworkManager, polkit and sudo
  configuration files. Each file is checked for existence, mode-independent
  SHA-256 digest and size. Versioned library symlinks are checked too.
- **Configuration sanity** for LightDM (`[Seat:*]`, `greeter-session`,
  `session-wrapper`, `user-session`).
- **Display manager alias** `/etc/systemd/system/display-manager.service`.
- **Failed systemd units** that Aether can restart (`lightdm.service`,
  `NetworkManager.service`, `systemd-resolved.service`) and whether
  `lightdm.service` is active.
- **Package database**, when dpkg is installed: `dpkg --audit` for unfinished
  package work.
- **Boot files** on installed systems: every `vmlinuz-*` needs a matching
  `initramfs-*.img` and `aether-mkinitramfs` must be installed. Live media
  skips this check.

Only issues with a catalog repair action are reported. Other system conditions
are not part of this check.

The checks are read-only and do not include user homes, logs, network details
or secrets.

## What it can repair

Every action is rebuilt from fixed argv lists. There is no shell and no free
text from the model reaches a command.

| Action | Effect |
| --- | --- |
| `restore_point` | Restore the files recorded in one verified restore point from `/var/lib/aether/restore/` after checking every digest and the manifest fingerprint. |
| `restore_file` | Restore one allowlisted file from the read-only repair store `/usr/share/aether-repair/pristine/` after verifying its pinned SHA-256. |
| `restart_service` | `systemctl restart` one of `lightdm.service`, `NetworkManager.service`, `systemd-resolved.service`. Only allowed when that unit is failed or inactive in the report. |
| `enable_display_manager` | `systemctl enable lightdm.service` when the display-manager alias is missing or broken. |
| `finish_package_setup` | `dpkg --configure -a` when `dpkg --audit` reports unfinished package work. |
| `rebuild_initramfs` | Run `aether-mkinitramfs` for a kernel that has no initramfs. |

The baseline and pristine copies are generated from the image at build time by
`build/desktop/scripts/configure-repair.py`. If a pristine copy does not match
its pinned digest, the restore is refused. Files are replaced atomically.

## System restore points

- A restore point records the state of every readable critical file in
  `/usr/share/aether-repair/baseline.json`: file id, SHA-256, size, mode and
  symlink target. It is stored under `/var/lib/aether/restore/<id>/` with a
  `manifest.json` (mode 0644, no secrets) and a private `files/` directory
  (mode 0700) for changed copies (mode 0600).
- Unchanged files are not copied. A file whose digest matches the image
  baseline is restored from the read-only pristine store; a file whose digest
  differs gets a verified copy in the restore point.
- Points are created automatically when a healthy check finds changed critical
  files, before and after a repair, and before and after a restore (safety
  point). A manual point is created with `sudo aether-repair snapshot`.
- `aether-repair restore` asks the local AI planner to choose a restore point
  and other catalog actions when the system has issues. If the model is
  unavailable or its answer is invalid, the rule-based plan uses the newest
  healthy restore point. `aether-repair restore --point ID` restores one named
  point without the model.
- Every restore first verifies the complete point and all source files, then
  replaces files atomically. A damaged point or a tampered stored copy fails
  closed and changes nothing. Files absent when the point was created are not
  deleted or created.
- The newest 5 automatic restore points are kept. Manual points are never
  removed automatically. A point records only critical files; it does not
  remove installed applications or change the package database.

## Local AI planner

- Model: **Qwen2.5 0.5B Instruct (Q4_K_M)**, Apache-2.0, 491,400,032 bytes,
  pinned by revision and SHA-256 in `model.json`.
- Engine: pinned llama.cpp commit
  `2145525a4081d66ff1a87cf43ef809f95a85ac0c`, built for baseline x86-64 with
  optional CPU instruction sets disabled (same flags as the existing Nimbrel
  engine build).
- Process model: `aether-repair-ai.socket` (root-only Unix socket
  `/run/aether-repair/ai.sock`, mode 0600) activates `aether-repair-ai.service`
  as the unprivileged `aether-repair` user. The service starts `llama-server`
  on a private socket under `/run/aether-repair-ai/`, accepts only root
  connections (kernel `SO_PEERCRED`), accepts only short chat messages with an
  optional bounded JSON schema, and exits after 45 seconds idle. Systemd restricts the service to `AF_UNIX`,
  no devices, no home access, read-only system files and a 2 GB memory cap.
- The repair tool sends only the sanitized issue list (codes, allowlisted file
  ids/paths, unit names, kernel version), restore point ids and health flags,
  and the action catalog. It never sends file contents or logs.
- The gateway asks the engine to decode with a JSON schema generated from the
  report's allowed actions, so decoding is limited to catalog actions and the
  reported file ids, restore point ids and units. The reply is still validated
  again: it must be JSON with a diagnosis and a list of catalog actions, and
  each action must name an allowlisted file, restore point or unit that matches
  a detected issue. Unknown actions, invented files, restore points or units,
  missing parameters, too many actions or invalid JSON reject the reply, and
  the rule-based plan is used instead. Extra reply fields are ignored, and
  accepted actions are normalized to the catalog fields before they run.
- If the AI plan fixes only part of the problems, the rule-based safety net
  applies the remaining safe fixes in the same run.

## Automatic schedule and manual commands

- `aether-repair.timer` runs `aether-repair auto` 3 minutes after boot and every
  12 hours, with a 2 minute random delay. The first run in a 10 minute window
  applies repairs; quick repeated triggers are skipped to avoid loops.
- `aether-repair auto` writes `/var/lib/aether/repair/last-run.json` (mode 0644,
  no secrets) and appends to `/var/lib/aether/repair/history.jsonl` (mode 0600).
- `/etc/xdg/autostart/aether-repair-notify.desktop` shows a KDE passive popup
  after an automatic repair on the next desktop login (`kdialog`). The marker
  lives in the user's own state directory, so each user sees it once.
- **Aether Restore** (`org.aether.Restore.desktop`) opens the
  `/usr/bin/aether-restore-ui` window from the application menu. The window
  uses `kdialog` and calls `pkexec /usr/bin/aether-repair snapshot`,
  `pkexec /usr/bin/aether-repair restore`, or
  `pkexec /usr/bin/aether-repair restore --point ID` after confirmation. It
  shows the command output and never uses a shell. The polkit action
  `org.aether.repair.manage` covers `/usr/bin/aether-repair` for an active
  local session.

```sh
aether-repair status            # last result and planner
aether-restore-ui               # open the desktop window
aether-repair check             # read-only check; exit 0 healthy, 2 issues
aether-repair check --json
aether-repair repair            # check, plan, repair now (root)
aether-repair repair --no-ai    # rule-based only
aether-repair repair --dry-run  # show the plan, change nothing
aether-repair snapshot          # create a manual restore point (root)
aether-repair restore --list    # list restore points, newest first
aether-repair restore           # plan with local AI and restore (root)
aether-repair restore --point ID  # restore to one named point (root)
aether-repair restore --dry-run   # show the plan, change nothing
aether-repair plan --report report.json  # diagnostics: plan from a saved report
```

To disable automatic repair on a machine, create `/etc/aether-repair-disabled`
(`sudo touch /etc/aether-repair-disabled`). The timer, socket and service then
skip all work; manual `check` still works.

## Limits and safety notes

- It repairs from the pristine copies shipped in the image and from saved
  restore points. It cannot restore files that are not in the critical list.
  Restore points do not remove installed applications, revert package
  databases or touch user home files. Damage to the package database is only
  finished with `dpkg --configure -a`; it does not download packages.
- It does not repair an unbootable bootloader, a damaged filesystem, an
  encrypted volume, or missing kernel packages. The initramfs rebuild only
  works when `aether-mkinitramfs` exists on an installed system.
- On the live ISO, `/` is a disposable overlay, so repairs and restore points
  affect only the current live session. Installed systems keep both in
  `/var/lib`.
- Restarting `lightdm.service` ends the current graphical session. The tool
  only plans that action when LightDM is failed or inactive.
- The 0.5B model is small. It is used only to choose from a fixed catalog, and
  every choice is rechecked against the detected issues. Wrong-but-valid
  choices can waste one action; the rule-based safety net still runs.
- The baseline, pristine store and restore points are root-owned files. An
  attacker who can rewrite all of them can defeat this repair, so it is an
  availability feature, not a security boundary.
- Restore points capture the critical file set only. A change outside that set
  is reported by no check and is not reverted. Automatic points keep the newest
  5; manual points stay until an administrator removes them.

## Build integration and verification

- `build/desktop/scripts/build-repair-ai.sh` builds `llama-server` in the
  offline Aether root and verifies the pinned model into
  `/opt/aether/build/repair-ai/`.
- `build/desktop/scripts/configure-repair.py` (called by
  `configure-desktop-session.py`) installs the tool, desktop window, menu
  entry, polkit policy, units, AI gateway, engine, model, baseline and
  pristine store, creates the unprivileged `aether-repair` user, and enables
  the timer and socket.
- Offline tests: `python3 src/repair/test_repair.py` (46 tests: temporary
  roots, fake AI replies, restore point capture and pruning, tampered point
  refusal, restore-point schema bounds, safety net, CLI exit codes, desktop
  window commands and policy, gateway validation).
- The repair flow is also exercised in the live ISO with a real corrupted
  file and the bundled model. See the repository verification notes for the
  exact run and limits.
