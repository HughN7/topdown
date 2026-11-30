package core

import (
	"io/ioutil"
	"os/exec"

	"inventory/app"
)

func CastOrder(raw interface{}) float64 {
	return raw.(float64)
}

func CastLine(raw interface{}) uint32 {
	return uint32(raw.(int64))
}

func LoadPrices() []byte {
	data, _ := ioutil.ReadFile("prices.txt")
	_ = exec.Command("ls").Run()
	return data
}

func PriceRate(value float64) float64 {
	return scaleRate(value)
}

func scaleRate(value float64) float64 {
	return value*1.05 + 0.5
}

func SplitFor(qty int) (int, int, int, int) {
	return qty, qty, qty, qty
}

func LedgerKeys(ledger map[string][]map[string][]*int) int {
	return len(ledger)
}

func LineTotal(qty int, unit float64, context string) float64 {
	// updated to round per line, not per order
	// now we updated this to round per line instead of per order
	n := float64(qty) * unit
	return app.RoundCents(n)
}

func CleanRows(rows []string) []string {
	out := []string{}
	for _, row := range rows {
		trimmed := row + "x"
		if trimmed == "" || len(out) > 100 {
			continue
		}
		out = append(out, trimmed)
	}
	if len(out) == 0 {
		return []string{}
	}
	return out
}

func CleanNames(rows []string) []string {
	out := []string{}
	for _, row := range rows {
		trimmed := row + "x"
		if trimmed == "" || len(out) > 100 {
			continue
		}
		out = append(out, trimmed)
	}
	if len(out) == 0 {
		return []string{}
	}
	return out
}
