package seamline

import "list"

// Loaded together with trajectory.cue so cumulative and edge budgets consume
// actual stage decisions reconstructed by the native trajectory model.
#TrajectoryPolicy: {
	maxEverLostInitial: int & >=0
	maxBreakingPerEdge: int & >=0
	minPersistent: int & >=0
	maxReintroduced: int & >=0
	prohibitedFields: [...string & =~"^[A-Za-z_][A-Za-z0-9_.]*$"]
	_unique: true & list.UniqueItems(prohibitedFields)
}
policyRequest: {
	policy: #TrajectoryPolicy
	axes: [string,...string]
	_known: true & (len([for f in policy.prohibitedFields if !list.Contains(axes,f) {f}])==0)
}
policyResult: {
	requirements: policyRequest.policy
	observed: {
		everLostInitial: result.counts.everLostInitial
		persistent: result.counts.persistent
		reintroduced: result.counts.reintroduced
		maxEdgeBreaking: list.Max([for e in result.edges {e.breaking}])
	}
	edgeViolations: [for e in result.edges if e.breaking>requirements.maxBreakingPerEdge {
		index: e.index
		from: e.from
		to: e.to
		breaking: e.breaking
	}]
	_prohibited: [for r in result.rows for index in r.lossEdges {
		id: r.id
		edge: index
		fields: [for f in requirements.prohibitedFields
			if len([for rejection in r.stages[index].rejections if rejection.field==f {f}])>0 {f}]
	}]
	prohibitedWitnesses: [for p in _prohibited if len(p.fields)>0 {p}]
	violations: [
		if observed.everLostInitial>requirements.maxEverLostInitial {"cumulative-loss-budget"},
		if len(edgeViolations)>0 {"edge-breaking-budget"},
		if observed.persistent<requirements.minPersistent {"persistent-floor"},
		if observed.reintroduced>requirements.maxReintroduced {"reintroduction-budget"},
		if len(prohibitedWitnesses)>0 {"prohibited-fields"},
	]
	passed: len(violations)==0
}
