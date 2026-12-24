# Seamline

An executable configuration-contract evolution workbench. Seamline examines how a version change affects concrete deployment configurations, using CUE as the validation and analysis authority. It distinguishes configurations accepted by both versions, newly accepted configurations, regressions, and inputs accepted by neither.

Seamline ships two named contract families: event collectors and webhooks. Each finite witness corpus is declared and reproducible. A compatibility verdict about that corpus is not a proof of unrestricted CUE subsumption.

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
newly accepted cases. Every rejected witness carries actual compiler field diagnostics; transient source locations are omitted. For each distinct set of rejected fields, the report selects a breaking witness with the fewest changed declared axes relative to the known-good reference, breaking ties by witness SHA-256. This is an exact minimum within the enumerated corpus, not a globally minimal configuration or proof of complete policy coverage. The independent finite-domain oracle in the tests is separate from the runtime classification. The tool returns a report even when it discovers a breaking witness; policy gating will be developed separately.

See [the architecture](docs/architecture.md) for the bounded model and planned product flow.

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
