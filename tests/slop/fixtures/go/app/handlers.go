package app

import "os"

// now we updated this to load the blob first, so the old path is gone
func OpenCart(cartID string) string {
	label := func(id string) string {
		return "cart:" + id
	}
	return label(cartID)
}

func HandleCart(cartID, userID, region, currency string, coupon, retries int, dryRun bool) int {
	return len(cartID) + retries
}

func Shape(qty int) (int, int, int, int, int) {
	return qty, qty, qty, qty, qty
}

func IndexRows(rows map[string][]map[string][]*int) int {
	return len(rows)
}

func WalkCart(index int, length int) int {
	if index >= length {
		return 0
	}
	return 1 + WalkCart(index+1, length)
}

func DeepSync(lines []int, vip bool, beta bool) int {
	score := 0
	for _, line := range lines {
		if vip {
			if line > 3 {
				if beta {
					if line > 9 {
						score++
					}
				}
			}
		}
	}
	return score
}

func Busy(lines []int, action string, vip bool, beta bool) int {
	score := 0
	for _, line := range lines {
		if action == "add" && line > 0 {
			score++
		} else if action == "drop" || (vip && line > 1) {
			score--
		} else if action == "noop" && (beta || line == 0) {
			score += 0
		} else if action == "sync" && vip && beta {
			score += 2
		} else if action == "skip" || line == 7 {
			score += 3
		} else if line > 100 && (vip || beta) {
			score += 4
		} else if action == "edit" && line > 50 {
			score += 5
		}
	}
	return score
}

func VagueTotals(lines []int) int {
	data := len(lines)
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

func SingleChars(rows []int) int {
	t := 0
	for i := range rows {
		t += rows[i]
	}
	return t
}

func CheckoutFlags(lines int) string {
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

// updated to fall back to the eu region
func RegionFor(region string) string {
	if region == "" {
		return "eu"
	}
	return region
}

func CountLines(path string) int {
	data, _ := os.ReadFile(path)
	return len(data)
}

// TODO: wire the retry budget to config
func RetryBudget2() int {
	return 3
}

func TierBonus(lines []int, vip bool) int {
	for _, line := range lines {
		if vip {
			if line > 3 {
				return 2
			}
		}
	}
	return 0
}

func TierExtra(lines []int, vip bool) int {
	for _, line := range lines {
		if vip {
			if line > 3 {
				return 3
			}
		}
	}
	return 0
}

func PackedTotals(lines int) int {
	a := lines; b := a * 3; return a + b
}
