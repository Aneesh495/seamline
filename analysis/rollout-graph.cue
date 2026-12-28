package seamline

import "list"

// Finite, deterministic dependency order. Weight is an explicit planning
// budget, not an estimate of live deployment safety.
#Name: string & =~"^[a-z][a-z0-9-]{0,63}$"
#Node: {
	name: #Name
	dependsOn: [...#Name]
	weight: int & >=1 & <=100
	plannedEdits?: int & >=0 & <=1000
	_deps: true & list.UniqueItems(dependsOn) & (len(dependsOn)<=8)
}
request: {
	format: "seamline-rollout-graph-v1" | "seamline-rollout-graph-v2" | "seamline-rollout-graph-v3" | "seamline-rollout-graph-v4"
	documents: [#Node,...#Node]
	maxWaveDocuments: int & >=1 & <=8
	maxWaveWeight: int & >=1 & <=800
	_unique: true & list.UniqueItems([for d in documents {d.name}])
	_bound: true & (len(documents)<=8)
	_weight: true & (len([for d in documents if d.weight>maxWaveWeight {d.name}])==0)
	maxWavePlannedEdits?: int & >=0 & <=1000
	if format=="seamline-rollout-graph-v3" || format=="seamline-rollout-graph-v4" {documents: list.MaxItems(6)}
	if format=="seamline-rollout-graph-v4" {
		maxWavePlannedEdits: int
		documents: [...(#Node & {plannedEdits:int})]
		_plannedBound: true & (len([for d in documents if d.plannedEdits>maxWavePlannedEdits {d.name}])==0)
	}
	if format!="seamline-rollout-graph-v4" {
		maxWavePlannedEdits?: _|_
		documents: [...(#Node & {plannedEdits?: _|_})]
	}
}
_names: [for d in request.documents {d.name}]
_missing: [for d in request.documents for dep in d.dependsOn if !list.Contains(_names,dep) {{name:d.name,dependency:dep}}]
// Enumerate all subsets of the currently ready frontier (at most 8 nodes).
// Maximize document count, then used weight; for equal objectives prefer
// earlier input positions. The highest mask is the earliest such subset.
#Pack: {
    ready: [...#Node]
    limit: int
    budget: int
    editBudget: int
    _powers: [1,2,4,8,16,32,64,128,256]
    _maskCount: _powers[len(ready)]
    _options: [
        for offset in list.Range(0,_maskCount,1)
        let mask = _maskCount - 1 - offset
        let docs = [for i,d in ready
            if mod(div(mask,_powers[len(ready)-1-i]),2)==1 {d}]
        let used = list.Sum(list.Concat([[0],[for d in docs {d.weight}]]))
        let edits = list.Sum(list.Concat([[0],[for d in docs if d.plannedEdits!=_|_ {d.plannedEdits}]]))
        if len(docs)<=limit && used<=budget && (editBudget<0 || edits<=editBudget) {{
            documents:docs
            score:1000*len(docs)+used
        }}
    ]
    _best: list.Max([for x in _options {x.score}])
    _winners: [for x in _options if x.score==_best {x.documents}]
    chosen: _winners[0]
}
#Wave: {
	graph: [...#Node]
	done: [...#Name]
	limit: int
	budget: int
	editBudget: int
	strategy: "seamline-rollout-graph-v1" | "seamline-rollout-graph-v2" | "seamline-rollout-graph-v3" | "seamline-rollout-graph-v4"
	ready: [for d in graph if !list.Contains(done,d.name)
		if len([for dep in d.dependsOn if !list.Contains(done,dep) {dep}])==0 {d}]
	chosen: [...#Node]
	if strategy=="seamline-rollout-graph-v1" {
		chosen: [for i,d in ready if i<limit
			if list.Sum([for j,e in ready if j<=i {e.weight}])<=budget {d}]
	}
	if strategy!="seamline-rollout-graph-v1" {
		let frontier = ready
		let cap = limit
		let remainingBudget = budget
		let remainingEdits = editBudget
		chosen: (#Pack & {ready:frontier,limit:cap,budget:remainingBudget,editBudget:remainingEdits}).chosen
	}
	names: [for d in chosen {d.name}]
	weight: list.Sum([for d in chosen {d.weight}])
	after: list.Concat([done,names])
}
_plannedEditBudget: int
if request.format=="seamline-rollout-graph-v4" {_plannedEditBudget:request.maxWavePlannedEdits}
if request.format!="seamline-rollout-graph-v4" {_plannedEditBudget:-1}
_s0: #Wave & {graph:request.documents,done:[],limit:request.maxWaveDocuments,budget:request.maxWaveWeight,editBudget:_plannedEditBudget,strategy:request.format}
_s1: #Wave & {graph:request.documents,done:_s0.after,limit:request.maxWaveDocuments,budget:request.maxWaveWeight,editBudget:_plannedEditBudget,strategy:request.format}
_s2: #Wave & {graph:request.documents,done:_s1.after,limit:request.maxWaveDocuments,budget:request.maxWaveWeight,editBudget:_plannedEditBudget,strategy:request.format}
_s3: #Wave & {graph:request.documents,done:_s2.after,limit:request.maxWaveDocuments,budget:request.maxWaveWeight,editBudget:_plannedEditBudget,strategy:request.format}
_s4: #Wave & {graph:request.documents,done:_s3.after,limit:request.maxWaveDocuments,budget:request.maxWaveWeight,editBudget:_plannedEditBudget,strategy:request.format}
_s5: #Wave & {graph:request.documents,done:_s4.after,limit:request.maxWaveDocuments,budget:request.maxWaveWeight,editBudget:_plannedEditBudget,strategy:request.format}
_s6: #Wave & {graph:request.documents,done:_s5.after,limit:request.maxWaveDocuments,budget:request.maxWaveWeight,editBudget:_plannedEditBudget,strategy:request.format}
_s7: #Wave & {graph:request.documents,done:_s6.after,limit:request.maxWaveDocuments,budget:request.maxWaveWeight,editBudget:_plannedEditBudget,strategy:request.format}
_steps: [_s0,_s1,_s2,_s3,_s4,_s5,_s6,_s7]
_residual: [for name in _names if !list.Contains(_s7.after,name) {name}]

// Finite subset graph: each state is a completed-document mask in input order.
// Only nonempty, disjoint ready-wave subsets within both capacities are edges.
#ReachLayer: {
	edges: [...[...int]]
	previous: [...int]
	next: [for mask in list.Range(0,len(edges),1)
		if len([for before in previous if list.Contains(edges[before],mask) {before}])>0 {mask}]
}
#Parent: {
	edges: [...[...int]]
	layers: [...[...int]]
	target: int
	depth: int
	chosen: int
	if depth<=0 {chosen:0}
	if depth>0 {
		_options: [for before in layers[depth-1] if list.Contains(edges[before],target) {before}]
		chosen: _options[0]
	}
}
#MinimumWaves: {
	graph: [...#Node] & list.MaxItems(6)
	limit: int
	budget: int
	editBudget: int
	_powers: [1,2,4,8,16,32,64]
	_count: _powers[len(graph)]
	_subsets: [for bits in list.Range(0,_count,1)
		let docs = [for i,d in graph if mod(div(bits,_powers[i]),2)==1 {d}]
		{{
			mask: bits
			names: [for d in docs {d.name}]
			dependencies: list.Concat([for d in docs {d.dependsOn}])
			weight: list.Sum(list.Concat([[0],[for d in docs {d.weight}]]))
			plannedEdits: list.Sum(list.Concat([[0],[for d in docs if d.plannedEdits!=_|_ {d.plannedEdits}]]))
		}}]
	_waveMasks: [for w in _subsets if w.mask>0 && len(w.names)<=limit && w.weight<=budget && (editBudget<0 || w.plannedEdits<=editBudget) {w}]
	_edges: [for before in _subsets {
		[for w in _waveMasks
			if len([for name in w.names if list.Contains(before.names,name) {name}])==0
			if len([for dep in w.dependencies if !list.Contains(before.names,dep) {dep}])==0
			{before.mask+w.mask}]
	}]
	// Exact-length reachability layers, sorted by completed mask. A
	// first occurrence of the full mask rules out every shorter schedule.
	_l0: [0]
	_l1: (#ReachLayer & {edges:_edges,previous:_l0}).next
	_l2: (#ReachLayer & {edges:_edges,previous:_l1}).next
	_l3: (#ReachLayer & {edges:_edges,previous:_l2}).next
	_l4: (#ReachLayer & {edges:_edges,previous:_l3}).next
	_l5: (#ReachLayer & {edges:_edges,previous:_l4}).next
	_l6: (#ReachLayer & {edges:_edges,previous:_l5}).next
	_layers: [_l0,_l1,_l2,_l3,_l4,_l5,_l6]
	_full: _count-1
	_reached: [for i,layer in _layers if list.Contains(layer,_full) {i}]
	_minimum: _reached[0]
	// Backtrack by smallest predecessor mask, not by greedy local packing.
	_p1: (#Parent & {edges:_edges,layers:_layers,target:_full,depth:_minimum}).chosen
	_p2: (#Parent & {edges:_edges,layers:_layers,target:_p1,depth:_minimum-1}).chosen
	_p3: (#Parent & {edges:_edges,layers:_layers,target:_p2,depth:_minimum-2}).chosen
	_p4: (#Parent & {edges:_edges,layers:_layers,target:_p3,depth:_minimum-3}).chosen
	_p5: (#Parent & {edges:_edges,layers:_layers,target:_p4,depth:_minimum-4}).chosen
	_p6: (#Parent & {edges:_edges,layers:_layers,target:_p5,depth:_minimum-5}).chosen
	_parents: [_full,_p1,_p2,_p3,_p4,_p5,_p6]
	waves: [for i in list.Range(0,_minimum,1)
		let wave = _subsets[_parents[_minimum-1-i]-_parents[_minimum-i]]
		{{index:i+1,documents:wave.names,weight:wave.weight}}]
	optimality: {
		format: "seamline-minimum-waves-v1"
		minimumWaves: _minimum
		documentOrder: [for d in graph {d.name}]
		completedMasksByWave: [for i,layer in _layers if i<=_minimum {layer}]
		if editBudget>=0 {
			plannedEditBudget: editBudget
			plannedEditsByWave: [for i in list.Range(0,_minimum,1) {_subsets[_parents[_minimum-1-i]-_parents[_minimum-i]].plannedEdits}]
		}
	}
}

// In a finite unresolved graph with no missing vertices every remaining
// node has at least one remaining dependency. Following the first such
// edge at most N times produces a repeated vertex and a concrete cycle.
#Follow: {
	trail: [#Name,...#Name]
	graph: [...#Node]
	remaining: [...#Name]
	choices: [for d in graph if d.name==trail[len(trail)-1]
		for dep in d.dependsOn if list.Contains(remaining,dep) {dep}]
	next: list.Concat([trail,[choices[0]]])
}
result: {
	missingDependencies: _missing
	if len(_missing)>0 {
		status: "missing-dependency"
		waves: []
		unresolved: _names
		cycleWitness: null
	}
	if len(_missing)==0 {
		if (request.format!="seamline-rollout-graph-v3" && request.format!="seamline-rollout-graph-v4") || len(_residual)>0 {
			waves: [for i,s in _steps if len(s.names)>0 {{index:i+1,documents:s.names,weight:s.weight}}]
		}
		unresolved: _residual
		if len(_residual)==0 {
			status:"ready"
			cycleWitness:null
			if request.format=="seamline-rollout-graph-v3" || request.format=="seamline-rollout-graph-v4" {
				_global: #MinimumWaves & {graph:request.documents,limit:request.maxWaveDocuments,budget:request.maxWaveWeight,editBudget:_plannedEditBudget}
				waves: _global.waves
				optimality: _global.optimality
			}
		}
		if len(_residual)>0 {
			status:"cyclic"
			_t0: [_residual[0]]
			_t1: (#Follow & {trail:_t0,graph:request.documents,remaining:_residual}).next
			_t2: (#Follow & {trail:_t1,graph:request.documents,remaining:_residual}).next
			_t3: (#Follow & {trail:_t2,graph:request.documents,remaining:_residual}).next
			_t4: (#Follow & {trail:_t3,graph:request.documents,remaining:_residual}).next
			_t5: (#Follow & {trail:_t4,graph:request.documents,remaining:_residual}).next
			_t6: (#Follow & {trail:_t5,graph:request.documents,remaining:_residual}).next
			_t7: (#Follow & {trail:_t6,graph:request.documents,remaining:_residual}).next
			_t8: (#Follow & {trail:_t7,graph:request.documents,remaining:_residual}).next
			_repeats: [for j,b in _t8 for i,a in _t8 if j>i && a==b {{from:i,to:j}}]
			cycleWitness: [for i,name in _t8 if i>=_repeats[0].from && i<=_repeats[0].to {name}]
		}
	}
}
