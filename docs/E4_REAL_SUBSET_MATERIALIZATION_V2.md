# E4 external baseline: bounded real subsets

## Protocol amendment before real file-level validation

The original 3 GiB-per-dataset selection cap blocked the planned two complete
PEARL-Neuro participants. Revised cap: 7 GiB per dataset, with an additional
7 GiB combined base cap and a 10 GiB free-space reserve beyond the base and one
largest disposable working copy. Preserve both plans and record the amendment.
The revised planner output reported 6.130401 GiB PEARL-Neuro and 0.029387 GiB
Alzheimer EEG, combined 6.159788 GiB, estimated peak 12.290189 GiB. These are
declared sizes, not verified downloads. Selection rule, two participants per
dataset, raw-only scope, pins and full-inventory manifest-level analyses are
unchanged. The samples are size-selected feasibility subsets, not random or
representative of all acquisition distributions.

## Trust model and scope

* Pinned version tags and Git commit IDs are checked against the plan and
  immutable local snapshots. Selected raw subject directories must be complete
  relative to the committed Git tree. Git blobs are checked against their
  recorded SHA-1 Git object IDs and lengths.
* OpenNeuro's public S3 bucket, documented at
  https://registry.opendata.aws/openneuro/, is a candidate transport. The S3
  object path is **not** evidence of historical snapshot identity. Always
  verify the exact SHA256E digest and declared size from the pinned Git-annex
  pointer. A missing object, wrong size, or wrong digest blocks the run;
  do not silently substitute another snapshot. See also
  https://docs.openneuro.org/policy/data_retention.html.
* HEAD-only preflight tests object availability and declared content length.
  ETag is recorded but not treated as a SHA-256 hash. Successful HEAD is not
  proof of content integrity. No raw recording payloads are retrieved in
  preflight mode.
* Materialization is separately opt-in and streams only selected annexed
  paths. The original Git repositories are read-only; Git metadata, sourcedata
  and derivatives are not copied. The resulting small BIDS roots are isolated
  copies, not complete public datasets.
* Root participants.tsv is filtered to selected subjects. Record separate
  original and filtered SHA-256 values. Other planned regular metadata blobs
  are copied byte-for-byte. The original dataset DOI refers to the entire
  source snapshot, not to the generated subset. Do not assume that the
  subset satisfies BIDS solely because every file hash matches.
* A file is published from a .partial sibling only after streamed size and
  digest verification; published files are independently re-read and hashed.
  A failed partial is retained locally with the report and the output root
  cannot be overwritten. No automatic resume is implemented. Review a failed
  run before deciding how to resume; avoid downloading a second multi-GiB
  copy of already verified content. Never treat an incomplete output as
  a successful benchmark.
* All outputs and raw data remain local, outside version control. Only report
  aggregated evidence and share code/configuration after permission review.
  The materialization report contains source paths and digests; keep it local.
* This patch is an operational retrieval step, not the real corruption
  benchmark or the validator/CuBIDS evaluation runner. Later use a single
  disposable dataset copy at a time and keep logs, structured results and
  corruption definitions outside it. Do not call the synthetic-only probe
  runner on the real dataset.

## Reproduction commands (Windows PowerShell, research venv)

Run unit tests:

    python -m unittest discover -s tests -p test_external_subset_materialization_v2.py

Remote-size preflight:

    python scripts/materialize_external_bids_subsets_v2.py --dataset-root "$HOME/Downloads/IdentityGuard-Datasets" --plan outputs/e4_external_preflight/subset_plan_revised_7gib.json --output-root outputs/e4_external_preflight/remote_size_check --mode preflight

Only after reviewing preflight and explicitly authorizing retrieval:

    python scripts/materialize_external_bids_subsets_v2.py --dataset-root "$HOME/Downloads/IdentityGuard-Datasets" --plan outputs/e4_external_preflight/subset_plan_revised_7gib.json --output-root outputs/e4_real_subsets_v2 --mode materialize --confirm-download

The materialized roots are outputs/e4_real_subsets_v2/datasets/ds004796 and
outputs/e4_real_subsets_v2/datasets/ds004504. Check the report's status and
content_hashes_verified before using them. Retain the original blocked plan,
the revised plan, preflight and retrieval reports, and execution logs.

## Limitations

The direct public S3 path route must be tested on the user's machine.
Offline tests use temporary Git fixtures and simulated HTTP responses, and
do not establish actual remote accessibility. No raw data were downloaded
while developing this patch. If HEAD cannot reach the necessary paths or
retrieved bytes disagree with pinned hashes, investigate the official
versioned OpenNeuro or git-annex retrieval route. Do not relax verification.
