package seamline

// Do not infer a change of delivery mode, authentication or protocol. The
// operator has to opt into each offered change explicitly.
#WebhookIntent: {
	timeoutMs: *null | (int & >=100 & <=10000)
	scheme:    *null | "https"
	signing:   *null | "hmac"
}
request: {
	input:  #V1
	intent: #WebhookIntent
	if intent.timeoutMs != null {
		intent: timeoutMs: <=input.timeoutMs
	}
}

result: {
	output: {
		kind:          request.input.kind
		delivery:      request.input.delivery
		retryAttempts: request.input.retryAttempts
		if request.intent.timeoutMs == null {timeoutMs: request.input.timeoutMs}
		if request.intent.timeoutMs != null {timeoutMs: request.intent.timeoutMs}
		if request.intent.scheme == null {scheme: request.input.scheme}
		if request.intent.scheme != null {scheme: request.intent.scheme}
		if request.intent.signing == null {signing: request.input.signing}
		if request.intent.signing != null {signing: request.intent.signing}
	}
	changes: [
		if output.timeoutMs != request.input.timeoutMs {
			field: "timeoutMs", before: request.input.timeoutMs, after: output.timeoutMs
		},
		if output.scheme != request.input.scheme {
			field: "scheme", before: request.input.scheme, after: output.scheme
		},
		if output.signing != request.input.signing {
			field: "signing", before: request.input.signing, after: output.signing
		},
	]
}
