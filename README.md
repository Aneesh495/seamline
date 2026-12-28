# Seamline

An executable configuration-contract evolution workbench. Seamline examines how a version change affects concrete deployment configurations, using CUE as the validation and analysis authority. It distinguishes configurations accepted by both versions, newly accepted configurations, regressions, and inputs accepted by neither.

Seamline ships two named contract families: event collectors and webhooks. Each finite witness corpus is declared and reproducible. A compatibility verdict about that corpus is not a proof of unrestricted CUE subsumption.

## Install and run

Seamline is a relocatable source distribution for Python 3.12 and CUE
v0.18.1. The archive contains the exact local CUE contracts, transformers,
evaluators, examples, and tests; it does not vendor CUE or download anything
at execution time. Build and check the archive from a source checkout:

```sh
make package
(cd dist && sha256sum -c seamline-0.2.0-preview.tar.gz.sha256)
mkdir -p "$HOME/.local/share" "$HOME/.local/bin"
tar -xzf dist/seamline-0.2.0-preview.tar.gz -C "$HOME/.local/share"
ln -s "$HOME/.local/share/seamline-0.2.0-preview/bin/seamline" "$HOME/.local/bin/seamline"
```

Use a fresh installation directory for the archive; the packager will not
replace an existing archive or checksum. Put `$HOME/.local/bin` on your PATH.
Install pinned CUE independently, or use the extracted
`scripts/bootstrap-cue.sh` (Linux amd64, pinned archive digest). The launcher
checks the exact runtime version before running a comparison or migration.
An explicit `CUE=/path/to/cue` override wins; otherwise it tries the
installation's `.build/cue`, then PATH. Relative override paths and report
paths are interpreted from your working directory.

```sh
seamline --version
seamline compare --list-contracts
seamline compare --contract webhook --from v1 --to v2 > comparison.json
seamline verify compare comparison.json
```

For individual configurations, `seamline migrate --contract ... --input ...
--changes ...` emits a candidate and `seamline verify migration candidate.json`
replays it. Both verify modes accept `--expected-sha256 HEX`, and comparison
replay also accepts `--jobs N`. Exit codes 0, 2 and 3 retain the same meaning
as the underlying analysis and migration scripts below. The installed
command performs no deployment and does not overwrite an input file.

The archive is deterministic for a fixed source tree and Python compression
runtime: it uses an explicit sorted source file list, normalized permissions,
owner and timestamps, and a timestamp-free gzip header. The emitted SHA-256
sidecar verifies bytes, not publisher identity.

## Development

The project pins CUE v0.18.1. On Linux amd64:

```sh
make bootstrap
make test
make demo > report.json
```

Use an independently installed CUE v0.18.1 with `make test CUE=/path/to/cue` on other platforms. Local bootstrap accepts `CUE_ARCHIVE=/path/to/verified.tar.gz` for offline installation and still verifies the pinned SHA-256.

Discover and compare named versions:

```sh
CUE=.build/cue python3 scripts/analyze.py --list-contracts
CUE=.build/cue python3 scripts/analyze.py --contract webhook --from v1 --to v2
CUE=.build/cue python3 scripts/analyze.py --contract webhook --from v2 --to v1
```

The collector corpus has 384 concrete configurations and the webhook corpus
has 128. Each comparison evaluates the requested pair with the actual CUE
compiler and computes four outcome classes in CUE. The report contains each
witness, a stable SHA-256 identity, both acceptance results, the contract
pair, and a finite-domain coverage manifest. Coverage includes explicit axes,
expected and evaluated combinations, and a deterministic domain digest. The
runner independently checks that every Cartesian combination appears exactly
once, not merely that the reported count matches. Reversing a comparison
preserves the domain and witness identities but exchanges regressions and
newly accepted cases. Every rejected witness carries actual compiler field diagnostics; transient source locations are omitted. For each distinct set of rejected fields, the report selects a breaking witness with the fewest changed declared axes relative to the known-good reference, breaking ties by witness SHA-256. This is an exact minimum within the enumerated corpus, not a globally minimal configuration or proof of complete policy coverage. The independent finite-domain oracle in the tests is separate from the runtime classification. The tool returns a report even when it discovers a breaking witness; policy gating is optional and described below.

See [the architecture](docs/architecture.md) for the bounded model and product flow.

## Compare your own contract workspace

A trusted local workspace can define its own named versioned CUE schemas,
finite domains and reference fixtures without modifying the installed tool.
Copy the complete [retention example](examples/workspaces/retention) as a
starting point:

```text
retention/
  registry/contracts.cue
  contracts/retention.cue
  analysis/retention-domain.cue
  examples/reference.json
```

```sh
seamline compare --workspace ./retention --list-contracts
seamline compare --workspace ./retention --contract retention > report.json
seamline verify compare report.json --workspace ./retention
```

The registry exports `registry`, mapping a lowercase contract identifier to
`schemaFile`, `domainFile`, `control`, and named `versions`. Each version
contains exactly one explicit CUE definition selector, e.g. `v1: definition:
"#V1"`. Files must be direct, lower-case filenames in the corresponding
directories; no traversal, symlinks, expression selectors, or nonregular
files. A workspace supports 1–16 contracts and 2–16 versions per contract,
with a 1 MiB limit per model input. The domain exports `coverage.axes`,
`coverage.expected`, and `witnesses` as in the bundled examples. The
reference must be a JSON object accepted by both selected schemas.

The tool snapshots those named model files into a temporary evaluation folder,
disables remote CUE registries, uses a fresh module cache/configuration, and
uses the installation's classifier and policy evaluator rather than executable
files from the workspace. Native built-in CUE functions may be used; external
module dependencies are not supported. Treat the workspace as trusted local
input, not as a sandbox for adversarial CUE programs. Exact source bytes are
checked again before output; concurrent source changes invalidate the
comparison. Receipt paths are workspace-relative and prefixed `workspace/`,
so an unchanged workspace may be copied to another directory and replayed.
Verification requires explicitly supplying the workspace again. Relative
paths are resolved from the caller's directory. `compare-batch` and
`verify batch` also accept `--workspace`. Custom migrations are not
supported: migration commands use only the bundled transformer registry.

The example compares retention days and synchronous/asynchronous modes:
10 independently enumerable cases, 2 retained, 6 breaking, 2 outside both.
Use an explicit policy for a blocking CI decision; a report by itself is not
an authorization to deploy.

## Gate compatibility in CI

Supply an explicit JSON policy to evaluate the real, finite witness comparison:

```sh
CUE=.build/cue python3 scripts/analyze.py --contract webhook --policy examples/policy-strict.json > report.json
```

The policy specifies a maximum count of breaking witnesses, minimum count of
retained witnesses, and declared rejection fields that must never appear in a
breaking witness. The gate derives counts directly from the validated rows and
reports the IDs of prohibited witnesses, not just a yes/no verdict. A malformed
policy, unknown/duplicate field or tool failure returns exit 2 with no success
report. A valid policy that fails returns exit 3 with the complete JSON receipt.
A valid passing policy returns exit 0. The migration example allows exactly the
current webhook corpus's limited breaking budget; this is not a claim of global
compatibility. CI or an operator can instead use the strict policy to forbid
all observed breaking changes.

### Replay a saved compatibility report

Every comparison emitted by the CLI includes a versioned, SHA-256-bound
receipt. The receipt fingerprints the registry, selected CUE schema and finite
domain, reference control, classifier, local evaluator, recorded CUE runtime
version and exact policy input (when applicable). To verify a received report
without downloading data, use the **same source checkout and already installed
CUE runtime**:

```sh
CUE="$PWD/.build/cue" python3 scripts/analyze.py --contract webhook \
  --policy examples/policy-webhook-migration.json > migration.json
CUE="$PWD/.build/cue" python3 scripts/analyze.py --verify-report migration.json
```

Verification first checks the canonical content digest and source fingerprints,
then reruns the full declared finite witness corpus with CUE and compares every
verdict, diagnostic, counterexample and policy result. Where an independently
distributed artifact digest is available, supply `--expected-sha256 HEX`.
Whitespace and JSON object ordering do not affect the canonical digest;
duplicate keys and nonfinite numbers are rejected. Exit 0 means verified
(and any policy passed), 3 means a verified report with an actual policy denial,
and 2 means an invalid or unverifiable report. A content digest is not a
signature: it cannot establish authorship, and replay establishes only
compatibility evidence for the declared finite domain, not universal schema
compatibility.

## Migrate an individual configuration

A compatibility report identifies which concrete configurations break; it does
not change them. A separate migration command transforms an explicitly selected
configuration from v1 to v2. CUE owns the registered transformation, field
constraints, and change log. The caller must explicitly select each change.

```sh
CUE="$PWD/.build/cue" python3 scripts/migrate.py --contract collector \
  --input examples/old-valid-new-invalid.json \
  --changes examples/collector-migration-intent.json > candidate.json

CUE="$PWD/.build/cue" python3 scripts/migrate.py --contract webhook \
  --input examples/webhook-migration-source.json \
  --changes examples/webhook-migration-intent.json
```

| Contract | Allowed intent fields |
| --- | --- |
| Collector | `batchSize` (nonincreasing, 1–1024), `tls` (true), `auth` (token) |
| Webhook | `timeoutMs` (nonincreasing, 100–10000), `scheme` (https), `signing` (hmac) |

Omitted/null fields retain the source values. The tool will not silently change
exposure, replicas, delivery mode, retry budgets, or security configuration.
It validates the original against v1, computes a candidate using the registered
CUE transformation, checks the field-level changes against the explicit intent,
and independently validates the candidate against v2. The source file is
never modified. The result contains the source, intent, candidate, exact field
changes, target acceptance and native CUE target rejection diagnostics.

Exit 0 means the candidate passed v2, 3 means a well-formed transformation
produced a candidate that still fails v2, and 2 means malformed or disallowed
input/intent, or an evaluator failure. A configuration marked `tls: true` or
`signing: "hmac"` does not install certificates, keys, or endpoint support:
operators must provision them before deployment. This CLI emits a candidate,
not a deployment plan, and cannot establish operational compatibility.

### Replay an individual migration receipt

The migration report also includes a source-bound receipt for its exact
configuration, operator intent, candidate, changed fields and target verdict.
Keep the report and the precise source checkout used to produce it; the
receipt fingerprints the CUE registry, selected contract and transformer,
both Python evaluators and native CUE version.

```sh
CUE="$PWD/.build/cue" python3 scripts/migrate.py --verify-report candidate.json
```

The verifier uses only the input and explicit intent in the saved report, not
the original input files, and does not write a new configuration. It checks
the receipt's canonical SHA-256, then executes the native migration again,
including both schema validations and independent consent and field-diff
checks. A falsely rehashed candidate or verdict still fails. To bind the
specific report from a trusted independent channel, pass
`--expected-sha256 HEX` with its recorded `receipt.reportSHA256`.
Whitespace does not affect the digest. A changed evaluator, schema,
transformer or CUE runtime makes a previous receipt unverifiable in this
checkout; use its original version.

Exit 0 means the receipt replays and the target accepted; exit 3 means a
verified receipt showing a rejected target, and exit 2 is malformed or
unverifiable evidence. Reports are bounded to 8 MiB. The checksum is not a
signature, the replay does not confirm identity or operational readiness,
and no configuration is deployed.

### Batch compatibility gates for CI

A versioned manifest can name up to eight registered comparisons and optional
inline policies. The runner shares native witness evaluation for repeated
contract/version pairs, but emits a distinct, complete receipt and policy
decision for every name in the manifest's original order.

```sh
seamline compare-batch examples/batch-webhook.json > batch.json
# The example intentionally returns 3: one policy allows and one denies.
seamline verify batch batch.json
```

Each entry has `name`, `contract`, `from`, `to` and optionally `policy`
(the same policy object accepted by `compare --policy`). The manifest's
`format` is `seamline-batch-v1`. Names must be unique lowercase identifiers.
The report includes all named comparisons, their complete finite-corpus
receipts, counts, and one aggregate decision:

- **denied** (exit 3): at least one explicit policy denied.
- **allowed** (exit 0): every comparison had an explicit policy and passed it.
- **unassessed** (exit 0): no explicit denial, but at least one comparison has
  no policy. An automated deployment gate must require `decision == "allowed"`
  rather than infer approval from exit zero.
- Malformed input, evaluator failure or unverifiable evidence (exit 2):
  no partial JSON is printed.

The batch receipt hashes the canonical manifest, exact batch evaluator and
native runtime, and contains every individual source-bound report. The
verifier reconstructs the whole batch from the recorded manifest, including
all CUE witness decisions; passing a rehashed false decision is not enough.
Use `--expected-sha256 HEX` with the independently stored
`receipt.batchSHA256` to identify the specific report. The manifest is
bounded to 1 MiB and the report to 64 MiB. This is finite-domain evidence,
not universal schema subsumption, authentication, or deployment permission.

### Version routes

`bin/seamline route --contract collector --from v1 --to v3` plans the
registered two-edge migration without applying it. The bounded native CUE
graph enumerates simple paths through up to six declared versions, checks
endpoint membership and duplicate edges, and returns a concrete cycle
witness if any cycle exists. A unique route may be planned; absence,
ambiguity, and cyclic graphs are explicit denied decisions (exit 3).
An identity route is valid in an acyclic graph. The original direct
`migrate` command remains pinned to its original v1→v2 behavior; the
explicit collector v2→v3 contract tightens batch and retry budgets.

### Apply a complete registered route

`bin/seamline migrate-route --contract collector --from v1 --to v3 --input examples/old-valid-new-invalid.json --intents examples/collector-chain-intents.json`
applies the unique native route from the source document. Give one exact
ordered intent object per registered edge, including its endpoints. An
identity route needs an empty intent list and a valid source version.
The native route and intent-alignment models reject ambiguous/cyclic
graphs and missing, extra, or reordered intent declarations. Each step
validates its source, performs the CUE-defined transformation, independently
checks explicit field consent, and validates the target before advancing.
On target rejection the sealed report identifies the failed step, retains
the rejected candidate in its step evidence, and exposes **no final
output** (exit 3). No live configuration is applied.

Save the report and run `bin/seamline verify chain REPORT.json` to replay
the exact route, all intermediate inputs/output, intent and target verdicts.
An optional expected digest binds an independently saved report identity.
The receipt includes the hashes of the registry, both native route and
intent models, every selected transformer, schema and evaluators. A
digest is not a signature or a proof over undeclared configurations.

Version-specific reference controls are declared in the registry. The
collector v3 control uses batch size 512; comparisons involving v3
select that control in either direction and verify it against both
schemas. The historical v1/v2 pair continues to use its original
reference. Conflicting version-specific reference declarations fail
rather than silently picking a direction's control. Receipts bind the
actually selected control bytes.

### Multi-version acceptance trajectories

`seamline trajectory --contract collector --versions v1 v2 v3 --jobs 8`
evaluates the same finite witness corpus exactly once per selected version.
Every witness retains its native validation result at each stage; CUE
computes adjacent breaking/introduced/retained/outside counts, persistent
acceptance, baseline losses, temporary loss and reintroduction. Comparing
only endpoints can miss intermediate breakage. The supplied order is a
comparison trajectory, not a claim that every step is a registered migration.
Versions must be distinct and share a reference control. A trusted local
contract workspace can also be selected with `--workspace`.

Use `seamline verify trajectory REPORT --expected-sha256 HEX` to re-run and
verify the entire sealed finite report. This verifies the native model,
registry/control and evaluator fingerprints and exact witness outcomes,
not unrestricted compatibility or a live rollout. The report is bounded to
six versions and 4,096 declared witnesses.

A trajectory can also enforce a cumulative policy with `--policy FILE`:

```json
{"maxEverLostInitial":0,"maxBreakingPerEdge":0,"minPersistent":1,
 "maxReintroduced":0,"prohibitedFields":["batch.size"]}
```

Unlike endpoint-only comparison, the initial-loss budget includes any
initially accepted witness rejected at an intermediate stage. Per-edge
breaking limits, persistent acceptance and reintroduction budgets are
independent. Prohibited fields report the exact breaking witness and edge.
CUE reclassifies the raw stage decisions to evaluate policy, rather than
trusting host-provided aggregate counts. An explicit policy denial returns
3 and a sealed report; replay returns 3 as well if denial is reproduced.

### Atomic document-batch migration

`seamline migrate-batch examples/collector-migration-batch.json` evaluates
one to eight named document routes with explicit per-edge intents. All
manifest fields and route alignments are preflighted before transforming
any document. The example returns 3: one document has complete consent,
the other denies an intermediate step. CUE controls the all-or-nothing
batch gate; `gate.outputs` is null on any denial, otherwise it contains
the ordered set of named final candidates. Individual sealed chain
reports remain in the decision artifact as audit evidence, including
proposed accepted candidates, not authorized batch outputs. No caller
file is rewritten and no configuration is deployed. Invalid manifests
or mismatched sources error out rather than silently yielding a decision.

Replay the decision with `seamline verify chain-batch REPORT`; every
native route, transformation and final atomic gate is re-evaluated,
including denials, with the exact source and manifest binding.

### Dependency-aware rollout wave planning

`bin/seamline rollout-plan examples/rollout-graph.json > rollout.json`
plans up to eight named documents. Each node declares dependencies and a
positive planning weight; explicit per-wave document and weight budgets
restrict the chosen prefix of ready documents in manifest order. Dependencies
must finish in earlier waves, never merely in the same wave. The native CUE
graph reports missing dependency edges or a concrete cycle witness instead
of claiming an executable rollout. No caller data is changed.
Replay with `bin/seamline verify rollout-plan rollout.json`. Planning weights
are user-provided policy, not inferred deployment safety.

### Wave-gated migration proposals

`seamline migrate-rollout examples/collector-rollout.json` derives a native
dependency graph from explicit per-document routes and intents. CUE plans
bounded waves and gates all results in each wave atomically. If a document
fails validation, that wave has no authorized outputs and subsequent waves
are not evaluated. Earlier allowed waves remain proposals, not writes.
Missing or cyclic prerequisites block the entire rollout before any migration.
The report retains chain-level evidence and distinguishes it from authorized
wave outputs. `seamline verify rollout-migration REPORT` regenerates the plan,
route results and wave decisions; exit 3 denotes a verified denial or block.

A document may additionally declare up to 16 `requires` predicates on direct
predecessors. Each predicate compares a one- or two-component output field
path with its predecessor using `equal` or numeric `at-least`. Missing fields,
non-numeric orderings and unequal values deny the whole wave even if every
individual route accepts. These are explicit migration-output constraints,
not claims about live service behavior.


A rollout manifest may also declare a native `policy` with integer
`maxEditsPerWave` and `maxCumulativeEdits` (0–1000) and up to 32 unique
`protectedFields` (exact dotted leaf paths). Every native step change counts
once, including repeated edits to the same field across version steps. The
policy reports attempted changes, not deployed changes. Each wave records its
edit count, cumulative count and concrete budget/protected-field witnesses.
A violation denies the entire wave and prevents later waves; earlier accepted
proposals remain evidence, never live deployments. With no policy, the
original manifest and gate result shape remain unchanged.


### Representative multi-family rollout

```sh
bin/seamline migrate-rollout examples/enterprise-rollout.json > enterprise.json
bin/seamline verify rollout-migration enterprise.json
```

The eight-document example models a collector and webhook at each of four
ordered deployment stages. Twelve predecessor predicates link their output
contracts; native CUE checks TLS and signing consistency and minimum retry
counts, two explicit planning limits, and exactly 8 attempted edits per
wave (32 overall). Its acceptance tests independently check every proposed
output, then introduce a failed third-wave dependency and a tight cumulative
edit limit. Both controls withhold the entire third wave and do not execute
the fourth. The native policy gate emits a separate ordered `finalOutputs`
candidate bundle only when every wave is allowed; otherwise it is null. The example models configuration decisions, not a connection to
live infrastructure or a claim of arbitrary unbounded compatibility.

### Versioned capacity-packed rollout waves

The existing `seamline-rollout-graph-v1` request retains input-order prefix
selection. To opt into native bounded wave packing, use
`"format": "seamline-rollout-graph-v2"` with the same graph fields, then
`seamline rollout-plan graph.json` and `seamline verify rollout-plan report.json`.
At each dependency-ready frontier, CUE enumerates every subset (at most 256),
choosing the feasible wave with maximum document count, then maximum total
weight, then earliest input order. For independent weights [3,3,1,1], a
2-document/4-weight bound uses two packed waves rather than three legacy waves.
This is a **local** optimum, not a proof of minimum total waves: later dependency
availability can favor another ordering. Use the opt-in
`seamline-rollout-migration-v2` manifest to consume the same native plan in
`migrate-rollout`; its existing atomic wave gate and fail-closed policy checks
remain authoritative. No deployments or input file edits are performed.

For a global minimum-wave proof on at most six documents, select
`seamline-rollout-graph-v3` (or the matching `seamline-rollout-migration-v3`
manifest). CUE enumerates every nonempty legal next-wave subset from every
completed-document mask, computes exact-length reachability layers, and
backtracks the first layer reaching the full mask. The certificate records
all completed masks at every earlier layer, with bit i representing input
document i. The deterministic witness uses the smallest valid predecessor
mask at each backward step. Missing and cyclic graphs still return diagnostic
plans without an optimality claim. Seven and eight document graphs must use
v1 or v2. The objective minimizes wave count only under the declared finite
dependency/count/weight model; it does not predict runtime, risk, or migration
policy acceptance. Verification regenerates the complete native result.

The opt-in v4 planner additionally accepts a nonnegative `plannedEdits`
count per document and `maxWavePlannedEdits` for the graph. Its exact layers
also enforce that planning budget. In a v4 migration manifest, the graph
budget is derived from the required native policy's `maxEditsPerWave`;
declared counts are estimates, not authorization or verified changes. The
actual CUE gate still measures every real transformation, checks protected
fields and cumulative edits, and atomically denies any violating wave. A
minimum plan cannot guarantee migration success if estimates are wrong.

### Six-document minimum-wave acceptance

The packaged `examples/minimum-wave-rollout.json` mixes collector and webhook
migrations, cross-document predicates, weight/count budgets and explicit planned
edit estimates. Run and replay the exact native receipt:

```sh
bin/seamline migrate-rollout examples/minimum-wave-rollout.json > minimum.json
bin/seamline verify rollout-migration minimum.json
```

The finite v4 proof has three waves, actual cumulative edits 8, 16, 24 and
six accepted output documents. Tightening the per-wave edit budget to five
requires six waves, verified by independent ready-set enumeration. The same
acceptance tests cover underestimation, cumulative budget, protected fields,
failed cross-document constraints and rehashed false proof layers. These
are offline proposed migrations, not deployment actions.
