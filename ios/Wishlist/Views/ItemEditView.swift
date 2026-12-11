import SwiftUI
import WishlistKit

/// Add/edit form for the current user's own items. Calls `onSave` with a draft;
/// returns true to dismiss. When `onPrefill` is provided, a "Fetch details"
/// button appears under the link field that best-effort fills empty fields
/// (description/price) from the URL's metadata — user-typed values are never
/// clobbered.
struct ItemEditView: View {
    let title: String
    var item: Item?
    let onSave: (ItemDraft) async -> Bool
    var onPrefill: ((String) async -> ItemDraft?)?
    /// Events available to link this item to. Owner-only surface: only
    /// `MyListView` (own items) passes a list; blank/None means unlinked.
    /// @spec IOS-EVT-012
    var events: [WishlistEvent] = []

    @Environment(\.dismiss) private var dismiss
    @State private var description: String
    @State private var link: String
    @State private var priceText: String
    @State private var category: String
    @State private var priority: String
    @State private var size: String
    @State private var color: String
    @State private var quantityText: String
    @State private var saving = false
    @State private var prefilling = false
    /// Nil = unlinked; the save path omits `event_id` when nil.
    /// @spec IOS-EVT-012
    @State private var eventID: Int?

    private let priorities = ["High", "Medium", "Low"]

    init(title: String, item: Item? = nil,
         onSave: @escaping (ItemDraft) async -> Bool,
         onPrefill: ((String) async -> ItemDraft?)? = nil,
         events: [WishlistEvent] = []) {
        self.title = title
        self.item = item
        self.onSave = onSave
        self.onPrefill = onPrefill
        self.events = events
        _eventID = State(initialValue: item?.eventID)
        _description = State(initialValue: item?.description ?? "")
        _link = State(initialValue: item?.link ?? "")
        _priceText = State(initialValue: item?.price.map { String($0) } ?? "")
        _category = State(initialValue: item?.category ?? "")
        _priority = State(initialValue: item?.priority ?? "Medium")
        _size = State(initialValue: item?.size ?? "")
        _color = State(initialValue: item?.color ?? "")
        _quantityText = State(initialValue: item?.quantity.map(String.init) ?? "")
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Description", text: $description, axis: .vertical)
                    TextField("Link (https://…)", text: $link)
                        .keyboardType(.URL).autocorrectionDisabled().textInputAutocapitalization(.never)
                    // @spec IOS-CUR-008
                    if let onPrefill, !link.isEmpty {
                        Button {
                            let requestedLink = link
                            prefilling = true
                            Task {
                                defer { prefilling = false }
                                let draft = await onPrefill(requestedLink)
                                guard link == requestedLink, !Task.isCancelled else { return }
                                if let draft, description.isEmpty, let fetched = draft.description {
                                    description = fetched
                                }
                                if let draft, priceText.isEmpty, let price = draft.price {
                                    priceText = String(price)
                                }
                            }
                        } label: {
                            if prefilling {
                                HStack(spacing: 8) { ProgressView(); Text("Looking up details…") }
                            } else {
                                Label("Fetch details", systemImage: "sparkle.magnifyingglass")
                            }
                        }
                        .disabled(prefilling)
                    }
                    TextField("Price", text: $priceText).keyboardType(.decimalPad)
                    TextField("Category", text: $category)
                    Picker("Priority", selection: $priority) {
                        ForEach(priorities, id: \.self) { Text($0) }
                    }
                }
                Section("Options") {
                    TextField("Size", text: $size)
                    TextField("Color", text: $color)
                    TextField("Quantity", text: $quantityText).keyboardType(.numberPad)
                    // @spec IOS-EVT-012 — owner-only link picker; None = unlinked.
                    if !events.isEmpty {
                        Picker("Event", selection: $eventID) {
                            Text("None").tag(nil as Int?)
                            ForEach(events) { event in
                                Text(event.name).tag(event.id as Int?)
                            }
                        }
                    }
                }
            }
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    // @spec IOS-CUR-005
                    Button("Save") { save() }.disabled(description.isEmpty || saving)
                }
            }
        }
    }

    private func save() {
        // @spec IOS-CUR-006
        saving = true
        let draft = ItemDraft(
            description: description,
            link: link.isEmpty ? nil : link,
            price: Double(priceText),
            eventID: eventID,
            category: category.isEmpty ? nil : category,
            priority: priority,
            size: size.isEmpty ? nil : size,
            color: color.isEmpty ? nil : color,
            quantity: Int(quantityText)
        )
        Task {
            let ok = await onSave(draft)
            saving = false
            if ok { dismiss() }
        }
    }
}
