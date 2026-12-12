import SwiftUI

/// The first run: find the server or type its address, then show the code the
/// admin adopts (the Android app's first screen, SetupViews.kt).
struct SetupView: View {
    @ObservedObject var model: PairingModel
    /// Back to "How will you use this device?".
    var changeUse: () -> Void = {}
    @FocusState private var addressFocused: Bool

    var body: some View {
        ZStack {
            Theme.paper.ignoresSafeArea()
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    Text(L10n.setupTitle)
                        .font(.largeTitle.weight(.semibold))
                        .foregroundStyle(Theme.ink)
                        .accessibilityAddTraits(.isHeader)
                    step
                    if let problem = model.problem {
                        Text(words(for: problem))
                            .font(.body)
                            .foregroundStyle(Theme.alert)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .frame(maxWidth: 620, alignment: .leading)
                .padding(Theme.margin)
                .frame(maxWidth: .infinity)
            }
        }
        .sheet(isPresented: $model.scanning) {
            ScannerSheet(found: { model.scanned($0) }, unavailable: { model.scanUnavailable() },
                         cancel: { model.scanning = false })
        }
    }

    @ViewBuilder private var step: some View {
        switch model.step {
        case .looking:
            progress(L10n.setupLooking)
        case .tryingKnown:
            progress(L10n.setupTryingKnown)
        case .connecting:
            progress(L10n.setupConnecting)
        case .choose(let found):
            choose(found)
        case .code(let server, let code, let invited):
            codeCard(server: server, code: code, invited: invited)
        }
    }

    private func progress(_ words: String) -> some View {
        HStack(spacing: 14) {
            ProgressView().tint(Theme.accent)
            Text(words).font(.title3).foregroundStyle(Theme.dim)
        }
    }

    @ViewBuilder private func choose(_ found: [FoundServer]) -> some View {
        if found.count > 1 {
            Text(L10n.setupWhichServer).font(.title3).foregroundStyle(Theme.ink)
            VStack(spacing: 10) {
                ForEach(found) { server in
                    Button {
                        model.pair(with: server.base)
                    } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(server.name)
                            Text(server.base).font(.subheadline).foregroundStyle(Theme.dim)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .buttonStyle(QuietButtonStyle())
                }
            }
        }
        VStack(alignment: .leading, spacing: 12) {
            Text(L10n.setupAddressPrompt).font(.title3).foregroundStyle(Theme.ink)
            TextField(L10n.setupAddressPlaceholder, text: $model.typedAddress)
                .textInputAutocapitalization(.never)
                .disableAutocorrection(true)
                .keyboardType(.URL)
                .submitLabel(.go)
                .focused($addressFocused)
                .onSubmit { model.connectTyped() }
                .font(.title3.monospaced())
                .foregroundStyle(Theme.ink)
                .padding(.horizontal, 16)
                .frame(minHeight: 52)
                .background(Theme.card, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(Theme.rule))
                .accessibilityLabel(L10n.setupAddressPrompt)
            // Side by side where there is room; one under the other on a small phone.
            ViewThatFitsCompat {
                HStack(spacing: 12) { chooseButtons }
            } narrow: {
                VStack(alignment: .leading, spacing: 12) { chooseButtons }
            }
        }
        if found.isEmpty {
            Text(L10n.setupLocalNetwork)
                .font(.footnote)
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
        Button(L10n.setupChangeUse, action: changeUse)
            .font(.footnote.weight(.semibold))
            .foregroundStyle(Theme.dim)
            .frame(minHeight: 44)
    }

    @ViewBuilder private var chooseButtons: some View {
        Button(L10n.setupConnect) {
            addressFocused = false
            model.connectTyped()
        }
        .buttonStyle(PrimaryButtonStyle())
        Button(L10n.setupScan) {
            addressFocused = false
            model.scanning = true
        }
        .buttonStyle(QuietButtonStyle())
        Button(L10n.setupSearchAgain) { model.search() }
            .buttonStyle(QuietButtonStyle())
    }

    private func codeCard(server: String, code: String, invited: Bool) -> some View {
        VStack(alignment: .leading, spacing: 20) {
            Text(invited ? L10n.setupCodeInvited
                 : model.use == .personal ? L10n.setupCodePersonal : L10n.setupCodeRoom)
                .font(.title3)
                .foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
            Text(PairLogic.shown(code))
                .font(.system(size: 88, weight: .semibold, design: .monospaced))
                .minimumScaleFactor(0.4)
                .lineLimit(1)
                .foregroundStyle(Theme.accent)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 28)
                .background(Theme.card, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).stroke(Theme.rule))
                .accessibilityLabel(L10n.setupCodeSpoken(PairLogic.spoken(code)))
            Text(L10n.setupServer(server)).font(.callout).foregroundStyle(Theme.dim)
            Button(L10n.setupOtherServer) { model.useAnotherServer() }
                .buttonStyle(QuietButtonStyle())
        }
    }

    private func words(for problem: PairingModel.Problem) -> String {
        switch problem {
        case .badAddress: return L10n.setupBadAddress
        case .cannotReach(let server): return L10n.setupCantReach(server)
        case .lostServer: return L10n.setupLostServer
        case .couldNotSave: return L10n.setupCouldNotSave
        case .notOurCode: return L10n.setupScanNotOurs
        case .noCamera: return L10n.setupScanNoCamera
        case .refused(.notOnHomeNetwork): return L10n.setupRefusedNetwork
        case .refused(.tooMany): return L10n.setupRefusedTooMany
        case .refused(.serverTooOld): return L10n.setupRefusedTooOld
        case .refused(.other(let status)): return L10n.setupRefusedOther(String(status))
        }
    }
}

/// Its first content when that fits the width, else the second: SwiftUI's
/// `ViewThatFits` where there is one (iOS 16), and on iOS 15 a choice by the
/// screen's width.
struct ViewThatFitsCompat<Wide: View, Narrow: View>: View {
    private let wide: () -> Wide
    private let narrow: () -> Narrow

    init(@ViewBuilder _ wide: @escaping () -> Wide, @ViewBuilder narrow: @escaping () -> Narrow) {
        self.wide = wide
        self.narrow = narrow
    }

    var body: some View {
        if #available(iOS 16.0, *) {
            ViewThatFits(in: .horizontal) {
                wide()
                narrow()
            }
        } else if UIScreen.main.bounds.width >= 500 {
            wide()
        } else {
            narrow()
        }
    }
}
