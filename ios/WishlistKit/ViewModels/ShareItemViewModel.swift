import Foundation
import Observation

/// Drives the Share Extension: prefill an item from a shared URL, let the user
/// adjust it, then post it. Runs in the extension process, so it authenticates
/// with the token the app stored in the shared Keychain group.
@MainActor @Observable
public final class ShareItemViewModel {
    public var draft = ItemDraft()
    public private(set) var error: String?
    /// @spec IOS-SHARE-004
    public private(set) var needsLogin = false
    public var isLoading = false
    private var editedPriceText: String?

    /// An empty edit is distinct from a price the user has not touched.
    public var priceText: String { editedPriceText ?? draft.price.map { String($0) } ?? "" }

    public func editPriceText(_ text: String) {
        editedPriceText = text
        draft.price = Double(text)
    }

    private let client: APIClient
    @ObservationIgnored private var activePrefill: UUID?

    public init(client: APIClient) { self.client = client }

    /// Fetch title/price/image for the shared URL. Best-effort: a failed lookup
    /// still leaves a usable form (the link is filled, user types the rest).
    /// @spec IOS-SHARE-002
    public func prefill(urlString: String) async {
        let requestID = UUID()
        activePrefill = requestID
        isLoading = true
        error = nil
        draft.link = urlString
        defer {
            if activePrefill == requestID {
                activePrefill = nil
                isLoading = false
            }
        }
        do {
            let fetched = try await client.fetchMetadata(url: urlString)
            guard activePrefill == requestID, draft.link == urlString, !Task.isCancelled else { return }
            // The field binding stores even a deliberate empty string, unlike an untouched nil.
            if draft.description == nil, let description = fetched.description, !description.isEmpty {
                draft.description = description
            }
            if draft.price == nil, editedPriceText == nil { draft.price = fetched.price }
            if draft.imageURL == nil { draft.imageURL = fetched.imageURL }
        } catch APIError.unauthorized {
            guard activePrefill == requestID, draft.link == urlString, !Task.isCancelled else { return }
            needsLogin = true
            error = "Open the Wishlist app and log in first."
        } catch {
            // Metadata is a convenience, not a requirement — stay silent.
        }
    }

    /// @spec IOS-SHARE-003
    public var canSubmit: Bool {
        !(draft.description ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    @discardableResult
    public func submit() async -> Bool {
        await submit(draft: draft)
    }

    /// Save the snapshot from the user's tap, not late-arriving metadata.
    @discardableResult
    public func submit(draft submittedDraft: ItemDraft) async -> Bool {
        // @spec IOS-SHARE-003, IOS-SHARE-005
        guard !(submittedDraft.description ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            error = "Add a short description."
            return false
        }
        error = nil
        do {
            _ = try await client.createItem(submittedDraft)
            return true
        } catch APIError.unauthorized {
            needsLogin = true
            error = "Open the Wishlist app and log in first."
            return false
        } catch APIError.validation(let messages) {
            error = messages.first ?? "Please check the fields."
            return false
        } catch {
            // `self.` is required: a bare `catch` binds `error` to the thrown value.
            self.error = "Couldn't save. Try again."
            return false
        }
    }
}
