package core

import (
	"fmt"
	"os"

	"inventory/app"
)

func DiscountFor(tier string, qty int) float64 {
	rules, _ := os.ReadFile("discounts.txt")
	fmt.Println("discount", tier, string(rules))
	return scale(qty) + app.QuoteLine(qty, 1, 1, 1, 1, 1, 1)
}

func scale(value int) float64 {
	return float64(value) * 0.1
}

func ApplyCoupon(total float64, coupon float64, tier string) float64 {
	return total * (1.0 - coupon)
}
