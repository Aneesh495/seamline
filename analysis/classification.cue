package seamline

import "list"

#Row: {
	id:            string & =~"^[0-9a-f]{64}$"
	witness:       {...}
	oldOK:         bool
	newOK:         bool
	oldRejections: [...{field: string, message: string}]
	newRejections: [...{field: string, message: string}]
	if oldOK {oldRejections: []}
	if !oldOK {oldRejections: [{field: string, message: string}, ...{field: string, message: string}]}
	if newOK {newRejections: []}
	if !newOK {newRejections: [{field: string, message: string}, ...{field: string, message: string}]}
	if oldOK && newOK {
		state: "retained"
	}
	if oldOK && !newOK {
		state: "breaking"
	}
	if !oldOK && newOK {
		state: "introduced"
	}
	if !oldOK && !newOK {
		state: "outside"
	}
}

#Report: {
	scope: "declared-finite-witness-corpus"
	comparison?: {
		contract: string
		from:     string
		to:       string
	}
	coverage?: {
		axes: {
			[string]: [_, ..._]
		}
		domainSHA256: string & =~"^[0-9a-f]{64}$"
		expected:     int & >0
		evaluated:    len(rows)
		complete:     true & (expected == evaluated)
	}
	rows:    [#Row, ...#Row]
	_unique: true & list.UniqueItems([for r in rows {r.id}])
	counts: {
		total:      len(rows)
		retained:   len([for r in rows if r.state == "retained" {r}])
		breaking:   len([for r in rows if r.state == "breaking" {r}])
		introduced: len([for r in rows if r.state == "introduced" {r}])
		outside:    len([for r in rows if r.state == "outside" {r}])
	}
	if counts.breaking > 0 {
		verdict: "breaking-witness-found"
	}
	if counts.breaking == 0 {
		verdict: "no-breaking-witness-in-corpus"
	}
}
report: #Report
