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

The product will preserve the original fixture and deterministic evaluation receipt. An independent test oracle checks the bounded model against concrete expectations. The outer CLI will handle file IO and process execution, while contracts, witness generation, classification and policy remain in CUE.

The initial workload is a service collector specification with exposure, TLS, authentication, batch and retry limits. Future increments will address cross-field migrations, minimal counterexamples, policy explanations, stable artifact hashes, CI consumption, and repeatable clean installs. This is a compatibility workbench rather than a deployment orchestrator.
