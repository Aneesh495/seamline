# Seamline architecture

Operational configuration evolves as service contracts introduce tighter limits, security policies, and new capabilities. A syntax diff alone cannot tell operators which previously working configurations stop being accepted.

The core of Seamline is a set of executable CUE schemas and a declarative finite-domain witness generator.

```mermaid
flowchart LR
    A[Old and new CUE contracts] --> V[Actual CUE validation]
    D[Declared finite witness domain] --> W[CUE witness generator]
    W --> V
    V --> R[CUE classification and receipt]
    R --> U[Operator report and migration aid]
```

Each concrete witness is evaluated against both versions. An old-valid and new-invalid witness is a reproducible compatibility regression. An old-invalid and new-valid witness is newly supported. A witness rejected by both is diagnostic, not a regression. Zero regressions only supports the explicitly explored finite domain, not the complete set of possible CUE values.

The product preserves the original fixture and deterministic evaluation receipt. An independent test oracle checks the bounded model against concrete expectations. The outer CLI handles file IO and process execution, while contracts, witness generation, classification and policy remain in CUE.

The registry is defined and validated in CUE, with named contract families,
version selectors, finite domain declarations and known-good controls. Its
references are confined to the checked-out contracts, analysis and
examples directories. Unknown families or versions fail before evaluation.
Existing collector and webhook contracts exercise distinct numeric and
cross-field constraints. The host independently counts the Cartesian
product and removes each observed combination, rejecting duplicates, missing
or out-of-domain coordinates. The CUE report validates the evaluated total
against the declared expected total and records a stable digest of the domain.
A scope marker explicitly limits the result to that finite Cartesian product.

The initial workloads are a service collector specification with exposure, TLS,
authentication, batch and retry limits, and a delivery webhook with transport,
signing, timeout and retry policies. Field-level rejection diagnostics come from each real CUE validation. Unrecognized process errors fail closed; source-location lines are excluded from the deterministic report. For each distinct set of new-version rejection fields among breaking rows, the workbench chooses the nearest witness to the reference control by Hamming distance on the declared axes and breaks ties by witness identity. These exact corpus-relative minima are not global schema counterexamples. Future increments will address cross-field migrations, policy explanations, stable artifact hashes, CI consumption, and repeatable clean installs. This is a compatibility workbench rather than a deployment orchestrator.

Policy evaluation consumes validated witness verdicts and the declared domain
axes. CUE derives breaking and retained counts from actual rows and verifies
that every prohibited field belongs to the domain. A user-configured breaking
budget, retained floor and prohibition on specified rejection fields produce
explicit violation codes and witness IDs. Policy denial is distinct from an
invalid policy or failed compiler process; the shell-facing exit codes preserve
that distinction.

## Source-bound report replay

The CLI attaches a versioned receipt after evaluating the finite corpus and
optional policy. A canonical JSON digest covers all report data and receipt
metadata except its own digest. The exact source-byte fingerprints cover the
registry, selected schema, domain and control, classifier, evaluator and policy
schema when applicable. Verification checks the supplied digest (optionally
against a separate trusted digest) and current source/runtime identity, then
recomputes the report using native CUE and compares canonical content. A
fabricated but rehashed decision therefore still fails replay. This is
reproducible local evidence, not cryptographic signer authentication.

## Explicit migration, not automatic repair

```text
source JSON -- native vet(v1) --> CUE transformation <-- explicit intent JSON
                                      |
                                    output + declared changes
                                      |
       independent field diff + registry intent binding + native vet(v2)
                                      |
                   accepted candidate or explicit rejected candidate
```

The migration transformer and allowed intent paths are named in the CUE
registry. The migration never changes the source object, infers a new
authentication mechanism, or writes a deployment. The transformation preserves
fields outside the registered intent and only reduces the tightened numerical
bounds or opts into stronger security settings. The evaluator separately
checks each changed field against the explicit intent and verifies that each
requested value was applied. An internally consistent but unauthorized change
is rejected even if the target schema would accept it. Native compiler
validation establishes structural acceptance of a candidate, not whether
credentials, transport infrastructure or dependent clients are ready.

## Migration receipt boundary

The individual migration and finite-corpus reports are different artifacts.
A migration receipt binds the exact registry, selected schema, selected
transformer, both host evaluators and CUE runtime version. It includes the
source and explicit intent in the hashed canonical payload, along with the
candidate, native diagnostics and target verdict. Generating a receipt checks
the source/runtime identity before and after evaluation. Offline verification
checks the digest and current source identities, then re-executes the registered
transformer and independently checks the changed fields, v1 and v2 validation.
The entire canonical report must agree with the recomputed result; an
internally consistent checksum cannot substitute for the native replay.
An independently distributed digest additionally identifies a particular
candidate. Neither is authentication or a declaration of deployment readiness.

## Relocatable distribution

A single versioned CLI dispatches comparison, migration and explicit receipt
replay to the same evaluators used by the development entry points. It resolves
the pinned CUE binary before handing off and keeps the caller's working
directory, including for relative input files and runtime overrides. The
evaluators locate CUE source files relative to their own installation root.
The source archive includes a sorted explicit manifest of release inputs
with normalized tar metadata and checksummed gzip bytes, not an embedded native
runtime. Clean extraction, symlinked command execution and native receipt
replay from an unrelated directory are verified by the standard suite.

## Batch decision artifact

The batch layer validates a bounded named manifest against the CUE registry
before evaluation. It caches a native witness report per distinct ordered
contract/version triple within one invocation; policy evaluation and the
source-bound receipt are separate for every named comparison. Result order
matches manifest order. One denied policy denies the batch; missing policy
is explicitly unassessed and never counted as allowed. Errors return before
any result document is printed. The canonical aggregate receipt binds the
manifest, batch implementation, CUE runtime and complete individual receipts.
Verification re-executes the whole native pipeline rather than trusting
embedded decisions or their hashes.


## Local workspace boundary

The installed tool and user model have separate trust and receipt namespaces.
An explicit workspace supplies only a bounded native CUE registry, schema,
domain and JSON reference. Each registry reference is validated as a direct
filename with a definition selector, and each source is opened by directory
descriptor with non-following, nonblocking flags and a regular-file check.
The evaluation snapshot contains only the registered source bytes; no
workspace Python or shell scripts, CUE modules or extra files are executed.
A clean module cache/configuration and disabled remote registry constrain
the dependency model. The actual native evaluator runs from the temporary
snapshot, while classification and policy use the installed sources.

Receipts hash the selected local model bytes under `workspace/` keys, alongside
the installed evaluator/classifier/policy fingerprints. Source drift during
the command aborts before stdout is committed. A moved, byte-identical
workspace therefore has identical evidence; a changed workspace or a
default-registry replay cannot accidentally certify it. This is a snapshot
and reproducibility boundary for trusted models, not a complete resource
sandbox for untrusted arbitrary CUE. Explicit user-defined migrations are
not yet in scope.

The version-route transducer enumerates simple paths natively in CUE,
bounded to six vertices and 36 directed edges. It emits a concrete closing
cycle and all matching simple routes; only an acyclic unique candidate
is selected. The Python transport does not perform graph search or choose
an arbitrary shortest path. A separate native route-intent contract binds
the ordered edge endpoint list and exact number of intent records. The
chain orchestrator then invokes the existing CUE transformation engine at
each stage, independently checking typed field changes and explicit
consent. It stops before the next edge when the previous target fails and
never exposes a final output on a denied chain. The replay receipt binds
all selected CUE and evaluator source files, rechecks registry/route
after the run, and compares the full rebuilt report including intermediate
witnesses. Legacy direct migration behavior remains independently tested.

For multi-version analysis, Python captures one real CUE validation per
witness/version and verifies Cartesian input coverage. The native
`analysis/trajectory.cue` checks aligned unique witnesses and computes
adjacent transitions and cumulative acceptance state, including losses
that endpoints would conceal. The ordered versions need not form a
migration route; that is a distinct native graph and intent operation.
Receipts bind the actual shared control, declared corpus and native source,
and replay the entire state trajectory.

Trajectory policy composes the native trajectory model with a separate
CUE budget declaration. It reconstructs aggregate and per-edge decisions
from the raw native validation outcomes, detects prohibited rejection
fields at the exact loss edge, and preserves a deterministic denial
receipt. A temporary loss is charged even if the final version accepts
the same witness. The Python code only transports inputs and binds replay.

Multi-document migration composes the same registered native chain
engine. A CUE manifest enumerates bounded named documents; per-route
preflight checks exact intent alignment before transforms. The native
batch gate derives acceptance counts and either emits the ordered
authorized final candidate list or null. Individual receipts preserve
diagnostic proposals and denial steps but do not constitute final batch
outputs. The host snapshots each chain's actual source fingerprints
before, during and after evaluation and binds/replays the full manifest
and its entire result. It does not update deployments or caller files.

The native rollout graph (`analysis/rollout-graph.cue`) derives eight
bounded waves by repeatedly selecting ready dependencies in manifest order
under both cardinality and explicit weight budgets. Each native layer's
completed set becomes the next layer's input. In a residual graph without
missing references, every node has a residual dependency: following the
first such edge for at most eight steps produces a repeated vertex and an
actual cycle witness. Missing references return no waves. Host transport
binds graph request, exact native model/runtime and report digest; replay
reconstructs the native output rather than trusting a host aggregate.

The rollout migration manifest is validated and projected into the same CUE
graph model as rollout-plan. A second native model validates result alignment,
enforces a prefix of planned waves and suppresses every output in a denied
wave. Python resolves exact route fingerprints, dispatches the native plan
and seals replay evidence. Neither mode mutates any deployment or source.

Optional output predicates are projected from the validated manifest, require
a direct graph edge, and compare candidate outputs with accepted previous-wave
outputs inside CUE. Missing fields and type incompatibility are explicit denial
witnesses. The host does not select or evaluate predicate semantics.

An optional rollout policy is part of the validated CUE manifest, not a
host-side override. Native gates aggregate exact change records from each
attempted chain step, compare per-wave and cumulative edit budgets and
identify exact protected leaf witnesses. The independent host field diff
checks the native transformer change lists before any record reaches the
gate. A denied wave discards its final proposal list, including valid
siblings, and the orchestrator stops. Earlier authorized proposals are
not declarations of live state. For policy-bearing manifests, native CUE
concatenates the complete final candidate bundle only on overall allowance;
otherwise it emits null. The mixed-family eight-document corpus
exercises all four stages, both contracts and twelve dependency predicates
with independent exact expected output and denial controls.
