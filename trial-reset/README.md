# Trial reset

`trial_reset.py` presses the gateway's "Reset Trial" button for you, on Ignition 8.1, 8.3 and later. It runs as a service in the launcher (`../host`, listed in this folder's `component.json`) (with a **Reset Trial Now** menu item) and logs to the same log, or on its own from the command line.

How it works:

1. **Which gateways:** every gateway that has a Designer open, any version, Perspective or Vision (read from the gateway address the Designer was launched with; an 8.1 Designer that has switched project relaunches without that address, so its gateway is found from the connections it has open), plus any gateway in `trial-reset.json` with `"always_watch": true`. Add `"ignore": true` to a gateway in `trial-reset.json` to never touch it (e.g. a shared or licensed gateway).
2. **Time left:** read from the gateway without logging in (`/data/api/v1/overview/banners` on 8.3+, `/data/status/trial` on 8.1). If neither exists it falls back to reading the trial timer from the gateway home page in a headless browser.
3. **Reset:** the gateway only allows a reset once the 2-hour trial has fully expired, so 5 seconds after expiry it opens the gateway in a hidden (headless) Edge or Chrome, logs in ("Log In to Reset" on 8.3+, "Sign in to Reset" on 8.1) and clicks **Reset Trial**. The browser uses a throw-away profile that is deleted afterwards.

## Credentials

The username and password are read from environment variables, never from a file. A gateway is only watched if its variables are set; without them it is skipped (logged once), since the reset needs a login. By default every gateway uses:

```
setx IGNITION_USERNAME "your-gateway-user"
setx IGNITION_PASSWORD "your-gateway-password"
```

`setx` only affects programs started afterwards, so restart the launcher (or open a new terminal) after setting them. The user needs gateway write permission (the same as for the Reset Trial button).
For different logins per gateway, copy `trial-reset.example.json` to `trial-reset.json` and name other variables in `username_env` / `password_env` for that gateway. `trial-reset.json` holds no secrets, only variable names; it is gitignored anyway.

Other `trial-reset.json` settings: `"watch_designer_gateways": false` to only watch `always_watch` gateways, and `"browser"` to point at a specific `msedge.exe` / `chrome.exe`.

## Running on its own

```
python trial_reset.py                         # watch and reset forever
python trial_reset.py --status                # time left on each watched gateway
python trial_reset.py --once                  # reset any watched gateway that has expired
python trial_reset.py --gateway http://host:8088 --status   # one gateway, with or without a Designer
```

A rejected login backs off for 15 minutes so a wrong password can't lock the account.
The trial is meant for development and evaluation; don't use this to run a production gateway unlicensed.

It finds Designers' gateways through the launcher's `host/services/debug_ports.py`, so keep it next to `host/` (it adds `../host/services` to its import path when run on its own).
