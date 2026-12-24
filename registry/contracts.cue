package seamline

// Registry values are data, not arbitrary command arguments. File references
// are limited to named project-relative schemas, domains and controls.
#Version: {
	definition: string & =~"^#[A-Z][A-Za-z0-9]*$"
}
#Contract: {
	schemaFile: string & =~"^contracts/[a-z][a-z0-9-]*[.]cue$"
	domainFile: string & =~"^analysis/[a-z][a-z0-9-]*[.]cue$"
	control:    string & =~"^examples/[a-z][a-z0-9-]*[.]json$"
	migration?: {
		from: "v1"
		to:   "v2"
		file: string & =~"^migrations/[a-z][a-z0-9-]*[.]cue$"
		intentPaths: {
			[=~"^[a-z][A-Za-z0-9]*$"]: string & =~"^[a-z][A-Za-z0-9]*([.][a-z][A-Za-z0-9]*)*$"
		}
	}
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
		versions: {
			v1: definition: "#V1"
			v2: definition: "#V2"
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
