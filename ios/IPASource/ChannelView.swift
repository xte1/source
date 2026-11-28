import SwiftUI

struct ChannelView: View {
    @State private var link = ""
    @State private var limit = 50
    @State private var onlyNew = true
    @State private var jobs: [Job] = []
    @State private var errorText: String?

    var body: some View {
        NavigationStack {
            Form {
                Section("رابط قناة تليجرام") {
                    TextField("https://t.me/channel", text: $link)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.URL)
                    Stepper("عدد الملفات للفحص: \(limit)", value: $limit, in: 10...1000, step: 10)
                    Toggle("الجديد فقط (تخطي ما تم رفعه)", isOn: $onlyNew)
                    Button("جلب ورفع التطبيقات") { start() }
                        .disabled(link.trimmingCharacters(in: .whitespaces).isEmpty)
                }
                Section("المهام") {
                    if jobs.isEmpty { Text("لا توجد مهام").foregroundStyle(.secondary) }
                    ForEach(jobs) { JobRow(job: $0) }
                }
            }
            .navigationTitle("القناة")
            .task {
                while !Task.isCancelled {
                    if let j = try? await API.jobs() { jobs = j }
                    try? await Task.sleep(nanoseconds: 2_000_000_000)
                }
            }
            .alert("خطأ", isPresented: Binding(get: { errorText != nil }, set: { if !$0 { errorText = nil } })) {
                Button("حسناً", role: .cancel) {}
            } message: { Text(errorText ?? "") }
        }
    }

    func start() {
        Task {
            do { try await API.scan(link: link, limit: limit, onlyNew: onlyNew) }
            catch { errorText = error.localizedDescription }
        }
    }
}

struct JobRow: View {
    let job: Job
    private var statusText: String {
        switch job.status {
        case "starting": return "جاري البدء…"
        case "scanning": return "فحص القناة…"
        case "downloading": return "تحميل ومعالجة"
        case "finished": return "اكتملت ✅"
        case "failed": return "فشلت ❌"
        default: return job.status
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(job.link).font(.footnote).lineLimit(1)
            Text("\(statusText) — \(job.done)/\(job.total)").font(.subheadline)
            if job.status == "downloading" {
                if let c = job.current { Text(c).font(.caption).foregroundStyle(.secondary).lineLimit(1) }
                ProgressView(value: Double(job.progress), total: 100)
            }
            if let e = job.error { Text(e).font(.caption).foregroundStyle(.red) }
            ForEach(job.errors, id: \.self) { Text($0).font(.caption2).foregroundStyle(.red) }
        }
    }
}
