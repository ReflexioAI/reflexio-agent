import AVFoundation
import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

struct ImportSheet: View {
    @ObservedObject var connection: Connection
    @Environment(\.dismiss) private var dismiss
    @State private var text = ""
    @State private var capture: UIImage?
    @State private var pendingCapture: DraftAttachment?
    @State private var attaching = false
    @State private var reviewing = false
    @State private var working = false
    @State private var operation: Task<Void, Never>?
    @State private var camera = false
    @State private var selection: PhotosPickerItem?
    @StateObject private var location = PhoneLocation()
    @State private var files = false
    @State private var finance = false
    @State private var more = false
    private static let formats = ["pdf", "docx", "png", "jpg", "jpeg", "webp", "txt", "csv", "md", "json", "yaml", "yml", "py", "js"]
    @State private var failure: String?

    private var data: Data { Data(text.utf8) }

    var body: some View {
        NavigationStack {
            Form {
                if let pendingCapture {
                    if !working {
                        Button("Retry photo attachment") {
                            run { try await attach(pendingCapture) }
                        }
                    }
                } else if reviewing {
                    Section {
                        TextEditor(text: $text)
                            .accessibilityLabel("Attachment text")
                            .autocorrectionDisabled()
                            .frame(minHeight: 220)
                        if data.count > Records.limit {
                            Text("Shorten the text to 16 KB.").foregroundStyle(.red)
                        }
                    } footer: {
                        Text("Attaching shares this copy with the chat page at \(connection.server.url.absoluteString). Sending saves it on the server and may share it with your AI provider.")
                    }
                    Button("Attach to draft") {
                        run { try await attach(DraftAttachment(data: data)) }
                    }
                    .disabled(text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || data.count > Records.limit)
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
                            } label: { Label("Camera", systemImage: "camera") }
                        }
                        PhotosPicker(selection: $selection, matching: .images) {
                            Label("Photos", systemImage: "photo")
                        }
                        Button { finance = false; files = true } label: {
                            Label("Files", systemImage: "paperclip")
                        }
                        DisclosureGroup(isExpanded: $more) {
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
                            Button { finance = true; files = true } label: {
                                Label("Finance CSV from Files", systemImage: "doc.text")
                            }
                            Button { preview { Records.device() } } label: {
                                Label("Device, language and time zone", systemImage: "iphone")
                            }
                        } label: {
                            Label("More from iPhone", systemImage: "ellipsis.circle")
                        }
                    } footer: {
                        Text("Selected photos and files go straight to your draft at \(connection.server.url.absoluteString). You can remove them before sending.")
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
                    }.disabled(attaching)
                }
            }
        }
        .presentationDetents(reviewing || more || failure != nil ? [.large] : [.medium, .large])
        .presentationDragIndicator(.visible)
        .interactiveDismissDisabled(attaching)
        .onDisappear { operation?.cancel() }
        .onChange(of: selection) { _, item in
            guard let item else { return }
            selection = nil
            run {
                guard let data = try await item.loadTransferable(type: Data.self),
                      let image = Camera.thumbnail(data) else { throw ImportError.unavailable }
                try await attach(DraftAttachment.image(image))
            }
        }
        .fileImporter(isPresented: $files, allowedContentTypes: contentTypes, onCompletion: selectedFile)
        .fullScreenCover(isPresented: $camera, onDismiss: attachCapture) {
            Camera { image in
                capture = image
                camera = false
            }.ignoresSafeArea()
        }
    }

    // Finish dismissing the camera before closing its parent sheet.
    private func attachCapture() {
        guard let image = capture else { return }
        capture = nil
        run {
            // The camera does not save this shot to Photos. Keep the bounded
            // JPEG in the sheet if the chat becomes busy during capture.
            let attachment = try DraftAttachment.image(image)
            pendingCapture = attachment
            try await attach(attachment)
        }
    }

    private var contentTypes: [UTType] {
        finance ? [.commaSeparatedText] : [.text, .sourceCode, .xml] + Self.formats.compactMap { UTType(filenameExtension: $0) }
    }

    private func selectedFile(_ result: Result<URL, Error>) {
        run {
            let file = try await DraftAttachment.file(result.get(), finance: finance)
            try await attach(file)
        }
    }

    @MainActor
    private func attach(_ attachment: DraftAttachment) async throws {
        try Task.checkCancellation()
        guard connection.importing else { return }
        attaching = true
        defer { attaching = false }
        try await connection.prepareAttachment(attachment.data, photo: attachment.photo, filename: attachment.filename)
        pendingCapture = nil
        dismiss()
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
        guard !working else { return }
        working = true
        failure = nil
        operation = Task { @MainActor in
            defer { working = false }
            do { try await action() }
            catch { if !Task.isCancelled { failure = error.localizedDescription } }
        }
    }
}

struct DraftAttachment: Sendable {
    let data: Data
    var photo = false
    var filename: String?

    @MainActor
    static func image(_ image: UIImage) throws -> Self {
        guard let data = Camera.jpeg(image) else { throw ImportError.unavailable }
        return Self(data: data, photo: true)
    }

    @MainActor
    static func file(_ url: URL, finance: Bool = false) async throws -> Self {
        let ext = url.pathExtension.lowercased()
        let image = ["png", "jpg", "jpeg", "webp"].contains(ext)
        let binary = ["pdf", "docx"].contains(ext)
        let bytes = try await Task.detached(priority: .userInitiated) {
            if finance || (!image && !binary) {
                let text = try Records.readText(url)
                guard !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
                    throw ImportError.invalidFile
                }
                return Data(text.utf8)
            }
            return try Records.read(url, maximum: image ? 20_000_000 : 10_000_000)
        }.value
        try Task.checkCancellation()
        if image && !finance {
            guard let preview = Camera.thumbnail(bytes) else { throw ImportError.unavailable }
            return try Self.image(preview)
        }
        return Self(data: bytes, filename: finance ? nil : url.lastPathComponent)
    }
}
