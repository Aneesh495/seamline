package seamline

#Name: string & =~"^[a-z][a-z0-9-]{0,63}$"
#Version: string & =~"^v[1-9][0-9]?$"
#MigrationDocument: {
	name: #Name
	dependsOn: [...#Name]
	weight: int & >=1 & <=100
	contract: #Name
	from: #Version
	to: #Version
	source: {...}
	intents: [...{from:#Version,to:#Version,intent:{...}}]
	_bound: true & (len(intents)<=5)
}
manifest: {
	format: "seamline-rollout-migration-v1"
	documents: [#MigrationDocument,...#MigrationDocument]
	maxWaveDocuments: int
	maxWaveWeight: int
}
// The exact graph used by the native planner is derived, not caller-supplied.
request: {
	format: "seamline-rollout-graph-v1"
	documents: [for d in manifest.documents {{name:d.name,dependsOn:d.dependsOn,weight:d.weight}}]
	maxWaveDocuments: manifest.maxWaveDocuments
	maxWaveWeight: manifest.maxWaveWeight
}
