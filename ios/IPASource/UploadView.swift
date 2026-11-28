import SwiftUI
import UniformTypeIdentifiers
import UIKit

struct UploadView: View {
    @State private var picking = false
    @State private var uploading = false
    @State private var status = ""

    var body: some View {
        NavigationStack {
            VStack(spacing: 16) {
                Button { picking = true } label: {
                    Label("اختيار ملف IPA", systemImage: "doc.badge.plus")
                }
                .buttonStyle(.borderedProminent)
                .disabled(uploading)
                if uploading { ProgressView() }
                Text(status).foregroundStyle(.secondary).multilineTextAlignment(.center)
                Text("أبقِ التطبيق مفتوحاً أثناء الرفع.").font(.footnote).foregroundStyle(.secondary)
            }
            .padding()
            .navigationTitle("رفع يدوي")
            .fileImporter(isPresented: $picking,
                          allowedContentTypes: [UTType(filenameExtension: "ipa") ?? .data]) { result in
                switch result {
                case .success(let url): upload(url)
                case .failure(let e): status = e.localizedDescription
                }
            }
        }
    }

    func upload(_ url: URL) {
        uploading = true
        status = "جاري الرفع…"
        UIApplication.shared.isIdleTimerDisabled = true
        Task {
            let access = url.startAccessingSecurityScopedResource()
            do {
                let app = try await API.upload(url)
                status = "تمت إضافة \(app.name) \(app.versions.first?.version ?? "") ✅"
            } catch {
                status = error.localizedDescription
            }
            if access { url.stopAccessingSecurityScopedResource() }
            uploading = false
            UIApplication.shared.isIdleTimerDisabled = false
        }
    }
}
