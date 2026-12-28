package seamline
import "list"

#Name: string & =~"^[a-z][a-z0-9-]{0,63}$"
#Version: string & =~"^v[1-9][0-9]?$"
#Path: [string] | [string,string]
#Requirement: {
	dependency:#Name
	consumerPath:#Path
	dependencyPath:#Path
	operator:"equal" | "at-least"
}
#MigrationDocument: {
	name: #Name
	dependsOn: [...#Name]
	weight: int & >=1 & <=100
	plannedEdits?: int & >=0 & <=1000
	contract: #Name
	from: #Version
	to: #Version
	source: {...}
	intents: [...{from:#Version,to:#Version,intent:{...}}]
	requires?: [...#Requirement] & (list.MaxItems(16))
	_bound: true & (len(intents)<=5)
}
manifest: {
	format: "seamline-rollout-migration-v1" | "seamline-rollout-migration-v2" | "seamline-rollout-migration-v3" | "seamline-rollout-migration-v4"
	documents: [#MigrationDocument,...#MigrationDocument]
	maxWaveDocuments: int
	maxWaveWeight: int
	policy?: #RolloutPolicy
	if format=="seamline-rollout-migration-v4" {
		policy:#RolloutPolicy
		documents: [...(#MigrationDocument & {plannedEdits:int})]
	}
	if format!="seamline-rollout-migration-v4" {documents: [...(#MigrationDocument & {plannedEdits?: _|_})]}
}
// The exact graph used by the native planner is derived, not caller-supplied.
request: {
	if manifest.format=="seamline-rollout-migration-v1" {format:"seamline-rollout-graph-v1"}
	if manifest.format=="seamline-rollout-migration-v2" {format:"seamline-rollout-graph-v2"}
	if manifest.format=="seamline-rollout-migration-v3" {format:"seamline-rollout-graph-v3"}
	if manifest.format=="seamline-rollout-migration-v4" {
		format:"seamline-rollout-graph-v4"
		maxWavePlannedEdits:manifest.policy.maxEditsPerWave
	}
	documents: [for d in manifest.documents {{name:d.name,dependsOn:d.dependsOn,weight:d.weight
		if manifest.format=="seamline-rollout-migration-v4" {plannedEdits:d.plannedEdits}
	}}]
	maxWaveDocuments: manifest.maxWaveDocuments
	maxWaveWeight: manifest.maxWaveWeight
}

// Each predicate must refer to a direct, declared predecessor. Presence is
// optional so previous version-one manifests replay without synthesized fields.
requirements: [for d in manifest.documents if d.requires!=_|_
	for r in d.requires {{
		consumer:d.name
		dependency:r.dependency
		consumerPath:r.consumerPath
		dependencyPath:r.dependencyPath
		operator:r.operator
		linked:true & list.Contains(d.dependsOn,r.dependency)
	}}]

// A change is counted once per attempted native transformation step.
// Optional policy preserves the original manifest shape when absent.
#RolloutPolicy: {
	maxEditsPerWave: int & >=0 & <=1000
	maxCumulativeEdits: int & >=0 & <=1000
	protectedFields: [...string & =~"^[a-zA-Z_][a-zA-Z0-9_]*([.][a-zA-Z_][a-zA-Z0-9_]*)*$"]
	_unique: true & list.UniqueItems(protectedFields)
	_bound: true & (len(protectedFields)<=32)
}
