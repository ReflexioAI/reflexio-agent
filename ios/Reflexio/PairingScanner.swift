import AVFoundation
import SwiftUI
import VisionKit

struct PairingScanner: View {
    @Environment(\.dismiss) private var dismiss
    @State private var ready = false
    @State private var failed = false
    @State private var invalid = false
    let accept: (PairingLink) -> Void

    var body: some View {
        NavigationStack {
            Group {
                if !DataScannerViewController.isSupported {
                    ContentUnavailableView("QR scanning unavailable", systemImage: "qrcode.viewfinder",
                        description: Text("This device doesn’t support scanning in Reflexio."))
                } else if failed {
                    ContentUnavailableView {
                        Label("Camera unavailable", systemImage: "camera")
                    } description: {
                        Text("Allow camera access in Settings, then scan again.")
                    } actions: {
                        Button("Open Settings") {
                            if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
                        }
                    }
                } else if ready {
                    ScannerView(invalid: $invalid, failed: $failed, accept: accept)
                        .safeAreaInset(edge: .bottom) {
                            if invalid {
                                Text("Scan the QR code in Reflexio Settings → Devices.")
                                    .padding().background(.regularMaterial, in: Capsule())
                            }
                        }
                } else {
                    ProgressView()
                }
            }
            .navigationTitle("Scan QR code")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
            }
        }
        .task {
            guard DataScannerViewController.isSupported else { return }
            let allowed = await AVCaptureDevice.requestAccess(for: .video)
            ready = allowed && DataScannerViewController.isAvailable
            failed = !ready
        }
    }
}

private struct ScannerView: UIViewControllerRepresentable {
    @Binding var invalid: Bool
    @Binding var failed: Bool
    let accept: (PairingLink) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIViewController(context: Context) -> DataScannerViewController {
        let scanner = DataScannerViewController(recognizedDataTypes: [.barcode(symbologies: [.qr])],
                                                 recognizesMultipleItems: false)
        scanner.delegate = context.coordinator
        return scanner
    }

    func updateUIViewController(_ scanner: DataScannerViewController, context: Context) {
        guard !scanner.isScanning, !context.coordinator.finished else { return }
        do { try scanner.startScanning() }
        catch { Task { @MainActor in failed = true } }
    }

    static func dismantleUIViewController(_ scanner: DataScannerViewController, coordinator: Coordinator) {
        scanner.stopScanning()
    }

    @MainActor final class Coordinator: NSObject, DataScannerViewControllerDelegate {
        let parent: ScannerView
        var finished = false
        init(_ parent: ScannerView) { self.parent = parent }

        func dataScanner(_ scanner: DataScannerViewController, didAdd addedItems: [RecognizedItem],
                         allItems: [RecognizedItem]) {
            guard !finished else { return }
            for case let .barcode(item) in addedItems {
                guard let value = item.payloadStringValue, let url = URL(string: value),
                      let link = PairingLink(url) else {
                    parent.invalid = true
                    continue
                }
                finished = true
                scanner.stopScanning()
                parent.accept(link)
                return
            }
        }

        func dataScanner(_ scanner: DataScannerViewController,
                         becameUnavailableWithError error: DataScannerViewController.ScanningUnavailable) {
            parent.failed = true
        }
    }
}
