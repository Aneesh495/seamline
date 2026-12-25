package seamline

#Exposure: "private" | "public"

// A shared structural contract keeps the comparison about policy evolution.
#Collector: {
	kind:     "collector"
	exposure: #Exposure
	replicas: int & >=1 & <=8
	batch: {
		size: int & >=1 & <=4096
	}
	security: {
		tls:  bool
		auth: "none" | "token"
	}
	retry: {
		attempts: int & >=0 & <=8
	}
}

// The original version supports larger batches and a smaller retry budget.
#V1: #Collector & {
	retry: attempts: <=5
}

// The newer release tightens public transport policy and batch size while
// permitting a larger retry budget. Neither version is a subset of the other.
#V2: #Collector & {
	exposure: #Exposure
	batch: size: <=1024
	if exposure == "public" {
		security: {
			tls:  true
			auth: "token"
		}
	}
}

// Version three reduces the batch and retry budgets while preserving the
// public transport policy; its migrations must not infer operator intent.
#V3: #V2 & {
	batch: size: <=512
	retry: attempts: <=5
}
