# Seamline

An executable configuration-contract evolution workbench. Seamline examines how a version change affects concrete deployment configurations, using CUE as the validation and analysis authority. It distinguishes configurations accepted by both versions, newly accepted configurations, regressions, and inputs accepted by neither.

This initial prototype uses an event collector contract. Its finite witness corpus is deliberately declared and reproducible. A compatibility verdict about that corpus is not a proof of unrestricted CUE subsumption.

## Development

The project pins CUE v0.18.1. On Linux amd64:

```sh
make bootstrap
make test
make demo > report.json
```

Use an independently installed CUE v0.18.1 with `make test CUE=/path/to/cue` on other platforms. Local bootstrap accepts `CUE_ARCHIVE=/path/to/verified.tar.gz` for offline installation and still verifies the pinned SHA-256.

The prototype generates 384 concrete configurations, evaluates both contracts with the actual CUE compiler, and computes its four outcome classes in CUE. The report contains each witness, a stable SHA-256 identity and both acceptance results. The independent finite-domain oracle in the tests is separate from the runtime classification. The tool returns a report even when it discovers a breaking witness; policy gating will be developed separately.

See [the architecture](docs/architecture.md) for the bounded model and planned product flow.
