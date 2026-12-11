import SwiftUI

/// The first run: find the server or type its address, then show the code the
/// admin adopts (the Android app's first screen, SetupViews.kt).
struct SetupView: View {
    @Bindable var model: PairingModel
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
                .padding(40)
                .frame(maxWidth: .infinity)
            }
            .scrollBounceBehavior(.basedOnSize)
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
        case .code(let server, let code):
            codeCard(server: server, code: code)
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
                .autocorrectionDisabled()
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
            HStack(spacing: 12) {
                Button(L10n.setupConnect) {
                    addressFocused = false
                    model.connectTyped()
                }
                .buttonStyle(PrimaryButtonStyle())
                Button(L10n.setupSearchAgain) { model.search() }
                    .buttonStyle(QuietButtonStyle())
            }
        }
        if found.isEmpty {
            Text(L10n.setupLocalNetwork)
                .font(.footnote)
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func codeCard(server: String, code: String) -> some View {
        VStack(alignment: .leading, spacing: 20) {
            Text(L10n.setupCodeInstructions)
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
        case .refused(.notOnHomeNetwork): return L10n.setupRefusedNetwork
        case .refused(.tooMany): return L10n.setupRefusedTooMany
        case .refused(.serverTooOld): return L10n.setupRefusedTooOld
        case .refused(.other(let status)): return L10n.setupRefusedOther(String(status))
        }
    }
}
