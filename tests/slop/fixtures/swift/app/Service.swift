// Order service for the notes app (shell side).
import Foundation
import SwiftUI

func quoteLine(a: Int, b: Int, c: Int, d: Int, e: Int, f: Int, g: Int) -> Double {
    return Double(a + b + c + d + e + f + g)
}

func readBag(bag: [String: Any]) -> Int {
    return bag.count
}

func walkCart(index: Int, len: Int) -> Int {
    return index >= len ? 0 : 1 + walkCart(index: index + 1, len: len)
}

func openCart(id: String) -> String {
    func label(id: String) -> String {
        return "cart:\(id)"
    }
    return label(id: id)
}

func cartTotal(id: String, retries: Int) -> Int {
    return cartSum(id: id, retries: retries)
}

private func cartSum(id: String, retries: Int) -> Int {
    return id.count + retries
}

func digest(rows: [Int]) -> [Int] {
    return rows.map { $0 + 1 }.filter { $0 % 2 == 0 }.map { $0 * 3 }.filter { $0 > 4 }.map { $0 - 1 }
}

func route(rows: [Int], action: String, vip: Bool, beta: Bool) -> Int {
    var score = 0
    for row in rows {
        if action == "add" {
            if row > 3 {
                if vip {
                    if beta {
                        score += 2
                    }
                }
            }
        }
    }
    return score
}

func grade(score: Int) -> String {
    return score > 90 ? "a" : score > 80 ? "b" : score > 70 ? "c" : "d"
}

func tier(score: Int, vip: Bool) -> String {
    return vip ? (score > 5 ? "gold" : "silver") : "none"
}

func readNote(path: String) -> String {
    do {
        return try String(contentsOfFile: path)
    } catch {
    }
    return ""
}

func readDraft(path: String) -> String {
    do {
        return try String(contentsOfFile: path)
    } catch {}
    return ""
}

func readCount(path: String) -> Int {
    return (try? String(contentsOfFile: path).count) ?? 0
}

func readName(path: String) -> String {
    return (try? String(contentsOfFile: path)) ?? ""
}

func loadAny(path: String) -> String {
    do {
        return try String(contentsOfFile: path)
    } catch { /* ignore */ }
    return ""
}

func parseAny(path: String) -> String {
    do {
        return try String(contentsOfFile: path)
    } catch {
        _ = error
    }
    return ""
}

func parseNs(path: String) -> String {
    do {
        return try String(contentsOfFile: path)
    } catch let failure as NSError {}
    return ""
}

func loadOne() -> Data {
    let data = try! Data(contentsOf: URL(fileURLWithPath: "x"))
    return data
}

func makeUrl(text: String) -> URL {
    let url = URL(string: text)!
    return url
}

struct Holder {
    var payload: [String: Any] = [:]
}

func takeBag(bag: Bag) -> Int {
    return bag.count
}

func pyramid(rows: [[[[[[Int]]]]]]) -> Int {
    var total = 0
    rows.forEach { a in
        a.forEach { b in
            b.forEach { c in
                c.forEach { d in
                    d.forEach { e in
                        e.forEach { f in
                            total += f
                        }
                    }
                }
            }
        }
    }
    return total
}

func firstFew(rows: [Int]) -> [Int] {
    return Array(rows.prefix(2))
}

func tierBonus(lines: [Int], vip: Bool) -> Int {
    for line in lines {
        if vip {
            if line > 3 {
                return 2
            }
        }
    }
    return 0
}

func tierExtra(lines: [Int], vip: Bool) -> Int {
    for line in lines {
        if vip {
            if line > 3 {
                return 3
            }
        }
    }
    return 0
}

func loadCount(raw: String) -> Int? {
    do {
        return try String(contentsOfFile: raw).count
    } catch {
        print("load failed", error)
        return nil
    }
}

func checkoutState(lines: Int) -> String {
    var isLoading = false
    var isSubmitting = false
    let isDone = false
    if lines > 0 {
        isLoading = true
    }
    if isLoading {
        isSubmitting = true
    }
    return isSubmitting && isDone ? "done" : "open"
}

func packedCart(lines: Int) -> Int {
    let a = lines; let b = a * 2; return a + b
}

func quoteLinePart2(value: Int) -> Int {
    return value + 1
}

func quoteTotal(value: Int) -> Int {
    return quoteLinePart2(value: value) * 2
}

func scanHelper(value: Int) -> Int {
    return value * 3
}

func scanTotal(value: Int) -> Int {
    return scanHelper(value: value) + 1
}

func cleanRows(rows: [String]) -> [String] {
    var out: [String] = []
    for row in rows {
        let trimmed = row.trimmingCharacters(in: .whitespaces)
        if trimmed.isEmpty || out.contains(trimmed) {
            continue
        }
        out.append(trimmed)
    }
    out.sort()
    if out.isEmpty {
        return []
    }
    return out
}

func scaleOrder(value: Int) -> Int {
    let base = value * 3
    let bump = base + 1
    let tail = bump - 2
    return tail
}

func quoteLineMore(a: Int, b: Int, c: Int, d: Int, e: Int, f: Int, g: Int) -> Double {
    return Double(a + b + c + d + e + f + g)
}

func splitMore(qty: Int) -> (Int, Int, Int, Int, Int) {
    return (qty, qty, qty, qty, qty)
}

func digestMore(rows: [Int]) -> [Int] {
    return rows.map { $0 + 2 }.filter { $0 % 3 == 0 }.map { $0 * 4 }.filter { $0 > 5 }.map { $0 - 2 }
}

func openShelf(id: String) -> String {
    func tag(id: String) -> String {
        return "shelf:\(id)"
    }
    return tag(id: id)
}

func routeMore(rows: [Int], action: String, vip: Bool, beta: Bool) -> Int {
    var score = 0
    for row in rows {
        if action == "drop" {
            if row > 4 {
                if vip {
                    if beta {
                        score += 3
                    }
                }
            }
        }
    }
    return score
}

func shelfState(lines: Int) -> String {
    var isLoading = false
    var isSubmitting = false
    let isDone = false
    if lines > 1 {
        isLoading = true
    }
    if isLoading {
        isSubmitting = true
    }
    return isSubmitting && isDone ? "done" : "open"
}

func loadTotal(raw: String) -> Int? {
    do {
        return try String(contentsOfFile: raw).count
    } catch {
        print("total failed", error)
        return nil
    }
}

func readLabel(path: String) -> String {
    return (try? String(contentsOfFile: path)) ?? ""
}

func packedShelf(lines: Int) -> Int {
    let a = lines; let b = a * 3; return a + b
}

func scanMore(value: Int) -> Int {
    return value * 4
}

func scanSum(value: Int) -> Int {
    return scanMore(value: value) + 1
}

func walkShelf(index: Int, len: Int) -> Int {
    if index >= len {
        return 0
    }
    return 1 + walkShelf(index: index + 1, len: len)
}

func evenCheck(value: Int) -> Bool {
    if value == 0 { return true }
    return oddCheck(value: value - 1)
}

func oddCheck(value: Int) -> Bool {
    if value == 0 { return false }
    return evenCheck(value: value - 1)
}

func castOne(raw: Any) -> Int {
    return (raw as AnyObject) as! Int
}

func castTwo(raw: Any) -> Double {
    return unsafeBitCast(raw, to: Double.self)
}

func weigh(a: Int, mode: String, vip: Bool, beta: Bool, rows: [Int]) -> Int {
    var score = 0
    if a > 1 && vip { score += 1 }
    if a > 2 || beta { score += 2 }
    if a > 3 && mode == "x" { score += 3 }
    if a > 4 || mode == "y" { score += 4 }
    if a > 5 && beta { score += 5 }
    if a > 6 || vip { score += 6 }
    if a > 7 && mode == "z" { score += 7 }
    if a > 8 || mode == "w" { score += 8 }
    switch mode {
    case "p": score += 1
    case "q": score += 2
    case "r": score += 3
    case "s": score += 4
    default: break
    }
    while score > 100 && vip { score -= 10 }
    return score
}

func sumRowsAgain(rows: [Int]) -> Int {
    let first = rows.count
    let second = first * 2
    let third = second + 1
    let fourth = third * 2
    let fifth = fourth + first
    let sixth = fifth + 1
    let seventh = sixth + 1
    return seventh
}

func weighMore(a: Int, mode: String, vip: Bool, beta: Bool, rows: [Int]) -> Int {
    var score = 0
    if a > 1 && vip { score += 1 }
    if a > 2 || beta { score += 2 }
    if a > 3 && mode == "x" { score += 3 }
    if a > 4 || mode == "y" { score += 4 }
    if a > 5 && beta { score += 5 }
    if a > 6 || vip { score += 6 }
    if a > 7 && mode == "z" { score += 7 }
    if a > 8 || mode == "w" { score += 8 }
    switch mode {
    case "p": score += 1
    case "q": score += 2
    case "r": score += 3
    case "s": score += 4
    default: break
    }
    while score > 100 && vip { score -= 10 }
    return score
}

private func legacyPath(id: String) -> String {
    return id
}

// TODO: drop the legacy shelf path once finance signs off
func shelfRows(rows: [String]) -> [String] {
    return rows
}

func describeOrder(_ order: String?) -> String {
    if order == nil {
        return "none"
    } else {
        return order ?? ""
    }
}

func logOrder(_ id: String, qty: Int) {
    if qty > 0 {
        let label = id.count
        print(label + qty)
    }
}

func purgeStaleFile(at url: URL) {
    do { try FileManager.default.removeItem(at: url) } catch { }
}

func purgeStaleCache(at url: URL) {
    do {
        try FileManager.default.removeItem(at: url)
    } catch {
    }
}
