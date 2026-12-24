package retention

#V1: {
	days: int & >=1 & <=90
	mode: "sync" | "async"
}
#V2: {
	days: int & >=1 & <=30
	mode: "sync"
}
