import Foundation

public struct LoginResponse: Decodable, Sendable {
    public let token: String
    public let user: User
}

/// A single item plus its owner — returned by `APIClient.item(id:)` so a push
/// deep link can build the owner-scoped detail view without preloading a roster.
public struct ItemDetail: Decodable, Sendable, Identifiable {
    public let item: Item
    public let owner: User

    public var id: Int { item.id }

    public init(item: Item, owner: User) {
        self.item = item
        self.owner = owner
    }
}

/// A single event plus its items — returned by `APIClient.event(id:)`. Each
/// item is serialized with `serialize_item(viewer)`, so an absent `status`
/// means the item belongs to the viewer (`Item.isOwn`).
public struct EventDetail: Decodable, Sendable, Identifiable {
    public let event: WishlistEvent
    public let items: [Item]

    public var id: Int { event.id }

    public init(event: WishlistEvent, items: [Item]) {
        self.event = event
        self.items = items
    }
}

public actor APIClient {
    public let baseURL: URL
    private let session: URLSession
    private let tokenProvider: @Sendable () async -> String?
    private let decoder = JSONDecoder()

    public init(baseURL: URL,
                session: URLSession = .shared,
                tokenProvider: @escaping @Sendable () async -> String?) {
        self.baseURL = baseURL
        self.session = session
        self.tokenProvider = tokenProvider
    }

    // MARK: Auth
    public func login(email: String, familyCode: String) async throws -> LoginResponse {
        // @spec IOS-NET-001, IOS-NET-002
        try await send(.post, "/api/v1/auth/login",
                       body: ["email": email, "family_code": familyCode],
                       authenticated: false)
    }

    public func logout() async throws {
        // @spec IOS-NET-001
        _ = try await sendRaw(.post, "/api/v1/auth/logout", body: nil, authenticated: true)
    }

    // MARK: Reads
    private struct UsersEnvelope: Decodable { let users: [User] }
    private struct ItemsEnvelope: Decodable { let items: [Item] }
    private struct EventsEnvelope: Decodable { let events: [WishlistEvent] }
    private struct MeEnvelope: Decodable { let user: User }
    private struct MetadataEnvelope: Decodable {
        let title: String?
        let price: Double?
        let imageURL: String?
        enum CodingKeys: String, CodingKey { case title, price; case imageURL = "image_url" }
    }
    private struct NotificationsEnvelope: Decodable {
        let notifications: [WishlistNotification]
        let unread_count: Int
    }

    public func users() async throws -> [User] {
        try await (send(.get, "/api/v1/users") as UsersEnvelope).users
    }

    public func items(userID: Int? = nil, status: String? = nil,
                      category: String? = nil, query: String? = nil) async throws -> [Item] {
        // @spec IOS-NET-003
        var comps = URLComponents()
        var q: [URLQueryItem] = []
        if let userID { q.append(.init(name: "user_id", value: String(userID))) }
        if let status { q.append(.init(name: "status", value: status)) }
        if let category { q.append(.init(name: "category", value: category)) }
        if let query { q.append(.init(name: "q", value: query)) }
        comps.queryItems = q.isEmpty ? nil : q
        // URLComponents.query is decoded: it turns an ampersand in a value
        // into a delimiter and a hash into a fragment. Its percent-encoded
        // query preserves those values; encode literal + for Flask's form-
        // style query decoding, which treats an unescaped plus as a space.
        let encodedQuery = comps.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        let path = "/api/v1/items" + (encodedQuery.map { "?\($0)" } ?? "")
        return try await (send(.get, path) as ItemsEnvelope).items
    }

    public func myClaims() async throws -> [Item] {
        try await (send(.get, "/api/v1/my-claims") as ItemsEnvelope).items
    }

    public func notifications() async throws -> (items: [WishlistNotification], unreadCount: Int) {
        let env: NotificationsEnvelope = try await send(.get, "/api/v1/notifications")
        return (env.notifications, env.unread_count)
    }

    /// The current user's profile, for restoring a session from a stored token.
    /// @spec IOS-NET-012
    public func me() async throws -> User {
        let env: MeEnvelope = try await send(.get, "/api/v1/me")
        return env.user
    }

    /// A single item plus its owner, for routing a tapped push deep link.
    /// @spec IOS-NET-013
    public func item(id: Int) async throws -> ItemDetail {
        try await send(.get, "/api/v1/items/\(id)")
    }

    /// All family events, ordered by date ascending.
    /// @spec IOS-EVT-001
    public func events() async throws -> [WishlistEvent] {
        try await (send(.get, "/api/v1/events") as EventsEnvelope).events
    }

    /// A single event plus its items, each serialized with
    /// `serialize_item(viewer)` so surprise protection applies.
    /// @spec IOS-EVT-002
    public func event(id: Int) async throws -> EventDetail {
        try await send(.get, "/api/v1/events/\(id)")
    }

    // MARK: Writes
    private struct ItemEnvelope: Decodable { let item: Item }

    public func createItem(_ draft: ItemDraft) async throws -> Item {
        try await (send(.post, "/api/v1/items", body: draft.payload) as ItemEnvelope).item
    }
    public func updateItem(id: Int, _ patch: ItemDraft) async throws -> Item {
        try await (send(.patch, "/api/v1/items/\(id)", body: patch.payload) as ItemEnvelope).item
    }
    public func deleteItem(id: Int) async throws {
        _ = try await sendRaw(.delete, "/api/v1/items/\(id)", body: nil, authenticated: true)
    }
    private struct EventEnvelope: Decodable { let event: WishlistEvent }

    /// Creates an event owned by the token's user.
    /// @spec IOS-EVT-006
    public func createEvent(name: String, date: Date) async throws -> WishlistEvent {
        let day = WishlistEvent.dayFormatter.string(from: date)
        return try await (send(.post, "/api/v1/events",
                               body: ["name": name, "date": day]) as EventEnvelope).event
    }

    /// Partial event update; creator-only.
    /// @spec IOS-EVT-007
    public func updateEvent(id: Int, name: String?, date: Date?) async throws -> WishlistEvent {
        var body: [String: Any?] = [:]
        if let name { body["name"] = name }
        if let date { body["date"] = WishlistEvent.dayFormatter.string(from: date) }
        return try await (send(.patch, "/api/v1/events/\(id)", body: body) as EventEnvelope).event
    }

    /// Deletes an event; linked items survive with `event_id` nulled.
    /// @spec IOS-EVT-008
    public func deleteEvent(id: Int) async throws {
        _ = try await sendRaw(.delete, "/api/v1/events/\(id)", body: nil, authenticated: true)
    }
    public func claim(itemID: Int) async throws -> Item {
        try await (send(.post, "/api/v1/items/\(itemID)/claim") as ItemEnvelope).item
    }
    public func unclaim(itemID: Int) async throws -> Item {
        try await (send(.post, "/api/v1/items/\(itemID)/unclaim") as ItemEnvelope).item
    }
    public func purchase(itemID: Int) async throws -> Item {
        try await (send(.post, "/api/v1/items/\(itemID)/purchase") as ItemEnvelope).item
    }
    public func markNotificationRead(id: Int) async throws {
        // @spec IOS-NET-011
        _ = try await sendRaw(.post, "/api/v1/notifications/\(id)/read", body: nil, authenticated: true)
    }
    public func markAllNotificationsRead() async throws {
        // @spec IOS-NET-011
        _ = try await sendRaw(.post, "/api/v1/notifications/read-all", body: nil, authenticated: true)
    }
    public func registerDevice(apnsToken: String) async throws {
        // @spec IOS-NET-010
        _ = try await sendRaw(.post, "/api/v1/devices",
                              body: ["apns_token": apnsToken, "platform": "ios"], authenticated: true)
    }
    public func unregisterDevice(apnsToken: String) async throws {
        // @spec IOS-NET-010
        _ = try await sendRaw(.delete, "/api/v1/devices/\(apnsToken)", body: nil, authenticated: true)
    }
    public func fetchMetadata(url: String) async throws -> ItemDraft {
        // @spec IOS-NET-009
        let env: MetadataEnvelope = try await send(.post, "/api/v1/metadata",
                                                   body: ["url": url], authenticated: true)
        return ItemDraft(description: env.title,
                         link: url,
                         price: env.price,
                         imageURL: env.imageURL)
    }

    // MARK: Request machinery
    enum Method: String { case get = "GET", post = "POST", patch = "PATCH", delete = "DELETE" }

    func send<T: Decodable>(_ method: Method, _ path: String,
                            body: [String: Any?]? = nil,
                            authenticated: Bool = true) async throws -> T {
        let data = try await sendRaw(method, path, body: body, authenticated: authenticated)
        do { return try decoder.decode(T.self, from: data) }
        catch { throw APIError.decoding(String(describing: error)) }
    }

    @discardableResult
    func sendRaw(_ method: Method, _ path: String,
                 body: [String: Any?]?, authenticated: Bool) async throws -> Data {
        // @spec IOS-NET-005, IOS-NET-007
        // NOTE: `baseURL.appendingPathComponent(path)` can percent-encode the
        // leading slash of an absolute path like "/api/v1/auth/login", which
        // breaks callers that assert on `request.url?.path`. Building the URL
        // via `URL(string:relativeTo:)` instead treats `path` as a normal
        // absolute-path URL string resolved against baseURL, which preserves
        // the path exactly and also supports query strings (needed by later
        // read endpoints) without extra encoding surprises.
        guard let url = URL(string: path, relativeTo: baseURL) else {
            throw APIError.transport("bad url")
        }
        var request = URLRequest(url: url)
        request.httpMethod = method.rawValue
        if let body {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            let clean = body.compactMapValues { $0 }
            request.httpBody = try JSONSerialization.data(withJSONObject: clean)
        }
        if authenticated, let token = await tokenProvider() {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }

        let data: Data, response: URLResponse
        do { (data, response) = try await session.data(for: request) }
        catch { throw APIError.transport(String(describing: error)) }

        guard let http = response as? HTTPURLResponse else { throw APIError.transport("no HTTP response") }
        switch http.statusCode {
        case 200...299: return data
        case 401: throw APIError.unauthorized
        case 409: throw APIError.conflict(code: Self.errorCode(data) ?? "conflict")
        case 400:
            if let errs = Self.validationErrors(data) { throw APIError.validation(errs) }
            throw APIError.http(status: 400, code: Self.errorCode(data))
        default: throw APIError.http(status: http.statusCode, code: Self.errorCode(data))
        }
    }

    private static func errorCode(_ data: Data) -> String? {
        (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["error"] as? String
    }
    private static func validationErrors(_ data: Data) -> [String]? {
        (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["errors"] as? [String]
    }
}
