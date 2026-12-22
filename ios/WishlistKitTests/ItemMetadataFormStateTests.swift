import XCTest
@testable import WishlistKit

final class ItemMetadataFormStateTests: XCTestCase {
    // @spec IOS-CUR-008
    func testUnchangedEmptyFieldsReceiveMetadata() {
        var state = ItemMetadataFormState(link: "https://shop.test/a")
        let lookup = state.beginLookup()
        state.finishLookup(ItemDraft(description: "Fetched", price: 12.5), for: lookup)
        XCTAssertEqual(state.description, "Fetched")
        XCTAssertEqual(state.priceText, "12.5")
        XCTAssertEqual(state.link, "https://shop.test/a")
    }

    // @spec IOS-CUR-008
    func testAlreadyEnteredFieldsAreNotReplaced() {
        var state = ItemMetadataFormState(description: "Mine", link: "https://shop.test/a", priceText: "0")
        let lookup = state.beginLookup()
        state.finishLookup(ItemDraft(description: "Fetched", price: 12.5), for: lookup)
        XCTAssertEqual(state.description, "Mine")
        XCTAssertEqual(state.priceText, "0")
    }

    // @spec IOS-CUR-008
    func testExplicitClearsDuringLookupStayEmpty() {
        var state = ItemMetadataFormState(link: "https://shop.test/a")
        let lookup = state.beginLookup()
        state.description = "Typed then cleared"
        state.description = ""
        state.priceText = "8.99"
        state.priceText = ""
        state.finishLookup(ItemDraft(description: "Fetched", price: 12.5), for: lookup)
        XCTAssertEqual(state.description, "")
        XCTAssertEqual(state.priceText, "")
    }

    // @spec IOS-CUR-008
    func testClearingOneFieldDoesNotSuppressTheOtherField() {
        var state = ItemMetadataFormState(link: "https://shop.test/a")
        let lookup = state.beginLookup()
        state.description = "Typed then cleared"
        state.description = ""
        state.finishLookup(ItemDraft(description: "Fetched", price: 12.5), for: lookup)
        XCTAssertEqual(state.description, "")
        XCTAssertEqual(state.priceText, "12.5")
    }

    // @spec IOS-CUR-008
    func testLinkChangedThenRestoredStillInvalidatesPendingResponse() {
        var state = ItemMetadataFormState(link: "https://shop.test/a")
        let lookup = state.beginLookup()
        state.link = "https://shop.test/b"
        state.link = "https://shop.test/a"
        state.finishLookup(ItemDraft(description: "Stale", price: 99), for: lookup)
        XCTAssertEqual(state.description, "")
        XCTAssertEqual(state.priceText, "")
        XCTAssertEqual(state.link, "https://shop.test/a")
    }

    // @spec IOS-CUR-008
    func testOlderLookupCannotFillAfterNewerLookupStarted() {
        var state = ItemMetadataFormState(link: "https://shop.test/a")
        let old = state.beginLookup()
        let new = state.beginLookup()
        state.finishLookup(ItemDraft(description: "Stale", price: 99), for: old)
        XCTAssertEqual(state.description, "")
        XCTAssertEqual(state.priceText, "")
        state.finishLookup(ItemDraft(description: "Current", price: 12.5), for: new)
        XCTAssertEqual(state.description, "Current")
        XCTAssertEqual(state.priceText, "12.5")
    }

    // @spec IOS-CUR-008
    func testFailedLookupLeavesFormUsableAndNextLookupCanFill() {
        var state = ItemMetadataFormState(link: "https://shop.test/a")
        let failed = state.beginLookup()
        state.finishLookup(nil, for: failed)
        XCTAssertEqual(state.link, "https://shop.test/a")
        XCTAssertEqual(state.description, "")
        XCTAssertEqual(state.priceText, "")
        let retry = state.beginLookup()
        state.finishLookup(ItemDraft(description: "Success", price: 5), for: retry)
        XCTAssertEqual(state.description, "Success")
        XCTAssertEqual(state.priceText, "5.0")
    }
}
