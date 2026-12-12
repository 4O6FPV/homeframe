import SwiftUI
import UIKit
import WebKit

/// The board's part of the app's window as a JPEG: the page and whatever the
/// app draws over it (the notice, an alarm ringing, black for "off"), which
/// is what somebody standing in front of the screen sees. One pixel per
/// point, so a place in the picture is the same place in the page's CSS
/// pixels, which is how the admin turns a click on the picture into a tap.
extension PageBridge: GlassCapturing {
    func jpeg(quality: Double) -> Data? {
        guard let view = webView, let window = view.window,
              view.bounds.width >= 1, view.bounds.height >= 1 else { return nil }
        let frame = view.convert(view.bounds, to: window)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = true
        let image = UIGraphicsImageRenderer(size: frame.size, format: format).image { _ in
            window.drawHierarchy(
                in: CGRect(x: -frame.minX, y: -frame.minY,
                           width: window.bounds.width, height: window.bounds.height),
                afterScreenUpdates: false)
        }
        return image.jpegData(compressionQuality: quality)
    }
}

/// The notice on the glass while an admin looks at the screen: at the top,
/// in the middle, over the board and over a dark screen alike. It takes no
/// touches.
struct RemoteViewNotice: View {
    @ObservedObject var remote: RemoteView

    var body: some View {
        VStack {
            if remote.watched {
                HStack(spacing: 8) {
                    Image(systemName: "eye.fill")
                    Text(L10n.remoteViewWatched)
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                }
                .font(.footnote.weight(.semibold))
                .foregroundColor(.white)
                .padding(.horizontal, 14)
                .padding(.vertical, 9)
                .background(Capsule().fill(Color(red: 0.72, green: 0.18, blue: 0.12)))
                .overlay(Capsule().stroke(Color.white.opacity(0.35), lineWidth: 1))
                .padding(.top, 10)
                .padding(.horizontal, 16)
                .transition(.move(edge: .top).combined(with: .opacity))
                .accessibilityElement(children: .combine)
            }
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .allowsHitTesting(false)
        .animation(.easeOut(duration: 0.2), value: remote.watched)
    }
}
