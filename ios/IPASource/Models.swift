import Foundation

struct AppVersion: Codable, Hashable {
    var version: String
    var date: String?
    var size: Int?
    var downloadURL: String
    var localizedDescription: String?
    var minOSVersion: String?
}

struct AppItem: Codable, Identifiable, Hashable {
    var id: String { bundleIdentifier }
    var name: String
    var bundleIdentifier: String
    var developerName: String?
    var subtitle: String?
    var localizedDescription: String?
    var iconURL: String?
    var tintColor: String?
    var versions: [AppVersion]

    enum CodingKeys: String, CodingKey {
        case name, bundleIdentifier, developerName, subtitle, localizedDescription, iconURL, tintColor, versions
    }
}

struct SourceInfo: Codable {
    var name = ""
    var identifier = ""
    var subtitle = ""
    var description = ""
    var iconURL = ""
}

struct Job: Codable, Identifiable {
    var id: String
    var link: String
    var status: String
    var total: Int
    var done: Int
    var current: String?
    var progress: Int
    var errors: [String]
    var error: String?

    enum CodingKeys: String, CodingKey {
        case id, link, status, total, done, current, progress, errors, error
    }
}
