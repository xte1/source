import SwiftUI

struct AppsView: View {
    @State private var apps: [AppItem] = []
    @State private var errorText: String?

    var body: some View {
        NavigationStack {
            List {
                ForEach(apps) { app in
                    NavigationLink {
                        EditAppView(app: app, onSaved: { Task { await load() } })
                    } label: {
                        AppRow(app: app)
                    }
                }
                .onDelete(perform: delete)
            }
            .overlay {
                if apps.isEmpty { Text("لا توجد تطبيقات بعد").foregroundStyle(.secondary) }
            }
            .navigationTitle("التطبيقات (\(apps.count))")
            .refreshable { await load() }
            .task { await load() }
            .alert("خطأ", isPresented: Binding(get: { errorText != nil }, set: { if !$0 { errorText = nil } })) {
                Button("حسناً", role: .cancel) {}
            } message: { Text(errorText ?? "") }
        }
    }

    func load() async {
        do { apps = try await API.apps() }
        catch { errorText = error.localizedDescription }
    }

    func delete(at offsets: IndexSet) {
        let targets = offsets.map { apps[$0] }
        Task {
            for a in targets {
                do { try await API.deleteApp(a.bundleIdentifier) }
                catch { errorText = error.localizedDescription }
            }
            await load()
        }
    }
}

struct AppRow: View {
    let app: AppItem
    var body: some View {
        HStack(spacing: 12) {
            AsyncImage(url: URL(string: app.iconURL ?? "")) { image in
                image.resizable()
            } placeholder: {
                Color.gray.opacity(0.2)
            }
            .frame(width: 48, height: 48)
            .clipShape(RoundedRectangle(cornerRadius: 11))
            VStack(alignment: .leading, spacing: 2) {
                Text(app.name).font(.headline)
                Text(app.bundleIdentifier).font(.caption).foregroundStyle(.secondary)
                Text("v\(app.versions.first?.version ?? "-") • \(app.versions.count) إصدار")
                    .font(.caption2).foregroundStyle(.secondary)
            }
        }
    }
}
