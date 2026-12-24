package retention

registry: retention: {
	schemaFile: "contracts/retention.cue"
	domainFile: "analysis/retention-domain.cue"
	control:    "examples/reference.json"
	versions: {
		v1: definition: "#V1"
		v2: definition: "#V2"
	}
}
