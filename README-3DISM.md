# 3DISM KlipperScreen

Fork of [KlipperScreen](https://github.com/KlipperScreen/KlipperScreen)
with the 3DISM Qalam themed UI baked in.

**Base upstream:** `05683191` (2026-04-05)
**Tag:** `3dism-v1.0`
**Strategy:** pin-and-forget — KS doesn't change rapidly. We stay on
this base unless a real upstream fix forces a sync.

## What's different vs upstream

| Commit | Change |
|---|---|
| `screen: KS-PATCH-01/02` | Suppress auto-routes from `state_paused` (no auto-extrude) + cold-extrude (route to `qalam_temperature`). Keeps the operator inside the themed flow. |
| `panels: 13 qalam_* + 7 base overrides` | New themed panels for Home, Filament, Move, Print, Fans, Temperature, Input Shaper, Bed Mesh, Bed Level, More, Info, Remote Access, Resume Print. Replaces stock `base_panel`, `fine_tune`, `firmware_update`, `job_status`, `main_menu`, `remote_access`, `splash_screen` with themed versions. |

### Rescaling for 800×480 LCDs

The `_scaled_h` / `_scaled_w` helpers in each `qalam_*` panel adapt the
1024×600 reference design to smaller screens (BTT-HDMI5 800×480 etc.).
**No post-deploy rescale script needed.** Helpers are inline.

## Use

```bash
git clone https://github.com/3dism/KlipperScreen.git ~/KlipperScreen
cd ~/KlipperScreen
./scripts/KlipperScreen-install.sh   # standard upstream installer
```

For moonraker `[update_manager klipperscreen]`:

```
[update_manager klipperscreen]
type: git_repo
path: ~/KlipperScreen
origin: https://github.com/3dism/KlipperScreen.git
primary_branch: main
managed_services: KlipperScreen
```

## Syncing upstream later

KS upstream rarely makes invasive changes to `screen.py` or panel
internals. If conflicts arise on `screen.py`, our two patch markers
(`3DISM KS-PATCH-01`, `KS-PATCH-02`) bracket the changes — easy to
re-apply by hand.

```bash
git remote add upstream https://github.com/KlipperScreen/KlipperScreen.git
git fetch upstream
git log 05683191..upstream/master -- screen.py panels/
```

## License

Same as upstream KlipperScreen: **AGPL-3.0**. Our changes are also AGPL-3.0.
