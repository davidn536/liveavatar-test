# Session launchers (record only)

These are the exact scripts Claude ran from its scratch folder on the OptiPlex to start Sessions 6-10's batches,
copied here on 2026-12-27 so the record survives. **Don't run them**: they write logs to a scratch path
(`/tmp/claude-1000/...`) that may not exist, and some name older patch sets.

To start a batch now, use `scripts/launch_batch.sh` (made from `s10_launch_fresh.sh`); for the live bench, use
`scripts/live_session.sh`. Both are described in the README's "Starting a pod" section.

| File | Session | What it did |
|---|---|---|
| `s6_launch.sh` | 6 (2026-12-21) | mobile 9:16 runs |
| `s7_launch.sh` | 7 (2026-12-22) | prompt schedule and pose-guide runs (patches 01-02) |
| `s8_launch.sh`, `s8b_launch.sh` | 8, 8b (2026-12-22) | idle and reply runs, no add-on |
| `s9_launch.sh` | 9 (2026-12-23) | the skip redo (patch 03) |
| `s10_launch.sh` | 10 (2026-12-24) | exploration and the missed-word redo (patch 04), on the old pod |
| `s10_launch_fresh.sh` | 10 (2026-12-24) | the same on a brand-new pod: SETUP=1 ran setup_base, setup_af and get_gemma |
