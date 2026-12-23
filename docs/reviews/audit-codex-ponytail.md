What this repo does: VAIDH is a legal matter assistant with guarded memory, research, workflow actions, and experiment runners that measure its behavior. I assumed one person on a laptop, with multiple experiment processes sharing the results folder and rate limit.

**Must fix**

1. **Concurrent runners can corrupt a measured cell** ([run_measured.py](../../scripts/run_measured.py:69), [results.py](../../src/vaidh/results.py:26))
   - **What this is:** The runner checks progress and starts cells without a shared lock. `save_run` chooses a raw filename by checking whether it exists, then writes it without reserving the name.
   - **Problem:** If two runner processes start the same unfinished cell, both can pass the progress check and choose the same raw filename. Their CSV rows can then point to one overwritten or interleaved trace, so reported metrics may no longer match the saved run.
   - **Fix:** Lock each cell across the progress check, run, and save; reserve raw filenames atomically so separate writers cannot claim the same path.
   - **If we skip it:** Duplicate work can spend the shared quota, and the experiment record for that cell may be unreliable. This affects saved experiment state only; it does not change the agent’s prompts, decisions, or matter state.

**Verdict:** Fix the shared-runner race before relying on concurrent experiment runs.

**Not checked:** I did not read every line of `memory.py`, `research.py`, `story.py`, `ui.py`, or all tests. I did not execute project code, access the network, or read outside this directory.