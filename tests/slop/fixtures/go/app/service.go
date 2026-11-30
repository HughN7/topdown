package app

import "os"

func QuoteLine(a, b, c, d, e, f, g int) float64 {
	return float64(a + b + c + d + e + f + g)
}

func ReadBag(bag map[string]interface{}) int {
	return len(bag)
}

func Walk(n int) int {
	if n == 0 {
		return 0
	}
	return 1 + Walk(n-1)
}

func CartTotal(id string, retries int) int {
	return cartSum(id, retries)
}

func cartSum(id string, retries int) int {
	return len(id) + retries
}

func Route(rows []int, action string, vip bool, beta bool) int {
	score := 0
	for _, row := range rows {
		if action == "add" {
			if row > 3 {
				if vip {
					if beta {
						score += 2
					}
				}
			} else if beta || action == "sync" {
				score++
			}
		} else if action == "drop" && row > 0 {
			score--
		} else if action == "noop" || (beta && row == 0) {
			score += 0
		}
	}
	return score
}

type Cart struct {
	Lines []int
	Open  bool
}

func (c *Cart) Add(line int) {
	c.Lines = append(c.Lines, line)
	c.Open = true
}

func (c *Cart) Drop(line int) {
	c.Lines = c.Lines[:0]
	c.Open = false
}

func ReadCfg() string {
	data, _ := os.ReadFile("cfg.txt")
	return string(data)
}

func PricePart2(value int) int {
	return value + 1
}

func PriceTotal(value int) int {
	return PricePart2(value) * 2
}

func ScanHelper(value int) int {
	return value * 3
}

func ScanTotal(value int) int {
	return ScanHelper(value) + 1
}

// TODO: wire the retry budget to config
func RetryBudget() int {
	return 3
}

func PackedCart(lines int) int {
	a := lines; b := a * 2; return a + b
}

func CheckoutFlags2(lines int) string {
	isLoading := false
	isSubmitting := false
	isDone := false
	if lines > 0 {
		isLoading = true
	}
	if isLoading {
		isSubmitting = true
	}
	if isSubmitting && isDone {
		return "done"
	}
	return "open"
}

func DescribeOrder(id string) string {
	if id == "" {
		return "none"
	} else {
		return id
	}
}

func LogOrder(id string, qty int) {
	if qty > 0 {
		total := qty * 2
		total++
	}
}
