import XCTest
@testable import WishlistKit

final class APIClientWriteTests: XCTestCase {
    private let base = URL(string: "http://test.local")!
    override func tearDown() { StubURLProtocol.handler = nil; super.tearDown() }
    private func client() -> APIClient {
        APIClient(baseURL: base, session: StubURLProtocol.session(), tokenProvider: { "tok" })
    }

    func testCreateItemReturnsOwnItem() async throws {
        StubURLProtocol.handler = { req in
            XCTAssertEqual(req.httpMethod, "POST")
            XCTAssertEqual(req.url?.path, "/api/v1/items")
            let body = #"{"item":{"id":9,"description":"Bike","user_id":1}}"#
            return (HTTPURLResponse(url: req.url!, statusCode: 201, httpVersion: nil, headerFields: nil)!, Data(body.utf8))
        }
        let item = try await client().createItem(ItemDraft(description: "Bike"))
        XCTAssertEqual(item.id, 9)
        XCTAssertNil(item.status)
    }

    func testClaimDecodesItemEnvelope() async throws {
        StubURLProtocol.handler = { req in
            XCTAssertEqual(req.httpMethod, "POST")
            XCTAssertEqual(req.url?.path, "/api/v1/items/1/claim")
            let body = #"{"item":{"id":1,"description":"Bike","user_id":2,"status":"Claimed"}}"#
            return (HTTPURLResponse(url: req.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!, Data(body.utf8))
        }
        let item = try await client().claim(itemID: 1)
        XCTAssertEqual(item.id, 1)
        XCTAssertEqual(item.status, "Claimed")
    }

    func testClaimConflictThrows() async {
        // @spec IOS-NET-005
        StubURLProtocol.handler = { req in
            (HTTPURLResponse(url: req.url!, statusCode: 409, httpVersion: nil, headerFields: nil)!,
             Data(#"{"error":"own_item"}"#.utf8))
        }
        do { _ = try await client().claim(itemID: 1); XCTFail("expected throw") }
        catch let APIError.conflict(code) { XCTAssertEqual(code, "own_item") }
        catch { XCTFail("wrong error: \(error)") }
    }

    func testDeleteItemIssuesDeleteToPath() async throws {
        var captured: URLRequest?
        StubURLProtocol.handler = { req in
            captured = req
            return (HTTPURLResponse(url: req.url!, statusCode: 204, httpVersion: nil, headerFields: nil)!, Data())
        }
        try await client().deleteItem(id: 7)
        XCTAssertEqual(captured?.httpMethod, "DELETE")
        XCTAssertEqual(captured?.url?.path, "/api/v1/items/7")
    }

    func testMarkAllNotificationsReadPostsToReadAllPath() async throws {
        // @spec IOS-NET-011
        var captured: URLRequest?
        StubURLProtocol.handler = { req in
            captured = req
            return (HTTPURLResponse(url: req.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!, Data(#"{"ok":true}"#.utf8))
        }
        try await client().markAllNotificationsRead()
        XCTAssertEqual(captured?.httpMethod, "POST")
        XCTAssertEqual(captured?.url?.path, "/api/v1/notifications/read-all")
    }

    func testUpdateItemPartialPatchOmitsNilFields() async throws {
        // @spec IOS-NET-006, IOS-NET-007
        var captured: URLRequest?
        StubURLProtocol.handler = { req in
            captured = req
            let body = #"{"item":{"id":9,"description":"Bike","user_id":1,"price":42.5}}"#
            return (HTTPURLResponse(url: req.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!, Data(body.utf8))
        }
        _ = try await client().updateItem(id: 9, ItemDraft(price: 42.5))
        XCTAssertEqual(captured?.httpMethod, "PATCH")
        XCTAssertEqual(captured?.url?.path, "/api/v1/items/9")
        let sentBody = try JSONSerialization.jsonObject(with: captured!.httpBody!) as! [String: Any]
        XCTAssertEqual(sentBody["price"] as? Double, 42.5)
        XCTAssertNil(sentBody["description"])
        XCTAssertNil(sentBody["link"])
        XCTAssertNil(sentBody["category"])
        XCTAssertEqual(sentBody.count, 1)
    }

    func testFetchMetadataMapsServerKeys() async throws {
        // @spec IOS-NET-009
        StubURLProtocol.handler = { req in
            XCTAssertEqual(req.url?.path, "/api/v1/metadata")
            let body = #"{"title":"Cool Bike","price":249.99,"image_url":"https://ex.com/b.jpg"}"#
            return (HTTPURLResponse(url: req.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!, Data(body.utf8))
        }
        let draft = try await client().fetchMetadata(url: "https://ex.com/bike")
        XCTAssertEqual(draft.description, "Cool Bike")
        XCTAssertEqual(draft.price, 249.99)
        XCTAssertEqual(draft.imageURL, "https://ex.com/b.jpg")
        XCTAssertEqual(draft.link, "https://ex.com/bike")
    }

    func testRegisterDevicePostsToken() async throws {
        // @spec IOS-NET-010
        var captured: URLRequest?
        StubURLProtocol.handler = { req in
            captured = req
            return (HTTPURLResponse(url: req.url!, statusCode: 201, httpVersion: nil, headerFields: nil)!, Data(#"{"ok":true}"#.utf8))
        }
        try await client().registerDevice(apnsToken: "dead")
        XCTAssertEqual(captured?.url?.path, "/api/v1/devices")
        let body = try JSONSerialization.jsonObject(with: captured!.httpBody!) as! [String: Any]
        XCTAssertEqual(body["apns_token"] as? String, "dead")
        XCTAssertEqual(body["platform"] as? String, "ios")
    }

    func testCreateItemIncludesEventIDWhenSet() async throws {
        // @spec IOS-EVT-012
        var captured: URLRequest?
        StubURLProtocol.handler = { req in
            captured = req
            let body = #"{"item":{"id":9,"description":"Bike","user_id":1,"event_id":7}}"#
            return (HTTPURLResponse(url: req.url!, statusCode: 201, httpVersion: nil, headerFields: nil)!, Data(body.utf8))
        }
        _ = try await client().createItem(ItemDraft(description: "Bike", eventID: 7))
        let sentBody = try JSONSerialization.jsonObject(with: captured!.httpBody!) as! [String: Any]
        XCTAssertEqual(sentBody["event_id"] as? Int, 7)
    }

    func testUpdateItemCanExplicitlyClearAStoredEvent() async throws {
        // @spec IOS-EVT-012
        var captured: URLRequest?
        StubURLProtocol.handler = { req in
            captured = req
            let body = #"{"item":{"id":9,"description":"Bike","user_id":1,"event_id":null}}"#
            return (HTTPURLResponse(url: req.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!, Data(body.utf8))
        }
        let item = try await client().updateItem(id: 9, ItemDraft(clearsEvent: true))
        XCTAssertEqual(captured?.httpMethod, "PATCH")
        let sentBody = try JSONSerialization.jsonObject(with: XCTUnwrap(captured?.httpBody)) as! [String: Any]
        XCTAssertEqual(sentBody.count, 1)
        XCTAssertTrue(sentBody["event_id"] is NSNull)
        XCTAssertNil(item.eventID)
    }

    func testCreateItemOmitsEventIDWhenNil() async throws {
        // @spec IOS-EVT-012
        var captured: URLRequest?
        StubURLProtocol.handler = { req in
            captured = req
            let body = #"{"item":{"id":9,"description":"Bike","user_id":1}}"#
            return (HTTPURLResponse(url: req.url!, statusCode: 201, httpVersion: nil, headerFields: nil)!, Data(body.utf8))
        }
        _ = try await client().createItem(ItemDraft(description: "Bike"))
        let sentBody = try JSONSerialization.jsonObject(with: captured!.httpBody!) as! [String: Any]
        XCTAssertNil(sentBody["event_id"])
    }

    // @spec IOS-EVT-012
    func testEventPickerPatchDistinguishesUnchangedAssignAndClear() throws {
        let cases: [(Int?, Int?, Int?, Bool)] = [
            (nil, nil, nil, false), (nil, 7, 7, false), (7, 7, nil, false),
            (7, 9, 9, false), (7, nil, nil, true),
        ]
        for (original, selected, expectedID, expectedClear) in cases {
            let patch = ItemDraft.eventPatch(original: original, selected: selected)
            XCTAssertEqual(patch.eventID, expectedID)
            XCTAssertEqual(patch.clearsEvent, expectedClear)
            let draft = ItemDraft(price: 12, eventID: patch.eventID, clearsEvent: patch.clearsEvent)
            let encoded = try JSONSerialization.data(withJSONObject: draft.payload.compactMapValues { $0 })
            let payload = try XCTUnwrap(JSONSerialization.jsonObject(with: encoded) as? [String: Any])
            XCTAssertEqual(payload["price"] as? Double, 12)
            if let expectedID {
                XCTAssertEqual(payload["event_id"] as? Int, expectedID)
            } else if expectedClear {
                XCTAssertTrue(payload["event_id"] is NSNull)
            } else {
                XCTAssertNil(payload["event_id"])
            }
        }
    }
}
