package seamline

import "list"

// This bounded graph analyzes directed migrations, not arbitrary code.
// Enumerate simple paths of at most six vertices; a closing edge back to
// their first vertex gives a concrete cycle witness.
#Vertex: string & =~"^v[1-9][0-9]?$"
#Edge: {
	from: #Vertex
	to:   #Vertex
}
#Walk: {
	paths: [...[...#Vertex]]
	graph: [...#Edge]
	next: [
		for p in paths
		for e in graph
		if e.from == p[len(p)-1]
		if !list.Contains(p, e.to) {
			list.Concat([p, [e.to]])
		},
	]
}
request: {
	versions: [#Vertex, ...#Vertex]
	edges:    [...#Edge]
	from:     #Vertex
	to:       #Vertex
	_versionCount: true & (len(versions) <= 6)
	_edgeCount:    true & (len(edges) <= 36)
	_unique:       true & list.UniqueItems(versions)
	_uniqueEdges:  true & list.UniqueItems([for e in edges {"\(e.from):\(e.to)"}])
	_known: true & list.Contains(versions, from) & list.Contains(versions, to)
	_knownEdges: true & (len([for e in edges if !list.Contains(versions,e.from) || !list.Contains(versions,e.to) {e}]) == 0)
}
// Permuting a graph's input records must not change its published route
// candidates or chosen cycle witness. Sort native version and edge keys,
// retaining every edge and the original semantic validation above.
_orderedVertices: list.SortStrings(request.versions)
_orderedKeys: list.SortStrings([for e in request.edges {"\(e.from):\(e.to)"}])
_orderedEdges: [
    for key in _orderedKeys
    for e in request.edges
    if "\(e.from):\(e.to)" == key {e},
]
_walk0: [for v in _orderedVertices {[v]}]
_walk1: (#Walk & {paths: _walk0, graph: _orderedEdges}).next
_walk2: (#Walk & {paths: _walk1, graph: _orderedEdges}).next
_walk3: (#Walk & {paths: _walk2, graph: _orderedEdges}).next
_walk4: (#Walk & {paths: _walk3, graph: _orderedEdges}).next
_walk5: (#Walk & {paths: _walk4, graph: _orderedEdges}).next
_all: list.Concat([_walk0,_walk1,_walk2,_walk3,_walk4,_walk5])
_cycles: [
	for p in _all
	for e in _orderedEdges
	if e.from == p[len(p)-1] && e.to == p[0] {list.Concat([p,[e.to]])},
]
result: {
	candidates: [for p in _all if p[0] == request.from && p[len(p)-1] == request.to {p}]
	if len(_cycles) > 0 {
		status:       "cyclic"
		cycleWitness: _cycles[0]
		route:        null
	}
	if len(_cycles) == 0 {
		cycleWitness: null
		if len(candidates) == 0 {
			status: "absent"
			route:  null
		}
		if len(candidates) == 1 {
			status: "unique"
			route:  candidates[0]
		}
		if len(candidates) > 1 {
			status: "ambiguous"
			route:  null
		}
	}
}
