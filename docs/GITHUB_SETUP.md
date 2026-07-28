# GitHub collaboration setup

## Repository

Recommended name: `mmf1927-sector-rotation`

Start private while the project contains course work and raw educational-use
data. Add teammates and the instructor explicitly. Revisit visibility only
after checking course and data-use expectations.

Current remote: <https://github.com/xianfeix/mmf1927-sector-rotation>

## Current plan limitation

GitHub returned HTTP 403 when branch protection was requested for this private
repository: the account's current plan requires GitHub Pro or a public
repository for that feature. The repository remains private; it was not made
public merely to bypass the restriction.

Until the plan or visibility changes, treat the pull-request and no-force-push
rules below as team policy. The `test` GitHub Actions workflow still runs on
every push to `main` and on every pull request. Reapply the protection settings
after upgrading the plan, or after an explicit decision that public visibility
is compatible with course and data-use requirements.

## Required settings

When branch protection becomes available:

1. Set the default branch to `main`.
2. Add every teammate as a collaborator under their own GitHub account.
3. Create a ruleset for `main`:
   - require pull requests;
   - require at least one approval when another teammate is available;
   - require the `test` status check;
   - block force pushes and deletions;
   - allow the temporary single-member team to merge its setup work.
4. Enable Issues and Discussions only if the team will actually use them.
5. Add the repository URL to the final report and presentation.

## Joining instructions for teammates

```bash
git clone <repository-url>
cd mmf1927-sector-rotation
git config user.name "Full Name"
git config user.email "personal-address@example.com"
git config commit.template .gitmessage
python3.12 -m venv .venv
python -m pip install -r requirements.lock
python -m pip install --no-deps -e .
python -m pytest
```

Each teammate should create their own branch and commit. Do not send files to
one person to commit on everyone else's behalf; that defeats the individual
commit-history requirement.

## Suggested first issues

- Day 2: audit missingness and dynamic-universe policy.
- Day 2: design ALFRED-vintage macro pull or quantify the remaining revision
  risk.
- Day 3: implement momentum-only walk-forward baseline.
- Day 3: implement macro/regime feature ablation.
- Day 4: add turnover, costs, and portfolio constraints.
- Day 5: assemble report, slides, and peer-critique notes.
