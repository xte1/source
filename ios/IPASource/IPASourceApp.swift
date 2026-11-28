import SwiftUI

@main
struct IPASourceApp: App {
    var body: some Scene {
        WindowGroup { RootView() }
    }
}

struct RootView: View {
    var body: some View {
        TabView {
            AppsView().tabItem { Label("التطبيقات", systemImage: "square.grid.2x2") }
            ChannelView().tabItem { Label("القناة", systemImage: "paperplane") }
            UploadView().tabItem { Label("رفع", systemImage: "square.and.arrow.up") }
            SettingsView().tabItem { Label("الإعدادات", systemImage: "gear") }
        }
    }
}
