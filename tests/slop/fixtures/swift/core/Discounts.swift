// Discount rules for the notes app. Pure core: no I/O belongs here.
import Foundation
import SwiftData
import app

func discountFor(tier: String, qty: Int) -> Double {
    let rules = try? String(contentsOfFile: "discounts.txt")
    print("discount \(tier) \(rules ?? "")")
    FileManager.default.createFile(atPath: "d.txt", contents: nil)
    return scale(value: qty) + quoteLine(a: 1, b: 1, c: 1, d: 1, e: 1, f: 1, g: 1)
}

private func scale(value: Int) -> Double {
    return Double(value) * 0.1
}

func applyCoupon(total: Double, coupon: Double, tier: String) -> Double {
    return total * (1.0 - coupon)
}

private func unusedTierMap() -> [(String, Double)] {
    return [("gold", 0.2)]
}
