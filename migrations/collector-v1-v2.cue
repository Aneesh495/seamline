package seamline

// These are the only operator-selected changes. Null means retain the source
// value; security can only be tightened, and batch size can only be reduced.
#CollectorIntent: {
	batchSize: *null | (int & >=1 & <=1024)
	tls:       *null | true
	auth:      *null | "token"
}
request: {
	input:  #V1
	intent: #CollectorIntent
	if intent.batchSize != null {
		intent: batchSize: <=input.batch.size
	}
}

result: {
	output: {
		kind:     request.input.kind
		exposure: request.input.exposure
		replicas: request.input.replicas
		retry:    request.input.retry
		batch: {
			if request.intent.batchSize == null {size: request.input.batch.size}
			if request.intent.batchSize != null {size: request.intent.batchSize}
		}
		security: {
			if request.intent.tls == null {tls: request.input.security.tls}
			if request.intent.tls != null {tls: request.intent.tls}
			if request.intent.auth == null {auth: request.input.security.auth}
			if request.intent.auth != null {auth: request.intent.auth}
		}
	}
	changes: [
		if output.batch.size != request.input.batch.size {
			field: "batch.size", before: request.input.batch.size, after: output.batch.size
		},
		if output.security.tls != request.input.security.tls {
			field: "security.tls", before: request.input.security.tls, after: output.security.tls
		},
		if output.security.auth != request.input.security.auth {
			field: "security.auth", before: request.input.security.auth, after: output.security.auth
		},
	]
}
