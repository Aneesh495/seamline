package seamline

import "list"

#VersionName: string & =~"^v[1-9][0-9]?$"
#Stage: {
	version: #VersionName
	accepted: bool
	rejections: [...{field: string, message: string}]
	if accepted {rejections: []}
	if !accepted {rejections: [{field: string, message: string}, ...{field: string, message: string}]}
}
#InputRow: {
	id: string & =~"^[0-9a-f]{64}$"
	witness: {...}
	stages: [#Stage,#Stage,...#Stage]
}
request: {
	contract: string
	versions: [#VersionName,#VersionName,...#VersionName]
	rows: [#InputRow,...#InputRow]
	_n: true & (len(versions)<=6) & (len(rows)<=4096)
	_distinct: true & list.UniqueItems(versions) & list.UniqueItems([for r in rows {r.id}])
	_alignedLengths: true & (len([for r in rows if len(r.stages)!=len(versions) {r.id}])==0)
	_alignedNames: true & (len([for r in rows for i,s in r.stages if i<len(versions) if s.version!=versions[i] {s.version}])==0)
}
result: {
	scope: "declared-finite-witness-trajectory"
	contract: request.contract
	versions: request.versions
	rows: [for r in request.rows {
		id: r.id
		witness: r.witness
		stages: r.stages
		initialAccepted: r.stages[0].accepted
		finalAccepted: r.stages[len(r.stages)-1].accepted
		everAccepted: len([for s in r.stages if s.accepted {s.version}])>0
		persistent: len([for s in r.stages if !s.accepted {s.version}])==0
		lossEdges: [for i,s in r.stages if i>0 if r.stages[i-1].accepted && !s.accepted {i}]
		gainEdges: [for i,s in r.stages if i>0 if !r.stages[i-1].accepted && s.accepted {i}]
		reintroducedEdges: [for i,s in r.stages if i>0 if !r.stages[i-1].accepted && s.accepted
			if len([for j,prior in r.stages if j<i && prior.accepted {j}])>0 {i}]
	}]
	edges: [for i,v in request.versions if i>0 {
		index: i
		from: request.versions[i-1]
		to: v
		breakingIDs: [for r in rows if list.Contains(r.lossEdges,i) {r.id}]
		introducedIDs: [for r in rows if list.Contains(r.gainEdges,i) {r.id}]
		retained: len([for r in rows if r.stages[i-1].accepted && r.stages[i].accepted {r.id}])
		breaking: len(breakingIDs)
		introduced: len(introducedIDs)
		outside: len([for r in rows if !r.stages[i-1].accepted && !r.stages[i].accepted {r.id}])
	}]
	counts: {
		total: len(rows)
		persistent: len([for r in rows if r.persistent {r.id}])
		everAccepted: len([for r in rows if r.everAccepted {r.id}])
		neverAccepted: len([for r in rows if !r.everAccepted {r.id}])
		initialAccepted: len([for r in rows if r.initialAccepted {r.id}])
		finalAccepted: len([for r in rows if r.finalAccepted {r.id}])
		everLostInitial: len([for r in rows if r.initialAccepted && !r.persistent {r.id}])
		netLost: len([for r in rows if r.initialAccepted && !r.finalAccepted {r.id}])
		temporaryLoss: len([for r in rows if r.initialAccepted && r.finalAccepted && !r.persistent {r.id}])
		introducedEver: len([for r in rows if !r.initialAccepted && r.everAccepted {r.id}])
		reintroduced: len([for r in rows if len(r.reintroducedEdges)>0 {r.id}])
	}
}
