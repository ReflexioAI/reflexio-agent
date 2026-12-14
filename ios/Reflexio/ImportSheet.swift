import AVFoundation
import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

struct ImportSheet: View {
    @ObservedObject var connection: Connection
    @Environment(\.dismiss) private var dismiss
    @State private var text = ""
    @State private var photo: Data?
    @State private var reviewing = false
    @State private var working = false
    @State private var operation: Task<Void, Never>?
    @State private var camera = false
    @State private var selection: PhotosPickerItem?
    @StateObject private var location = PhoneLocation()
    @State private var files = false
    @State private var failure: String?

    private var data: Data { photo ?? Data(text.utf8) }

    var body: some View {
        NavigationStack {
            Form {
                if reviewing {
                    Section {
                        if let photo, let image = UIImage(data: photo) {
                            Image(uiImage: image).resizable().scaledToFit()
                        } else {
                            TextEditor(text: $text)
                                .accessibilityLabel("Attachment text")
                                .autocorrectionDisabled()
                                .frame(minHeight: 220)
                            if data.count > Records.limit {
                                Text("Shorten the text to 16 KB.").foregroundStyle(.red)
                            }
                        }
                    } footer: {
                        Text("Attaching shares this copy with the chat page at \(connection.server.url.absoluteString). Sending saves it on the server and may share it with your AI provider.")
                    }
                    Button("Attach to draft") {
                        run {
                            try await connection.prepareAttachment(data, photo: photo != nil)
                            dismiss()
                        }
                    }
                    .disabled(photo == nil && (text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ||
                                               data.count > Records.limit))
                } else {
                    Section {
                        if UIImagePickerController.isSourceTypeAvailable(.camera) {
                            Button {
                                run {
                                    guard await AVCaptureDevice.requestAccess(for: .video) else {
                                        throw ImportError.denied
                                    }
                                    try Task.checkCancellation()
                                    camera = true
                                }
                            } label: { Label("Take photo", systemImage: "camera") }
                        }
                        PhotosPicker(selection: $selection, matching: .images) {
                            Label("Choose photo", systemImage: "photo")
                        }
                        Button { preview { try await location.preview() } } label: {
                            Label("Approximate location", systemImage: "location")
                        }
                        Button { preview { try await Records.events() } } label: {
                            Label("Today’s events", systemImage: "calendar")
                        }
                        Button { preview { try await Records.reminders() } } label: {
                            Label("Open reminders", systemImage: "checklist")
                        }
                        Button { preview { try await Records.steps() } } label: {
                            Label("Today’s steps", systemImage: "figure.walk")
                        }
                        Button { files = true } label: {
                            Label("Finance CSV from Files", systemImage: "doc.text")
                        }
                        Button { preview { Records.device() } } label: {
                            Label("Device, language and time zone", systemImage: "iphone")
                        }
                    } footer: {
                        Text("Review a copy on this iPhone first. Calendar and Reminders show up to 30 items. You can remove private details before attaching.")
                    }
                }
                if working { ProgressView("Preparing…") }
                if let failure { Text(failure).foregroundStyle(.red) }
            }
            .disabled(working)
            .navigationTitle(reviewing ? "Review attachment" : "From iPhone")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") {
                        operation?.cancel()
                        dismiss()
                    }.disabled(working && reviewing)
                }
            }
        }
        .interactiveDismissDisabled(working && reviewing)
        .onDisappear { operation?.cancel() }
        .onChange(of: selection) { _, item in
            guard let item else { return }
            selection = nil
            run {
                guard let data = try await item.loadTransferable(type: Data.self),
                      let image = UIImage(data: data) else { throw ImportError.unavailable }
                try Task.checkCancellation()
                review(image)
            }
        }
        .fileImporter(isPresented: $files, allowedContentTypes: [.commaSeparatedText]) { result in
            preview {
                let url = try result.get()
                return try await Task.detached(priority: .userInitiated) { try Records.csv(url) }.value
            }
        }
        .fullScreenCover(isPresented: $camera) {
            Camera { image in
                camera = false
                guard let image else { return }
                review(image)
            }.ignoresSafeArea()
        }
    }

    private func review(_ image: UIImage) {
        photo = Camera.jpeg(image)
        reviewing = photo != nil
        if !reviewing { failure = String(localized: "Could not prepare this photo.") }
    }

    private func preview(_ load: @escaping () async throws -> String) {
        run {
            let copy = try await load()
            try Task.checkCancellation()
            text = copy
            reviewing = true
        }
    }

    private func run(_ action: @escaping @MainActor () async throws -> Void) {
        working = true
        failure = nil
        operation = Task { @MainActor in
            defer { working = false }
            do { try await action() }
            catch { if !Task.isCancelled { failure = error.localizedDescription } }
        }
    }
}
