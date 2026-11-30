## What changed


## Deploy impact

`main` deploys itself to the live site within a minute of the merge. See AGENTS.md, "Deployment contract".

- [ ] Deploys by itself: no row of the deployment contract is broken
- [ ] `.venv/bin/python deploy/precheck.py` prints `PRECHECK OK`, and `pytest` passes
- [ ] **Needs a manual deploy**: the title starts with `[deploy:manual]` and the steps are below

## Deploy steps

<!-- Only for [deploy:manual]: exactly what to run or set on the server, in order. -->
