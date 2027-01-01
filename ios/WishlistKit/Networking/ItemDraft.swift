import Foundation

public struct ItemDraft: Sendable {
    public var description: String?
    public var link: String?
    public var price: Double?
    public var eventID: Int?
    private let clearsEvent: Bool
    public var category: String?
    public var imageURL: String?
    public var priority: String?
    public var size: String?
    public var color: String?
    public var quantity: Int?

    public init(description: String? = nil, link: String? = nil, price: Double? = nil,
                eventID: Int? = nil, clearsEvent: Bool = false,
                category: String? = nil, imageURL: String? = nil, priority: String? = nil,
                size: String? = nil, color: String? = nil, quantity: Int? = nil) {
        self.description = description; self.link = link; self.price = price
        self.eventID = eventID
        self.clearsEvent = clearsEvent
        self.category = category; self.imageURL = imageURL; self.priority = priority
        self.size = size; self.color = color; self.quantity = quantity
    }

    /// Translate the final picker selection into a true partial update. An
    /// unchanged selection is omitted even when linked; otherwise a stale
    /// edit form could undo a concurrent reassignment or fail after deletion.
    /// @spec IOS-EVT-012
    public static func eventPatch(original: Int?, selected: Int?) -> (eventID: Int?, clearsEvent: Bool) {
        if original == selected { return (nil, false) }
        return (selected, original != nil && selected == nil)
    }

    /// All fields, nils included. The single place nil-dropping happens is
    /// `APIClient.sendRaw` (`compactMapValues`), so PATCH stays a true partial
    /// update without a second filter here. An explicit event removal sends
    /// JSON null; an unspecified event is still omitted.
    /// @spec IOS-NET-006, IOS-EVT-012
    public var payload: [String: Any?] {
        let eventValue: Any?
        if let eventID {
            eventValue = eventID
        } else {
            eventValue = clearsEvent ? NSNull() : nil
        }
        return [
            "description": description, "link": link, "price": price, "event_id": eventValue,
            "category": category,
            "image_url": imageURL, "priority": priority, "size": size, "color": color,
            "quantity": quantity,
        ]
    }
}
