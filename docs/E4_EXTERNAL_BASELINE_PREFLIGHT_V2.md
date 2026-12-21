# External BIDS validator and CuBIDS preflight

## Scope

This is a tool-integration and storage planning stage, not a formal comparison.
The relational manifest benchmark remains separate. CuBIDS validation wraps the
official BIDS Validator, so its validation outputs are not independent replication;
its grouping and metadata curation capabilities should be assessed separately.
Clinical/biological identity, analytical memberships and external population reference
checks are not treated as supported BIDS-file checks.

## Subset planning (normal project environment)

```powershell
python -m pytest tests/test_external_subset_plan_v2.py -v
python scripts/plan_external_bids_subsets_v2.py `
    --dataset-root "$HOME\Downloads\IdentityGuard-Datasets" `
    --subjects-per-dataset 2 `
    --max-subset-gib 3 `
    --output outputs/e4_external_preflight/subset_plan.json
```

The selector verifies both exact Git tags and commits, reads only Git tree records
and small committed annex link blobs, and chooses complete raw subject directories
by predeclared size then subject label. PEARL requires tracked EEG and fMRI images;
ds004504 requires EEG. Selection is budget-limited, not a random representative
sample, and does not rely on any validator outcome. The report estimates sizes from
declared annex keys and regular Git blob lengths. It does not retrieve or verify content.
Root metadata selection includes inherited task JSON, README/CHANGES and participant
metadata; the later isolated subset must filter participant rows and document that
transformation. Sourcedata and derivatives are not copied into this raw BIDS scope.
A blocked plan must not be silently changed after seeing validation results.

## Isolated Windows environment

Use the existing Python 3.11 interpreter to create a **separate** external-tools
virtual environment outside the project. The chosen stable release pins are
CuBIDS 1.3.0 and official schema validator 3.0.2; these are reproducible choices
rather than claims that they are the newest possible versions. Record the actual
versions, dependencies, CLI help, tool SHA-256 and schema used. Do not change
the original project environment. If native Windows dependencies or command
execution fail, preserve the error and assess existing WSL distributions before
installing anything larger.

```powershell
$toolsRoot = "$HOME\Downloads\IdentityGuard-ExternalTools"
python -m venv "$toolsRoot\.venv"
deactivate
& "$toolsRoot\.venv\Scripts\Activate.ps1"
python -m pip install "cubids==1.3.0" "bids-validator-deno==3.0.2"
python -m pip check
deno --version
bids-validator-deno --version
cubids --version
```

If the checks succeed, compile the pinned official validator entry point into the
isolated environment to supply the local `bids-validator` executable used by CuBIDS.
Do not overwrite another installed validator.

```powershell
deno compile -ERWN -o "$env:VIRTUAL_ENV\Scripts\bids-validator.exe" jsr:@bids/validator@3.0.2
bids-validator --version
cubids validate --help
cubids group --help
```

Save the actual versions and help separately. The pip package provides the
`bids-validator-deno` command; the compiled entry point has the local command name
expected during the CuBIDS local validation smoke test.

## Tiny synthetic smoke cases

```powershell
python scripts/create_external_bids_probe_v2.py `
    --output-root outputs/e4_external_probe_bundle
python scripts/run_external_bids_probe_v2.py `
    --bundle outputs/e4_external_probe_bundle `
    --output-root outputs/e4_external_probe_run
```

Uses nibabel and numpy from the isolated tools environment. Generates nine small
NIfTI files per invented dataset (three participants with T1w and two resting
BOLD runs each). The clean candidate must actually be validated; it is not
assumed compliant. Two independent copies alter one sidecar each: missing
TaskName (intentional metadata fault) and changed EchoTime (valid heterogeneity,
not a fault by itself). CuBIDS grouping outputs must be interpreted, not called
confirmed faults solely because groups differ.

The runner runs each tool on its own disposable copy, captures stdout/stderr,
commands, return codes, artifacts, duration and any working-copy change. The
source bundle is checked before and after. A nonzero validator return code can
represent a reported BIDS issue rather than tool failure; examine the report.
Neither the synthetic smoke runs nor the size estimates establish actual coverage
on the pinned biomedical datasets. No formal holdout is used.

## Official documentation consulted

- BIDS Validator CLI: https://bids-validator.readthedocs.io/en/latest/user_guide/command-line.html
- Pinned validator distribution: https://jsr.io/@bids/validator@3.0.2
- Official Python distribution: https://pypi.org/project/bids-validator-deno/3.0.2/
- CuBIDS release: https://pypi.org/project/cubids/1.3.0/
- CuBIDS installation: https://cubids.readthedocs.io/en/latest/installation.html
- CuBIDS CLI: https://cubids.readthedocs.io/en/latest/cli.html
- OpenNeuro dataset access: https://docs.openneuro.org/user_guide.html

After the probe succeeds and the subset plan is reviewed, use the version-pinned
copies and verify actual retrieved bytes against the declared content keys before
constructing isolated BIDS-level corruption cases. Preserve all validation warnings,
errors, failed executions and legitimate grouping differences.
