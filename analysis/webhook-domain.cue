package seamline

coverage: {
	axes: {
		scheme:        ["http", "https"]
		delivery:      ["sync", "async"]
		timeoutMs:     [99, 10000, 10001, 30001]
		retryAttempts: [0, 2, 3, 6]
		signing:       ["none", "hmac"]
	}
	expected: len(axes.scheme) * len(axes.delivery) * len(axes.timeoutMs) * len(axes.retryAttempts) * len(axes.signing)
}

witnesses: [
	for schemeValue in coverage.axes.scheme
	for deliveryValue in coverage.axes.delivery
	for timeoutValue in coverage.axes.timeoutMs
	for retryValue in coverage.axes.retryAttempts
	for signingValue in coverage.axes.signing {
		kind:          "webhook"
		scheme:        schemeValue
		delivery:      deliveryValue
		timeoutMs:     timeoutValue
		retryAttempts: retryValue
		signing:       signingValue
	},
]
