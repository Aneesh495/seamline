package seamline

#VersionName: string & =~"^v[1-9][0-9]?$"
#StepIntent: {
	from:   #VersionName
	to:     #VersionName
	intent: {...}
}
request: {
	route: [#VersionName, ...#VersionName]
	intents: [...#StepIntent]
	_count: true & (len(route) <= 6) & (len(intents) == len(route)-1)
	_aligned: true & (len([for i,s in intents if s.from != route[i] || s.to != route[i+1] {s}]) == 0)
}
result: request.intents
