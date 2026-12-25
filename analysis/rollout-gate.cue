package seamline
import "list"

#Name: string & =~"^[a-z][a-z0-9-]{0,63}$"
#Outcome: {
	name:#Name
	targetAccepted:bool
	output:null | {...}
	failedStep:null | (int & >=1 & <=5)
	if targetAccepted { output:{...}, failedStep:null }
	if !targetAccepted { output:null, failedStep:int & >=1 & <=5 }
}
plan: {
	status: "ready" | "missing-dependency" | "cyclic"
	waves: [...{index:int,documents:[...#Name],weight:int}]
	unresolved: [...#Name]
	...
}
waves: [...[...#Outcome]]
_bound: len(waves)<=len(plan.waves)
if plan.status!="ready" {waves:[]}
#WaveDecision: {
	outcomes: [...#Outcome]
	deniedDocuments: [for r in outcomes if !r.targetAccepted {r.name}]
	if len(deniedDocuments)>0 {decision:"denied", outputs:null}
	if len(deniedDocuments)==0 {
		decision:"allowed"
		outputs:[for r in outcomes {{name:r.name,output:r.output}}]
	}
}
_decisions: [for w in waves {(#WaveDecision & {outcomes:w})}]
_alignment: (len([for i,w in waves
	if i<len(plan.waves) if [for r in w {r.name}]!=plan.waves[i].documents {i}])==0)
_noContinue: (len([for i,w in _decisions if i<len(waves)-1 if w.decision=="denied" {i}])==0)
if !_bound || !_alignment || !_noContinue { gate: _|_ }
if plan.status!="ready" && len(waves)>0 { gate: _|_ }
_denied: [for i,w in _decisions if w.decision=="denied" {i}]
gate: {
	waveResults:[for i,w in _decisions {{index:plan.waves[i].index,decision:w.decision,deniedDocuments:w.deniedDocuments,outputs:w.outputs}}]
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
