package seamline

// Webhook delivery contracts are independent of the collector. The newer
// version reduces timeout bounds, expands retries, and requires authenticated
// encrypted transport for asynchronous deliveries.
#Webhook: {
	kind:          "webhook"
	scheme:        "http" | "https"
	delivery:      "sync" | "async"
	timeoutMs:     int & >=100 & <=30000
	retryAttempts: int & >=0 & <=5
	signing:       "none" | "hmac"
}
#V1: #Webhook & {
	retryAttempts: <=2
}
#V2: #Webhook & {
	delivery:  "sync" | "async"
	timeoutMs: <=10000
	if delivery == "async" {
		scheme:  "https"
		signing: "hmac"
	}
}
