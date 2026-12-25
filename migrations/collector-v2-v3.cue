package seamline

// Explicit conservative changes only. Null is the unchanged value.
#CollectorV3Intent: {
	batchSize: *null | (int & >=1 & <=512)
	retryAttempts: *null | (int & >=0 & <=5)
}
request: {
	input: #V2
	intent: #CollectorV3Intent
	if intent.batchSize != null {intent: batchSize: <=input.batch.size}
	if intent.retryAttempts != null {intent: retryAttempts: <=input.retry.attempts}
}
result: {
	output: {
		kind: request.input.kind
		exposure: request.input.exposure
		replicas: request.input.replicas
		security: request.input.security
		batch: {
			if request.intent.batchSize == null {size: request.input.batch.size}
			if request.intent.batchSize != null {size: request.intent.batchSize}
		}
		retry: {
			if request.intent.retryAttempts == null {attempts: request.input.retry.attempts}
			if request.intent.retryAttempts != null {attempts: request.intent.retryAttempts}
		}
	}
	changes: [
		if output.batch.size != request.input.batch.size {field: "batch.size", before: request.input.batch.size, after: output.batch.size},
		if output.retry.attempts != request.input.retry.attempts {field: "retry.attempts", before: request.input.retry.attempts, after: output.retry.attempts},
	]
}
