import SwiftUI
import UIKit

struct SettingsView: View {
    @AppStorage("serverURL") private var serverURL = ""
    @AppStorage("apiKey") private var apiKey = ""
    @State private var info = ""
    @State private var authorized: Bool?
    @State private var source = SourceInfo()
    @State private var phone = ""
    @State private var code = ""
    @State private var password = ""
    @State private var codeSent = false
    @State private var staticSourceOnly = false

    var body: some View {
        NavigationStack {
            Form {
                Section("رابط السورس") {
                    TextField("الصق رابط source.json أو رابط السيرفر", text: $serverURL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.URL)
                        .textContentType(.URL)

                    Button("حفظ رابط السورس") {
                        let cleaned = serverURL.trimmingCharacters(in: .whitespacesAndNewlines)
                        guard isValidSourceURL(cleaned) else {
                            info = "أدخل رابطاً صحيحاً يبدأ بـ https:// أو http://"
                            return
                        }
                        serverURL = cleaned
                        info = "تم حفظ رابط السورس على الجهاز ✅"
                    }

                    SecureField("API Key (اختياري)", text: $apiKey)
                    Button("اختبار الاتصال") { run { try await connect() } }
                }

                if authorized != nil {
                    Section("معلومات السورس") {
                        TextField("اسم السورس", text: $source.name)
                        TextField("المعرّف (identifier)", text: $source.identifier)
                            .textInputAutocapitalization(.never)
                        TextField("وصف قصير", text: $source.subtitle)
                        TextField("وصف", text: $source.description, axis: .vertical)
                        TextField("رابط الأيقونة", text: $source.iconURL)
                            .textInputAutocapitalization(.never)
                        if !staticSourceOnly {
                            Button("حفظ") {
                                run { try await API.saveSource(source); info = "تم الحفظ ✅" }
                            }
                        }
                    }

                    if staticSourceOnly {
                        Section("وضع السورس الثابت") {
                            Text("تم الاتصال بملف source.json بنجاح. GitHub Pages يدعم عرض التطبيقات فقط؛ الرفع وتسجيل تليجرام والتعديل والحذف تحتاج إلى تشغيل server على استضافة تدعم Python.")
                                .font(.footnote)
                        }
                    } else {
                    Section("تليجرام") {
                        Label(authorized == true ? "مسجّل الدخول" : "غير مسجّل",
                              systemImage: authorized == true ? "checkmark.circle.fill" : "xmark.circle")
                        if authorized != true {
                            TextField("+9665xxxxxxxx", text: $phone).keyboardType(.phonePad)
                            Button("إرسال الكود") {
                                run { try await API.sendCode(phone: phone); codeSent = true; info = "تم إرسال الكود إلى تليجرام" }
                            }
                            if codeSent {
                                TextField("الكود", text: $code).keyboardType(.numberPad)
                                SecureField("كلمة مرور التحقق بخطوتين (إن وجدت)", text: $password)
                                Button("تأكيد") {
                                    run {
                                        try await API.verify(code: code, password: password)
                                        authorized = try await API.tgStatus()
                                        info = "تم تسجيل الدخول ✅"
                                    }
                                }
                            }
                        }
                    }
                    }
                }

                if !info.isEmpty { Section { Text(info).font(.footnote) } }
            }
            .navigationTitle("الإعدادات")
            .task { if !serverURL.isEmpty { run { try await connect() } } }
        }
    }

    func connect() async throws {
        let cleanedURL = serverURL.trimmingCharacters(in: .whitespacesAndNewlines)
        guard isValidSourceURL(cleanedURL) else {
            throw APIError.noServer
        }
        serverURL = cleanedURL

        // GitHub Pages serves static JSON files, not the dynamic /api/tg/status endpoint.
        // Try the Telegram API first; if it is unavailable, fall back to source.json.
        do {
            authorized = try await API.tgStatus()
            staticSourceOnly = false
        } catch {
            authorized = false
            staticSourceOnly = true
        }

        // This succeeds against either the live server (/api/source) or static Pages (/source.json).
        source = try await API.source()
        info = staticSourceOnly
            ? "تم الاتصال بالسورس الثابت ✅"
            : "تم الاتصال بالسيرفر ✅"
    }

    private func isValidSourceURL(_ value: String) -> Bool {
        guard let components = URLComponents(string: value),
              let scheme = components.scheme?.lowercased(),
              scheme == "https" || scheme == "http",
              let host = components.host, !host.isEmpty else {
            return false
        }
        return true
    }

    func run(_ block: @escaping () async throws -> Void) {
        Task {
            do { try await block() }
            catch { info = error.localizedDescription }
        }
    }
}
