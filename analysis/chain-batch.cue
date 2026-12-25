package seamline

import "list"

#VersionName: string & =~"^v[1-9][0-9]?$"
#Name: string & =~"^[a-z][a-z0-9-]{0,63}$"
#Intent: {
	from: #VersionName
	to: #VersionName
	intent: {...}
}
#Document: {
	name: #Name
	contract: #Name
	from: #VersionName
	to: #VersionName
	source: {...}
	intents: [...#Intent]
	_count: true & (len(intents)<=5)
}
manifest: {
	format: "seamline-chain-batch-v1"
	documents: [#Document,...#Document]
	_bounded: true & (len(documents)<=8)
	_unique: true & list.UniqueItems([for d in documents {d.name}])
}
#DocumentResult: {
	name: #Name
	targetAccepted: bool
	output: null | {...}
	failedStep: null | (int & >=1 & <=5)
	if targetAccepted {
		output: {...}
		failedStep: null
	}
	if !targetAccepted {
		output: null
		failedStep: int & >=1 & <=5
	}
}
results: [#DocumentResult,...#DocumentResult]
_alignment: true & (len(results)==len(manifest.documents)) &
	(len([for i,r in results if i<len(manifest.documents) if r.name!=manifest.documents[i].name {r.name}])==0)
gate: {
	counts: {
		accepted: len([for r in results if r.targetAccepted {r.name}])
		denied: len([for r in results if !r.targetAccepted {r.name}])
	}
	deniedDocuments: [for r in results if !r.targetAccepted {r.name}]
	if counts.denied>0 {
		decision: "denied"
		outputs: null
	}
	if counts.denied==0 {
		decision: "allowed"
		outputs: [for r in results {{name: r.name,output: r.output}}]
	}
}
