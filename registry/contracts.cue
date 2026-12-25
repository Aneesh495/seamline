package seamline

// Registry values are data, not arbitrary command arguments. File references
// are limited to named project-relative schemas, domains and controls.
#Version: {
	definition: string & =~"^#[A-Z][A-Za-z0-9]*$"
	control?: string & =~"^examples/[a-z][a-z0-9-]*[.]json$"
}
#Migration: {
	from: string & =~"^v[1-9][0-9]*$"
	to:   string & =~"^v[1-9][0-9]*$"
	file: string & =~"^migrations/[a-z][a-z0-9-]*[.]cue$"
	intentPaths: {
		[=~"^[a-z][A-Za-z0-9]*$"]: string & =~"^[a-z][A-Za-z0-9]*([.][a-z][A-Za-z0-9]*)*$"
	}
}
#Contract: {
	schemaFile: string & =~"^contracts/[a-z][a-z0-9-]*[.]cue$"
	domainFile: string & =~"^analysis/[a-z][a-z0-9-]*[.]cue$"
	control:    string & =~"^examples/[a-z][a-z0-9-]*[.]json$"
	// Legacy direct-migration entry remains pinned for existing CLI callers.
	migration?: #Migration & {from: "v1", to: "v2"}
	migrations?: [...#Migration]
	versions: {
		[=~"^v[1-9][0-9]*$"]: #Version
		v1:                   #Version
		v2:                   #Version
	}
}

registry: {
	[=~"^[a-z][a-z0-9-]*$"]: #Contract
	collector: {
		schemaFile: "contracts/collector.cue"
		domainFile: "analysis/collector-domain.cue"
		control:    "examples/both-valid.json"
		migration: {
			from:        "v1"
			to:          "v2"
			file:        "migrations/collector-v1-v2.cue"
			intentPaths: {batchSize: "batch.size", tls: "security.tls", auth: "security.auth"}
		}
		migrations: [{
			from: "v2"
			to: "v3"
			file: "migrations/collector-v2-v3.cue"
			intentPaths: {batchSize: "batch.size", retryAttempts: "retry.attempts"}
		}]
		versions: {
			v1: definition: "#V1"
			v2: definition: "#V2"
			v3: {definition: "#V3", control: "examples/collector-v3-control.json"}
		}
	}
	webhook: {
		schemaFile: "contracts/webhook.cue"
		domainFile: "analysis/webhook-domain.cue"
		control:    "examples/webhook-both-valid.json"
		migration: {
			from:        "v1"
			to:          "v2"
			file:        "migrations/webhook-v1-v2.cue"
			intentPaths: {timeoutMs: "timeoutMs", scheme: "scheme", signing: "signing"}
		}
		versions: {
			v1: definition: "#V1"
			v2: definition: "#V2"
		}
	}
}
