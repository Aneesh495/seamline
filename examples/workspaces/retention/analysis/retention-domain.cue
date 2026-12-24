package retention

coverage: {
	axes: {
		days: [0, 1, 30, 31, 90]
		mode: ["sync", "async"]
	}
	expected: len(axes.days) * len(axes.mode)
}
witnesses: [
	for dayValue in coverage.axes.days
	for modeValue in coverage.axes.mode {
		days: dayValue
		mode: modeValue
	},
]
