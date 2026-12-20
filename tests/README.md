# Tests

Small tests for the code the server runs unattended. CI runs all of them on every pull request and every push to `main` ([`lint.yml`](../.github/workflows/lint.yml)), and both jobs are required checks on `main`.

| File | What it tests | CI job |
| --- | --- | --- |
| [`test_scheduler.py`](test_scheduler.py) | `scheduler.next_slot` across both daylight-saving changes (2026 and 2027), and that `paper.yaml`'s times are never skipped or repeated by one | news code and stacks |
| [`test_build_status.py`](test_build_status.py) | My Day: `build.read_status` (missing, broken, wrong schema, no time zone, too old, from the future) and `build.homelab_lines` with a made-up [`status.json`](fixtures/status.json) (missing, `error` and turned-off sections, and every CHECK threshold) | news code and stacks |
| [`test_clean_url.py`](test_clean_url.py) | `build.clean_url`: tracking parameters and fragments removed | news code and stacks |
| [`wireguard_compare.yml`](wireguard_compare.yml) | `wireguard_host`'s real "Compare the live peers with the inventory" task ([`compare_peers.yml`](../roles/wireguard_host/tasks/compare_peers.yml)) against 11 cases | ansible-lint |

The Python tests use only the standard library's `unittest` and PyYAML. In CI they run in the news image's own Debian base, with its Python and PyYAML.

## Rules for the tests

- **No wall clock, no machine time zone.** Every test passes its own "now" (`NOW` in [`newsapp.py`](newsapp.py), 04:30 EST on 19 Dec 2026) and uses `ZoneInfo("America/New_York")`. They pass with any `TZ`.
- **Temporary files only under `/tmp`** (`tempfile`). CI mounts the repo read-only.
- **No network, no Calibre, no server, no secret.** The WireGuard keys and the status file are made up.

## Running them locally

From the repo's root:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
ansible-playbook -i localhost, tests/wireguard_compare.yml
```

`PYTHONDONTWRITEBYTECODE=1` keeps `__pycache__` folders out of the repo (they're ignored by Git anyway). `-i localhost,` keeps the playbook off the test inventory: it runs on your own machine with `connection: local`.
