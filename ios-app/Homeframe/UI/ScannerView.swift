import AVFoundation
import SwiftUI

/// The camera, looking for the QR code on the admin's Add a screen page (#108).
/// It is asked for only when "Scan a code" is tapped, used only while this
/// sheet is up, and never once the app is set up.
struct ScannerSheet: View {
    let found: (String) -> Void
    let unavailable: () -> Void
    let cancel: () -> Void

    var body: some View {
        ZStack(alignment: .bottom) {
            Color.black.ignoresSafeArea()
            ScannerView(found: found, unavailable: unavailable).ignoresSafeArea()
            VStack(spacing: 16) {
                Text(L10n.setupScanPoint)
                    .font(.headline)
                    .foregroundStyle(Theme.ink)
                    .multilineTextAlignment(.center)
                Button(L10n.settingsCancel, action: cancel).buttonStyle(QuietButtonStyle())
            }
            .padding(24)
            .frame(maxWidth: .infinity)
            .background(Color.black.opacity(0.6))
        }
        .preferredColorScheme(.dark)
    }
}

struct ScannerView: UIViewControllerRepresentable {
    let found: (String) -> Void
    let unavailable: () -> Void

    func makeUIViewController(context: Context) -> ScannerController {
        ScannerController(found: found, unavailable: unavailable)
    }

    func updateUIViewController(_ controller: ScannerController, context: Context) {}
}

final class ScannerController: UIViewController, AVCaptureMetadataOutputObjectsDelegate {
    private let found: (String) -> Void
    private let unavailable: () -> Void
    private let session = AVCaptureSession()
    private let queue = DispatchQueue(label: "app.homeframe.scanner")
    private var preview: AVCaptureVideoPreviewLayer?
    private var done = false

    init(found: @escaping (String) -> Void, unavailable: @escaping () -> Void) {
        self.found = found
        self.unavailable = unavailable
        super.init(nibName: nil, bundle: nil)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("not from a storyboard") }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .black
        AVCaptureDevice.requestAccess(for: .video) { [weak self] granted in
            DispatchQueue.main.async {
                guard let self else { return }
                if granted, self.configure() {
                    self.queue.async { self.session.startRunning() }
                } else {
                    self.unavailable()
                }
            }
        }
    }

    /// False when there is no camera to use (the simulator, a refusal by policy).
    private func configure() -> Bool {
        guard let camera = AVCaptureDevice.default(for: .video),
              let input = try? AVCaptureDeviceInput(device: camera), session.canAddInput(input)
        else { return false }
        session.addInput(input)
        let output = AVCaptureMetadataOutput()
        guard session.canAddOutput(output) else { return false }
        session.addOutput(output)
        guard output.availableMetadataObjectTypes.contains(.qr) else { return false }
        output.metadataObjectTypes = [.qr]
        output.setMetadataObjectsDelegate(self, queue: .main)
        let layer = AVCaptureVideoPreviewLayer(session: session)
        layer.videoGravity = .resizeAspectFill
        layer.frame = view.bounds
        view.layer.addSublayer(layer)
        preview = layer
        return true
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        preview?.frame = view.bounds
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        queue.async { [session] in if session.isRunning { session.stopRunning() } }
    }

    func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput objects: [AVMetadataObject],
                        from connection: AVCaptureConnection) {
        guard !done, let code = objects.first as? AVMetadataMachineReadableCodeObject,
              let text = code.stringValue else { return }
        done = true
        queue.async { [session] in session.stopRunning() }
        found(text)
    }
}
