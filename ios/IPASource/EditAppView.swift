import SwiftUI

struct EditAppView: View {
    @State private var app: AppItem
    let onSaved: () -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var errorText: String?
    @State private var saving = false

    init(app: AppItem, onSaved: @escaping () -> Void) {
        _app = State(initialValue: app)
        self.onSaved = onSaved
    }

    private func opt(_ kp: WritableKeyPath<AppItem, String?>) -> Binding<String> {
        Binding(get: { app[keyPath: kp] ?? "" },
                set: { app[keyPath: kp] = $0.isEmpty ? nil : $0 })
    }

    var body: some View {
        Form {
            Section("المعلومات") {
                TextField("الاسم", text: $app.name)
                TextField("المطوّر", text: opt(\.developerName))
                TextField("وصف قصير", text: opt(\.subtitle))
                TextField("الوصف الكامل", text: opt(\.localizedDescription), axis: .vertical)
                    .lineLimit(3...8)
            }
            Section("المظهر") {
                TextField("رابط الأيقونة", text: opt(\.iconURL))
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                TextField("لون التطبيق (مثال: #FF9500)", text: opt(\.tintColor))
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
            }
            Section("الإصدارات (اسحب للحذف)") {
                ForEach(app.versions, id: \.version) { v in
                    VStack(alignment: .leading) {
                        Text(v.version).font(.headline)
                        Text("\(v.date ?? "") • \(ByteCountFormatter.string(fromByteCount: Int64(v.size ?? 0), countStyle: .file))")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
                .onDelete(perform: deleteVersions)
            }
            Section("Bundle ID") {
                Text(app.bundleIdentifier).font(.footnote).textSelection(.enabled)
            }
        }
        .navigationTitle(app.name)
        .toolbar {
            Button("حفظ") { save() }.disabled(saving)
        }
        .alert("خطأ", isPresented: Binding(get: { errorText != nil }, set: { if !$0 { errorText = nil } })) {
            Button("حسناً", role: .cancel) {}
        } message: { Text(errorText ?? "") }
    }

    func save() {
        saving = true
        Task {
            do {
                app = try await API.updateApp(app)
                onSaved()
                dismiss()
            } catch { errorText = error.localizedDescription }
            saving = false
        }
    }

    func deleteVersions(at offsets: IndexSet) {
        let targets = offsets.map { app.versions[$0] }
        Task {
            for v in targets {
                do {
                    try await API.deleteVersion(app.bundleIdentifier, v.version)
                    app.versions.removeAll { $0.version == v.version }
                } catch { errorText = error.localizedDescription }
            }
            onSaved()
            if app.versions.isEmpty { dismiss() }
        }
    }
}
