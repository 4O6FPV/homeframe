import SwiftUI

/// The first run: find the server, show the code, wait. Nothing is typed
/// unless the network search finds nothing.
struct TVSetupView: View {
    @ObservedObject var model: TVPairingModel

    var body: some View {
        ZStack {
            TVGround()
            HStack(alignment: .top, spacing: 90) {
                VStack(alignment: .leading, spacing: 22) {
                    Text(TVL10n.setupTitle)
                        .font(TVStyle.font(68, .light))
                        .foregroundStyle(.white)
                    Text(TVL10n.setupIntro)
                        .font(TVStyle.body)
                        .foregroundStyle(TVStyle.sub)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    Text(TVL10n.setupLimits)
                        .font(TVStyle.font(25))
                        .foregroundStyle(TVStyle.faint)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(width: 640, alignment: .leading)
                VStack(alignment: .leading, spacing: 26) {
                    step
                    if let words = problemWords {
                        Label(words, systemImage: "exclamationmark.triangle.fill")
                            .font(TVStyle.font(28))
                            .foregroundStyle(Theme.alert)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier("setup-problem")
                    }
                    Spacer()
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.horizontal, TVStyle.marginX + 20)
            .padding(.vertical, TVStyle.marginY + 30)
        }
    }

    @ViewBuilder private var step: some View {
        switch model.step {
        case .looking:
            waiting(TVL10n.setupLooking)
        case .tryingKnown:
            waiting(TVL10n.setupTryingKnown)
        case .connecting(let server):
            waiting(TVL10n.setupAsking(server))
        case .code(let server, let code):
            VStack(alignment: .leading, spacing: 18) {
                Text(TVL10n.setupCodeHeading)
                    .font(TVStyle.font(25, .semibold)).kerning(1.2)
                    .foregroundStyle(TVStyle.sub)
                Text(PairLogic.shown(code))
                    .font(.system(size: 170, weight: .light, design: .rounded).monospacedDigit())
                    .foregroundStyle(.white)
                    .minimumScaleFactor(0.6)
                    .lineLimit(1)
                    .accessibilityLabel(TVL10n.setupCodeSpoken(PairLogic.spoken(code)))
                    .accessibilityIdentifier("pair-code")
                Text(TVL10n.setupCodeSteps)
                    .font(TVStyle.body)
                    .foregroundStyle(.white)
                    .fixedSize(horizontal: false, vertical: true)
                Text(TVL10n.setupServer(server))
                    .font(TVStyle.font(25))
                    .foregroundStyle(TVStyle.faint)
                TVPillButton(title: TVL10n.setupOtherServer, symbol: nil) { model.useAnotherServer() }
                    .padding(.top, 10)
            }
        case .choose(let found):
            VStack(alignment: .leading, spacing: 20) {
                if found.isEmpty {
                    Text(TVL10n.setupNothingAnswered).font(TVStyle.body).foregroundStyle(.white)
                } else {
                    Text(TVL10n.setupWhichServer).font(TVStyle.body).foregroundStyle(.white)
                    ForEach(found) { server in
                        TVPillButton(title: server.name, symbol: "server.rack") { model.pair(with: server.base) }
                    }
                }
                Text(TVL10n.setupAddressPrompt)
                    .font(TVStyle.font(27)).foregroundStyle(TVStyle.sub)
                    .padding(.top, 10)
                TextField(TVL10n.setupAddressPlaceholder, text: $model.typedAddress)
                    .keyboardType(.URL)
                    .autocorrectionDisabled()
                    .textInputAutocapitalization(.never)
                    .frame(width: 700)
                    .onSubmit { model.connectTyped() }
                HStack(spacing: 24) {
                    TVPillButton(title: TVL10n.setupConnect, symbol: nil) { model.connectTyped() }
                    TVPillButton(title: TVL10n.setupSearchAgain, symbol: "arrow.clockwise") { model.search() }
                }
            }
        }
    }

    private func waiting(_ words: String) -> some View {
        HStack(spacing: 24) {
            ProgressView()
            Text(words).font(TVStyle.body).foregroundStyle(.white)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.top, 20)
    }

    private var problemWords: String? {
        switch model.problem {
        case nil: return nil
        case .badAddress: return TVL10n.setupBadAddress
        case .cannotReach(let server): return TVL10n.setupCantReach(server)
        case .lostServer: return TVL10n.setupLostServer
        case .couldNotSave: return TVL10n.setupCouldNotSave
        case .refused(let refusal):
            switch refusal {
            case .notOnHomeNetwork: return TVL10n.setupRefusedNetwork
            case .tooMany: return TVL10n.setupRefusedTooMany
            case .serverTooOld: return TVL10n.setupRefusedOld
            case .other(let status): return TVL10n.setupRefusedOther("\(status)")
            }
        }
    }
}
