import SwiftUI

/// About this TV, what an Apple TV cannot do, and setting it up again. The
/// TV's look and what it shows are set in the Homeframe admin, as for every screen.
struct TVSettingsView: View {
    @ObservedObject var house: TVHouse
    let app: TVAppModel
    @State private var confirm = false

    var body: some View {
        ZStack {
            TVGround()
            HStack(alignment: .top, spacing: 80) {
                VStack(alignment: .leading, spacing: 28) {
                    TVScreenTitle(title: TVL10n.settings,
                                  detail: house.bundle.name.isEmpty ? house.tvId : house.bundle.name)
                    TVCard(title: TVL10n.settingsAbout) {
                        fact(TVL10n.settingsRoom, house.room.replacingOccurrences(of: "_", with: " ").capitalizedFirst)
                        fact(TVL10n.settingsServer, house.server.hub)
                        fact(TVL10n.settingsStatus, status)
                        fact(TVL10n.settingsVersion, TVAppInfo.version)
                    }
                    TVPillButton(title: TVL10n.settingsSetUpAgain, symbol: "arrow.triangle.2.circlepath") {
                        confirm = true
                    }
                    .accessibilityIdentifier("settings-unpair")
                    Spacer()
                }
                .frame(width: 800, alignment: .leading)
                VStack(alignment: .leading, spacing: 18) {
                    TVCard(title: TVL10n.settingsLimitsTitle) {
                        ForEach([TVL10n.limitOpenOnly, TVL10n.limitDoorbell,
                                 house.config.cameraLiveBase.isEmpty ? TVL10n.limitCameras : TVL10n.limitCamerasLive,
                                 TVL10n.limitAdmin], id: \.self) { words in
                            HStack(alignment: .firstTextBaseline, spacing: 14) {
                                Circle().fill(TVStyle.sub).frame(width: 8, height: 8)
                                    .alignmentGuide(.firstTextBaseline) { $0[.bottom] + 6 }
                                Text(words).font(TVStyle.font(27)).foregroundStyle(.white)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                    Spacer()
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.top, 118)
            }
            .padding(.horizontal, TVStyle.marginX + 20)
            .padding(.vertical, TVStyle.marginY)
        }
        .alert(TVL10n.settingsSetUpAgainAsk, isPresented: $confirm) {
            Button(TVL10n.settingsSetUpAgain, role: .destructive) { app.unpair() }
            Button(TVL10n.cancel, role: .cancel) {}
        } message: {
            Text(TVL10n.settingsSetUpAgainDetail)
        }
        .toolbar(.hidden, for: .navigationBar)
    }

    private var status: String {
        if !house.hubConnected { return TVL10n.statusNoServer }
        return house.haConnected ? TVL10n.statusConnected : TVL10n.statusNoHA
    }

    private func fact(_ name: String, _ value: String) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Text(name).font(TVStyle.font(27)).foregroundStyle(TVStyle.sub).frame(width: 220, alignment: .leading)
            Text(value).font(TVStyle.font(29)).foregroundStyle(.white).lineLimit(1).minimumScaleFactor(0.7)
        }
        .accessibilityElement(children: .combine)
    }
}
