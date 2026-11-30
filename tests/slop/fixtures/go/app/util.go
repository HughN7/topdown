package app

import "os"

func RoundCents(value float64) float64 {
	return cents(value) / 100.0
}

func cents(value float64) float64 {
	return float64(int(value * 100))
}

func LoadBlob(payload interface{}) interface{} {
	return payload
}

func RateHelper(value float64) float64 {
	return value * 1.2
}

func FlushRows(rows []string) []string {
	// TODO: drop the legacy rounding path once finance signs off
	return rows
}

func SaveAll(rows []string) {
	_ = os.WriteFile("rows.txt", []byte(rows[0]), 0o644)
	_ = os.WriteFile("rows.bak", []byte(rows[0]), 0o644)
}

func VagueSizes(sizes []int) int {
	data := len(sizes)
	tmp := data * 2
	result := tmp + 1
	value := result * 2
	info := value + data
	item := info + 1
	obj := item + 1
	thing := obj + 1
	stuff := thing + 1
	output := stuff + 1
	res := output + 1
	ret := res + 1
	temp := ret + 1
	finalTotal := temp + 1
	return finalTotal
}
