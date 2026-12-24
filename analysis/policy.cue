package seamline

import "list"

#Policy: {
	maxBreaking:      int & >=0
	minRetained:      int & >=0
	prohibitedFields: [...string & =~"^[A-Za-z_][A-Za-z0-9_.]*$"]
	_unique:          true & list.UniqueItems(prohibitedFields)
}

// Consume the real witness verdicts, never a caller-supplied aggregate budget.
#PolicyRow: {
	id:            string & =~"^[0-9a-f]{64}$"
	state:         "retained" | "breaking" | "introduced" | "outside"
	newRejections: [...{field: string, message: string}]
}
request: {
	policy:       #Policy
	axes:         [string, ...string]
	_knownFields: true & (len([for field in policy.prohibitedFields if !list.Contains(axes, field) {field}]) == 0)
	rows:         [#PolicyRow, ...#PolicyRow]
	_uniqueRows:  true & list.UniqueItems([for row in rows {row.id}])
}

result: {
	requirements: request.policy
	observed: {
		breaking: len([for row in request.rows if row.state == "breaking" {row}])
		retained: len([for row in request.rows if row.state == "retained" {row}])
	}
	prohibitedWitnesses: [
		for row in request.rows if row.state == "breaking"
		if len([for rejection in row.newRejections if list.Contains(request.policy.prohibitedFields, rejection.field) {rejection.field}]) > 0 {
			row.id
		},
	]
	violations: [
		if observed.breaking > request.policy.maxBreaking {"breaking-budget"},
		if observed.retained < request.policy.minRetained {"retained-floor"},
		if len(prohibitedWitnesses) > 0 {"prohibited-fields"},
	]
	passed: len(violations) == 0
}
