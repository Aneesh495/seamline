# Seamline

An executable configuration-contract evolution workbench. Seamline examines how a version change affects concrete deployment configurations, using CUE as the validation and analysis authority. It distinguishes configurations accepted by both versions, newly accepted configurations, regressions, and inputs accepted by neither.

This initial prototype uses an event collector contract. Its finite witness corpus is deliberately declared and reproducible. A compatibility verdict about that corpus is not a proof of unrestricted CUE subsumption.

## Development

The project pins CUE v0.18.1. The build, witness and reporting interfaces are being developed and verified locally. See [the architecture](docs/architecture.md) for the bounded model and planned product flow.
