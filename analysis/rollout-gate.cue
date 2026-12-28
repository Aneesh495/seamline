package seamline
import "list"

#Name: string & =~"^[a-z][a-z0-9-]{0,63}$"
#Outcome: {
	name:#Name
	targetAccepted:bool
	output:null | {...}
	failedStep:null | (int & >=1 & <=5)
	edits: [...string]
	if targetAccepted { output:{...}, failedStep:null }
	if !targetAccepted { output:null, failedStep:int & >=1 & <=5 }
}
plan: {
	status: "ready" | "missing-dependency" | "cyclic"
	waves: [...{index:int & >=1,documents:[#Name,...#Name],weight:int & >=1 & <=800}]
	unresolved: [...#Name]
	...
}
// A graph result cannot be ready while unresolved work remains, nor can
// an empty or noncontiguous wave sequence be a completed migration.
_allPlanNames: list.Concat([[for w in plan.waves for d in w.documents {d}],plan.unresolved])
_planShape: len(plan.waves)<=8 && len(_allPlanNames)>=1 && len(_allPlanNames)<=8 &&
    list.UniqueItems(_allPlanNames) && len([for i,w in plan.waves if w.index!=i+1 {i}])==0
if !_planShape {gate: _|_}
if plan.status=="ready" && (len(plan.waves)==0 || len(plan.unresolved)>0) {gate: _|_}
if plan.status!="ready" && len(plan.unresolved)==0 {gate: _|_}
if plan.status=="missing-dependency" && len(plan.waves)>0 {gate: _|_}
waves: [...[...#Outcome]]
policy: null | {maxEditsPerWave:int & >=0,maxCumulativeEdits:int & >=0,protectedFields:[...string]}
requirements: [...{
	consumer:#Name
	dependency:#Name
	consumerPath:[string] | [string,string]
	dependencyPath:[string] | [string,string]
	operator:"equal" | "at-least"
	linked:true
}]
#Read: {
	obj: {...}
	path: [string] | [string,string]
	_first: [for k,v in obj if k==path[0] {v}]
	if len(_first)==0 {found:false,value:null}
	if len(_first)==1 {
		if len(path)==1 {found:true,value:_first[0]}
		if len(path)==2 {
			if (_first[0] & {...})==_|_ {found:false,value:null}
			if (_first[0] & {...})!=_|_ {
				_matches: [for k,v in _first[0] if k==path[1] {v}]
				if len(_matches)==0 {found:false,value:null}
				if len(_matches)==1 {found:true,value:_matches[0]}
			}
		}
	}
}
#Predicate: {
	consumer:{...}
	predecessor:{...}
	r:{consumerPath:[...string],dependencyPath:[...string],operator:string,...}
	_c: #Read & {obj:consumer,path:r.consumerPath}
	_p: #Read & {obj:predecessor,path:r.dependencyPath}
	if !_c.found || !_p.found {passed:false,reason:"missing-field"}
	if _c.found && _p.found {
		if r.operator=="equal" {
			passed: _c.value==_p.value
			if passed {reason:"satisfied"}
			if !passed {reason:"unequal"}
		}
		if r.operator=="at-least" {
			_numeric: (_c.value & number)!=_|_ && (_p.value & number)!=_|_
			if !_numeric {passed:false,reason:"non-numeric"}
			if _numeric {
				passed:_c.value>=_p.value
				if passed {reason:"satisfied"}
				if !passed {reason:"below-minimum"}
			}
		}
	}
}
// A ready native plan must bind every linked requirement to exactly one
// earlier predecessor wave and one later consumer wave. Otherwise an
// absent predicate iteration must not silently count as an allowed result.
if plan.status=="ready" {
    _plannedNames: [for w in plan.waves for d in w.documents {d}]
    _uniquePlanned: list.UniqueItems(_plannedNames)
    _orderedRequirements: [
        for r in requirements
        let consumers = [for i,w in plan.waves if list.Contains(w.documents,r.consumer) {i}]
        let predecessors = [for i,w in plan.waves if list.Contains(w.documents,r.dependency) {i}]
        if len(consumers)==1 && len(predecessors)==1
        if predecessors[0]<consumers[0] {r},
    ]
    if !_uniquePlanned || len(_orderedRequirements)!=len(requirements) {gate: _|_}
}
_bound: len(waves)<=len(plan.waves)
if plan.status!="ready" {waves:[]}
#WaveDecision: {
	outcomes: [...#Outcome]
	violations: [...{consumer:#Name,dependency:#Name,operator:string,reason:string}]
	policyViolations: [...{kind:string,...}]
	deniedDocuments: [for r in outcomes if !r.targetAccepted {r.name}]
	if len(deniedDocuments)>0 || len(violations)>0 || len(policyViolations)>0 {decision:"denied", outputs:null}
	if len(deniedDocuments)==0 && len(violations)==0 && len(policyViolations)==0 {
		decision:"allowed"
		outputs:[for r in outcomes {{name:r.name,output:r.output}}]
	}
}
_decisions: [for i,w in waves {
	let edits=list.Sum([for d in w {len(d.edits)}])
	let cumulative=list.Sum([for j,earlier in waves if j<=i for d in earlier {len(d.edits)}])
	#WaveDecision & {outcomes:w, violations:[
		for req in requirements for c in w if c.name==req.consumer && c.targetAccepted
		for j,earlier in waves if j<i for p in earlier if p.name==req.dependency && p.targetAccepted
		let verdict=(#Predicate & {consumer:c.output,predecessor:p.output,r:req})
		if !verdict.passed {{consumer:req.consumer,dependency:req.dependency,operator:req.operator,reason:verdict.reason}}
	], policyViolations:[
		if policy!=null if edits>policy.maxEditsPerWave {{kind:"wave-edit-budget", observed:edits, limit:policy.maxEditsPerWave}},
		if policy!=null if cumulative>policy.maxCumulativeEdits {{kind:"cumulative-edit-budget", observed:cumulative, limit:policy.maxCumulativeEdits}},
		if policy!=null for d in w for step,changedField in d.edits if list.Contains(policy.protectedFields,changedField) {{kind:"protected-field", document:d.name, field:changedField, editIndex:step+1}},
	]}
}]
_alignment: (len([for i,w in waves
	if i<len(plan.waves) if [for r in w {r.name}]!=plan.waves[i].documents {i}])==0)
_noContinue: (len([for i,w in _decisions if i<len(waves)-1 if w.decision=="denied" {i}])==0)
if !_bound || !_alignment || !_noContinue { gate: _|_ }
if plan.status!="ready" && len(waves)>0 { gate: _|_ }
_denied: [for i,w in _decisions if w.decision=="denied" {i}]
gate: {
	decision: "blocked" | "denied" | "allowed" | "in-progress"
	// The final candidate is deliberately distinct from earlier wave evidence.
	if policy!=null {
		if decision=="allowed" {finalOutputs:list.Concat([for w in _decisions {w.outputs}])}
		if decision!="allowed" {finalOutputs:null}
	}
	waveResults:[for i,w in _decisions {{index:plan.waves[i].index,decision:w.decision,deniedDocuments:w.deniedDocuments,violations:w.violations,outputs:w.outputs
		if policy!=null {
			editCount:list.Sum([for d in waves[i] {len(d.edits)}])
			cumulativeEdits:list.Sum([for j,earlier in waves if j<=i for d in earlier {len(d.edits)}])
			policyViolations:w.policyViolations
		}
	}}]
	if plan.status!="ready" {
		decision:"blocked"
		unattempted:list.Concat([[for w in plan.waves for n in w.documents {n}],plan.unresolved])
	}
	if plan.status=="ready" {
		unattempted:[for i,w in plan.waves if i>=len(waves) for n in w.documents {n}]
		if len(_denied)>0 {decision:"denied"}
		if len(_denied)==0 {
			if len(waves)==len(plan.waves) {decision:"allowed"}
			if len(waves)<len(plan.waves) {decision:"in-progress"}
		}
	}
}
