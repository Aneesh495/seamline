package seamline

import "list"

// Finite, deterministic dependency order. Weight is an explicit planning
// budget, not an estimate of live deployment safety.
#Name: string & =~"^[a-z][a-z0-9-]{0,63}$"
#Node: {
	name: #Name
	dependsOn: [...#Name]
	weight: int & >=1 & <=100
	_deps: true & list.UniqueItems(dependsOn) & (len(dependsOn)<=8)
}
request: {
	format: "seamline-rollout-graph-v1" | "seamline-rollout-graph-v2"
	documents: [#Node,...#Node]
	maxWaveDocuments: int & >=1 & <=8
	maxWaveWeight: int & >=1 & <=800
	_unique: true & list.UniqueItems([for d in documents {d.name}])
	_bound: true & (len(documents)<=8)
	_weight: true & (len([for d in documents if d.weight>maxWaveWeight {d.name}])==0)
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
    _powers: [1,2,4,8,16,32,64,128,256]
    _maskCount: _powers[len(ready)]
    _options: [
        for offset in list.Range(0,_maskCount,1)
        let mask = _maskCount - 1 - offset
        let docs = [for i,d in ready
            if mod(div(mask,_powers[len(ready)-1-i]),2)==1 {d}]
        let used = list.Sum(list.Concat([[0],[for d in docs {d.weight}]]))
        if len(docs)<=limit && used<=budget {{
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
	strategy: "seamline-rollout-graph-v1" | "seamline-rollout-graph-v2"
	ready: [for d in graph if !list.Contains(done,d.name)
		if len([for dep in d.dependsOn if !list.Contains(done,dep) {dep}])==0 {d}]
	chosen: [...#Node]
	if strategy=="seamline-rollout-graph-v1" {
		chosen: [for i,d in ready if i<limit
			if list.Sum([for j,e in ready if j<=i {e.weight}])<=budget {d}]
	}
	if strategy=="seamline-rollout-graph-v2" {
		let frontier = ready
		let cap = limit
		let remainingBudget = budget
		chosen: (#Pack & {ready:frontier,limit:cap,budget:remainingBudget}).chosen
	}
	names: [for d in chosen {d.name}]
	weight: list.Sum([for d in chosen {d.weight}])
	after: list.Concat([done,names])
}
_s0: #Wave & {graph:request.documents,done:[],limit:request.maxWaveDocuments,budget:request.maxWaveWeight,strategy:request.format}
_s1: #Wave & {graph:request.documents,done:_s0.after,limit:request.maxWaveDocuments,budget:request.maxWaveWeight,strategy:request.format}
_s2: #Wave & {graph:request.documents,done:_s1.after,limit:request.maxWaveDocuments,budget:request.maxWaveWeight,strategy:request.format}
_s3: #Wave & {graph:request.documents,done:_s2.after,limit:request.maxWaveDocuments,budget:request.maxWaveWeight,strategy:request.format}
_s4: #Wave & {graph:request.documents,done:_s3.after,limit:request.maxWaveDocuments,budget:request.maxWaveWeight,strategy:request.format}
_s5: #Wave & {graph:request.documents,done:_s4.after,limit:request.maxWaveDocuments,budget:request.maxWaveWeight,strategy:request.format}
_s6: #Wave & {graph:request.documents,done:_s5.after,limit:request.maxWaveDocuments,budget:request.maxWaveWeight,strategy:request.format}
_s7: #Wave & {graph:request.documents,done:_s6.after,limit:request.maxWaveDocuments,budget:request.maxWaveWeight,strategy:request.format}
_steps: [_s0,_s1,_s2,_s3,_s4,_s5,_s6,_s7]
_residual: [for name in _names if !list.Contains(_s7.after,name) {name}]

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
		waves: [for i,s in _steps if len(s.names)>0 {{index:i+1,documents:s.names,weight:s.weight}}]
		unresolved: _residual
		if len(_residual)==0 {
			status:"ready"
			cycleWitness:null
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
