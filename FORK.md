# About this fork

This is a security-hardened fork of [abruption/dots-tailscale](https://github.com/abruption/dots-tailscale), kept at [github.com/toastts/dots-tailscale](https://github.com/toastts/dots-tailscale). It targets one deployment: an untrusted Dots cloud VM whose outbound HTTPS goes through a TLS-intercepting proxy (`browser-proxy:8889`). The node joins the tailnet with a tagged, single-use auth key through `start.sh auth`, accepts no inbound tailnet connections, and uses the tailnet only for outbound HTTPS through the optional local HTTP proxy listener.

Because the proxy can read and rewrite any TLS session, nothing downloaded on the VM is trusted unless the fork's reviewed source pins it.

## What changes

- **Pinned Tailscale download.** Install accepts only Tailscale 1.104.7, and only a tarball whose SHA-256 matches the constant in `tailscale-setup.sh`. The published `.sha256` file is no longer fetched, because it would come through the same proxy as the tarball.
  - Archive: `tailscale_1.104.7_amd64.tgz`
  - SHA-256: `e56693ff74a64f2591b7e819c280635a100aae1ddfb0ef058fcd052b7cd8d16c`
  - The hash was computed on a trusted machine over a direct connection.
- **Shields up.** `tailscale up` runs with `--shields-up` in both `auth` and `login` mode. Every successful `start`, `auth` or `login` also runs `tailscale set --shields-up=true`, and fails if that command fails. `dots-ts doctor` reports `shields_up` and marks the node unhealthy when it is off. Under userspace networking, any peer the policy allows could otherwise reach every loopback listener on the VM: sshd, the shim, and the outbound proxy.
- **sshd hardening.** The generated `sshd_config` adds `AllowTcpForwarding no`, `AllowAgentForwarding no`, `AllowStreamLocalForwarding no`, `PermitTunnel no`, `X11Forwarding no`, `GatewayPorts no` and `PermitUserRC no`. sshd is still installed and still listens on 127.0.0.1 only. An existing install whose config lacks these lines fails validation and is not migrated, so install this fork into a fresh directory.
- **No network self-update.** These commands exit 1 with `disabled in this fork: deploy a reviewed commit of github.com/toastts/dots-tailscale instead`:
  - `dots-ts runtime apply`
  - `dots-ts update apply`
  - `dots-ts update migrate-baseline`
  - `dots-ts update notifications refresh`
  - `dots-ts update automatic enable|configure|unhold|tick|watch|reset-failures`

  Read-only commands and the off switches still work: `doctor`, `version`, `cli`, the `status` commands, `update check`, `runtime check`, and `update automatic disable|hold`.
- **Auth key removed after enrolment.** When `start.sh auth` used the key, the `tailscale up` run succeeded and the backend reached Running, the key file is deleted and `auth_key_removed: <path>` is printed. Before deleting, the script re-runs the same path and permission checks it used before enrolment.

## Updating

Updates mean deploying a reviewed commit of this fork. Review the diff, then copy the five runtime files into a fresh directory on the VM and run install from there: `tailscale-setup.sh`, `shim.py`, `dots-ts`, `dots_proxy.py` and `source-manifest.json`.

To move to a newer Tailscale release, change `TS_VERSION` and `TS_SHA256` together in `tailscale-setup.sh`, using a hash computed on a trusted machine over a direct connection. Then regenerate `source-manifest.json` with `python3 scripts/source_manifest.py`.

The original README and guides describe upstream behaviour, including the update commands that this fork disables.
