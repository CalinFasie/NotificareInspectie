# Changelog

This changelog records published source releases and verified local build artifacts. Release candidates are not published until separate Git release steps are completed.

## v1.3.1 — GUI release candidate (not published, 2026-12-09)

- Based on table presentation changes in commit `bdfe374`.
- Adds a shared table style with the visual `Nr. crt.` column, dynamic numbering, and alternating white / light-gray row backgrounds across seven tables.
- Sets the GUI version and executable metadata source to `1.3.1`; no column widths or other UI behavior are changed.
- The existing `VehicleCheck-Notifications-1.2.2.exe` remains unchanged. No notification executable is built for this candidate.
- Verification: 195 unit tests passed (0 failures, 0 errors, 0 skipped); `pip check` and `git diff --check` passed. PyInstaller 6.22.2 built the GUI executable only.
- Artifact: `dist/VehicleCheck-1.3.1.exe`, 13,035,626 bytes; SHA256 `77C8B802A4A9A40A5F9221780055E3C760817C7F988ADD3895E31C7095B1106A`. Windows metadata reports FileVersion `1.3.1.0` and ProductVersion `1.3.1`.
- Manual verification of the GUI executable was confirmed by the operator; it was not independently repeated during this release task.
- This candidate is not committed, tagged, or published.

## v1.3.0 — GUI published (2026-12-08)

- Updates the GUI application version to 1.3.0 with Inventory equipment and SDV modules, Excel export, and administrative initial import tooling.
- The operator confirmed Inventory revision 3 was applied to `srv-sql` / CARSM, Windows identities and module access were configured, and the initial administrative import and functional checks completed: 41 equipment, 30 equipment inspections, 323 SDV, and 0 SDV movements.
- Existing SQL roles remain unchanged; the operator accepts the `db_owner` privilege risk. Automatic import remains restricted to testing. No SQL or live production verification was performed for this release preparation.
- The v1.2.2 notification runner remains operational and is not changed by this GUI version update.
- Published at commit `d528b27c39bca85b679eb521ee5a2564be2e6cc0`, tag `v1.3.0`. GitHub Release and attached executable were verified by the operator.
- `VehicleCheck-1.3.0.exe`: 13,034,525 bytes; SHA256 `a9dda3fb16d9b33bd64c70d1f729187109857d12c8744d3f03334801ad866f79`.
- Local checks: 192 unit tests passed, 0 failures/errors; `pip check` and `git diff --check` passed. SQL integration tests were not run.
- GUI distribution to all workstations is unconfirmed.

## v1.2.2 — Published (commit `9305b88`, tag `v1.2.2`)

This patch adds a controlled SMTP connectivity test to the centralized notification CLI. It is prepared from the published v1.2.1 source state at commit `32ce2fb` (tag `v1.2.1`). The existing `v1.2.0` and `v1.2.1` tags are unchanged.

### SMTP test mode

- Added `--smtp-test-recipient EMAIL`. When used alone, it calls the existing `send_email()` once with the requested recipient and a fixed test subject/body, then exits without running notification processing or accessing SQL.
- The option rejects missing or whitespace-only recipients and is incompatible with `--type` and `--dry-run`. Existing notification CLI behavior is unchanged when the option is omitted.
- SMTP/configuration failures return exit code 1; logs include the exception class but omit exception details to prevent credential disclosure. SMTP passwords remain runtime configuration in `VEHICLECHECK_SMTP_PASSWORD`.
- The SMTP test command is documented for controlled operator use. It was not invoked and no email was sent during this task.

### Packaging and verification

- Set the shared `APP_VERSION` to `1.2.2`. Both maintained specs derive executable names and Windows version metadata from it. Build targets are `VehicleCheck-1.2.2.exe` and `VehicleCheck-Notifications-1.2.2.exe`.
- The full test suite passed: 58 tests, 0 failures, 0 errors. `git diff --check` passed.
- Both specs built with `--clean` using PyInstaller 6.22.2. GUI size: 11,841,577 bytes. Notification size: 9,159,730 bytes. Product names, descriptions, and version metadata were verified.
- Notification `--help` exited 0 and displayed `--type`, all four notification types, `--dry-run`, and `--smtp-test-recipient`.
- The v1.2.2 notification runner was deployed on `srv-sql` through SQL Server Agent. The owner confirmed receipt of a controlled SMTP test and a successful manually started normal run. The first scheduled automatic run was production verified on 2026-10-09 from owner-provided job history; successful processing does not prove delivery of every email. Production state was not rechecked on 2026-12-08.

## v1.2.1 — Published (commit `32ce2fb`, tag `v1.2.1`, 2026-10-08)

- The published v1.2.1 source is at commit `32ce2fb`; local `main` and `origin/main` were synchronized there at publication. Both v1.2.0 and v1.2.1 tags remain unchanged.
- The v1.2.1 GUI and notification executables were built and validated before publication. The GUI smoke check opened a responsive window; notification `--help` passed, and its DAY27 dry-run exited 0 with successful processing and zero previews. The owner reported the separate v1.2.0 DAY27 rerun succeeded with SQL access, sent no email, and updated no marker.
- At the v1.2.1 release, centralized notification deployment to `srv-sql` remained pending.

## v1.2.0 — Published (commit `ee1a255`, tag `v1.2.0`, 2026-10-08)

### Release preparation

- Prepared VehicleCheck v1.2.0 with a single `APP_VERSION` source, matching GUI title, and a maintained one-file Windows spec that derives executable naming and version metadata from that constant.
- Built `dist/VehicleCheck-1.2.0.exe`; the owner manually launched it and confirmed the GUI opened and the application ran successfully. **VehicleCheck v1.2.0 GUI SMOKE TEST: PASS.**
- The full test suite passed: 54 tests, 0 failures, 0 errors. The PyInstaller build succeeded and Windows version metadata was verified.
- Published source state: commit `ee1a255`, tag `v1.2.0`. `main` and `origin/main` were subsequently synchronized at the published v1.2.1 commit `32ce2fb`.
- Built the separate `dist/VehicleCheck-Notifications-1.2.0.exe` from `notifications.py` (9,160,901 bytes, PyInstaller 6.22.2). It is one-file, console-enabled, uses shared version metadata, and has no embedded SMTP password. `--help` exited 0 and showed all supported options.
- The initial packaging-task `--type DAY27 --dry-run` attempt exited 1 without preview lines. The owner later reported a rerun with SQL access and successful processing, exit code 0, no email sent, and no marker update. The v1.2.1 executable received a separate successful dry-run; see its entry above.
- Notification EXE status: **built / deployment pending**. No file was copied to `srv-sql`, and no scheduled task was created. The GUI binary design was not changed.

### Added

- Added a notification type filter for CRP, DAY27, DAY30, and OVERDUE processing (`9068e80`).
- Highlighted main vehicle-list rows red when the displayed Countdown is `<= 3` (`7dcc824`). This is a separate UI enhancement, not F-06.

### Changed

- Updated the README to describe CARSM and vehicle filtering (`eded1fe`).
- Aligned runtime tests with the current production connection behavior (`34ceb48`).

### Fixed

- Fixed F-01, the notifications CLI entry point, including safe dry-run behavior (`e30c2b7`).
- Fixed F-06 missed-run behavior with DAY27 catch-up on cycle days 27–29 (`925a8b4`). The marker is scoped to the current cycle.

## Release history

The previous released source version was `1.1.0` (version commit `63c4db8`, dated 2026-09-14). VehicleCheck v1.2.0 remains published from commit `ee1a255` under tag `v1.2.0`, v1.2.1 from commit `32ce2fb` under tag `v1.2.1`, and v1.2.2 from commit `9305b88` under tag `v1.2.2`.

## Technical debt / deferred risks

- **F-07 — ACCEPTED / DEFERRED RISK for v1.2.0:** Keep the current SMTP-send-then-marker sequence for this release and accept the rare duplicate window if the marker is not committed after SMTP acceptance. Do not mark before sending or rush a schema change before release.
- Future work: evaluate a durable notification outbox/audit mechanism with notification identity, vehicle, notification type, inspection cycle, status, timestamps, and retry/recovery policy. This is not implemented and does not imply exactly-once SMTP delivery.
