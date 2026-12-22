import Foundation

/// The editable portion of the add/edit form that a metadata lookup may fill.
/// A field's revision distinguishes an untouched empty field from one the user
/// changed and cleared while the request was in flight.
/// @spec IOS-CUR-008
public struct ItemMetadataFormState {
    public var description: String {
        didSet { if description != oldValue { descriptionRevision &+= 1 } }
    }
    public var link: String {
        didSet { if link != oldValue { linkRevision &+= 1 } }
    }
    public var priceText: String {
        didSet { if priceText != oldValue { priceRevision &+= 1 } }
    }

    private var descriptionRevision: UInt64 = 0
    private var linkRevision: UInt64 = 0
    private var priceRevision: UInt64 = 0
    private var activeLookupID: UUID?

    public struct Lookup: Sendable {
        public let link: String
        fileprivate let id: UUID
        fileprivate let descriptionRevision: UInt64
        fileprivate let linkRevision: UInt64
        fileprivate let priceRevision: UInt64
    }

    public init(description: String = "", link: String = "", priceText: String = "") {
        self.description = description
        self.link = link
        self.priceText = priceText
    }

    public mutating func beginLookup() -> Lookup {
        let id = UUID()
        activeLookupID = id
        return Lookup(link: link, id: id, descriptionRevision: descriptionRevision,
                      linkRevision: linkRevision, priceRevision: priceRevision)
    }

    public mutating func finishLookup(_ draft: ItemDraft?, for lookup: Lookup) {
        guard activeLookupID == lookup.id else { return }
        activeLookupID = nil
        guard linkRevision == lookup.linkRevision, link == lookup.link, let draft else { return }
        if descriptionRevision == lookup.descriptionRevision, description.isEmpty,
           let fetched = draft.description {
            description = fetched
        }
        if priceRevision == lookup.priceRevision, priceText.isEmpty, let price = draft.price {
            priceText = String(price)
        }
    }
}
