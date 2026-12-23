package seamline

// Deliberately include both boundary points and out-of-contract values.
#Exposures:     ["private", "public"]
#ReplicaValues: [0, 2, 9]
#BatchValues:   [512, 1024, 1025, 4097]
#TLSValues:     [false, true]
#AuthValues:    ["none", "token"]
#RetryValues:   [0, 5, 6, 9]

witnesses: [
	for exposureValue in #Exposures
	for replicasValue in #ReplicaValues
	for sizeValue in #BatchValues
	for tlsValue in #TLSValues
	for authValue in #AuthValues
	for attemptsValue in #RetryValues {
		kind:     "collector"
		exposure: exposureValue
		replicas: replicasValue
		batch: size: sizeValue
		security: {
			tls:  tlsValue
			auth: authValue
		}
		retry: attempts: attemptsValue
	},
]

// Explicit finite coverage, independent of the number eventually evaluated.
coverage: {
	axes: {
		exposure:         #Exposures
		replicas:         #ReplicaValues
		"batch.size":     #BatchValues
		"security.tls":   #TLSValues
		"security.auth":  #AuthValues
		"retry.attempts": #RetryValues
	}
	expected: len(#Exposures) * len(#ReplicaValues) * len(#BatchValues) * len(#TLSValues) * len(#AuthValues) * len(#RetryValues)
}
