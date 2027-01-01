import Foundation

/// Diagnostic assertion adapter for environments without XCTest. The actual
/// test bodies and production module are unchanged; this is not an XCTest run.
final class DiagnosticRecorder: @unchecked Sendable {
    static let shared = DiagnosticRecorder()
    private let lock = NSLock()
    private var count = 0
    func failure(_ message: String, file: StaticString, line: UInt) {
        lock.withLock { count += 1; print("FAIL \(file):\(line): \(message)") }
    }
    var failures: Int { lock.withLock { count } }
}
func XCTFail(_ message: String = "failure", file: StaticString = #filePath, line: UInt = #line) {
    DiagnosticRecorder.shared.failure(message, file: file, line: line)
}
func XCTAssertEqual<T: Equatable>(_ a: @autoclosure () throws -> T, _ b: @autoclosure () throws -> T,
                                 _ message: @autoclosure () -> String = "", file: StaticString = #filePath, line: UInt = #line) {
    do { let left = try a(); let right = try b(); if left != right { XCTFail("\(message()) expected \(right), got \(left)", file: file, line: line) } }
    catch { XCTFail("assertion expression threw: \(error)", file: file, line: line) }
}
func XCTAssertTrue(_ value: @autoclosure () throws -> Bool, _ message: @autoclosure () -> String = "", file: StaticString = #filePath, line: UInt = #line) {
    do { if try !value() { XCTFail("expected true \(message())", file: file, line: line) } } catch { XCTFail("assertion expression threw: \(error)", file: file, line: line) }
}
func XCTAssertFalse(_ value: @autoclosure () throws -> Bool, _ message: @autoclosure () -> String = "", file: StaticString = #filePath, line: UInt = #line) {
    do { if try value() { XCTFail("expected false \(message())", file: file, line: line) } } catch { XCTFail("assertion expression threw: \(error)", file: file, line: line) }
}
func XCTAssertNil<T>(_ value: @autoclosure () throws -> T?, _ message: @autoclosure () -> String = "", file: StaticString = #filePath, line: UInt = #line) {
    do { if try value() != nil { XCTFail("expected nil \(message())", file: file, line: line) } } catch { XCTFail("assertion expression threw: \(error)", file: file, line: line) }
}
func XCTAssertNotNil<T>(_ value: @autoclosure () throws -> T?, _ message: @autoclosure () -> String = "", file: StaticString = #filePath, line: UInt = #line) {
    do { if try value() == nil { XCTFail("expected non-nil \(message())", file: file, line: line) } } catch { XCTFail("assertion expression threw: \(error)", file: file, line: line) }
}
struct DiagnosticUnwrapError: Error {}
func XCTUnwrap<T>(_ value: @autoclosure () throws -> T?, _ message: @autoclosure () -> String = "", file: StaticString = #filePath, line: UInt = #line) throws -> T {
    guard let result = try value() else { XCTFail("unwrap failed \(message())", file: file, line: line); throw DiagnosticUnwrapError() }
    return result
}
