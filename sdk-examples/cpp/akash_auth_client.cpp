#include "akash_auth_client.h"

#include <curl/curl.h>
#include <nlohmann/json.hpp>

#include <stdexcept>
#include <utility>

using json = nlohmann::json;

namespace akash {

namespace {
std::size_t writeCallback(char* data, std::size_t size, std::size_t count, void* userData) {
    auto* buffer = static_cast<std::string*>(userData);
    buffer->append(data, size * count);
    return size * count;
}

void requireOk(const json& payload) {
    if (payload.contains("valid") && payload["valid"].is_boolean() && !payload["valid"].get<bool>()) {
        throw AuthError(payload.value("reason", "UNKNOWN"), 403);
    }
    const std::string reason = payload.value("reason", "");
    if (!reason.empty() && reason != "OK" && reason != "AUTH_OK" && !payload.contains("valid")) {
        throw AuthError(reason, 403);
    }
}
}  // namespace

AuthError::AuthError(const std::string& reason, long statusCode)
    : std::runtime_error("AKASH AUTH failed: " + reason),
      reason(reason),
      statusCode(statusCode) {}

Client::Client(std::string apiUrl, std::string appId, std::string appSecret)
    : apiUrl_(std::move(apiUrl)),
      appId_(std::move(appId)),
      appSecret_(std::move(appSecret)) {
    curl_global_init(CURL_GLOBAL_DEFAULT);
}

std::string Client::credentialFields() const {
    json fields;
    fields["app_id"] = appId_;
    if (!appSecret_.empty()) {
        fields["app_secret"] = appSecret_;
    }
    return fields.dump();
}

std::string Client::post(const std::string& path, const std::string& body) {
    CURL* curl = curl_easy_init();
    if (!curl) {
        throw AuthError("CURL_INIT_FAILED", 0);
    }

    std::string response;
    curl_slist* headers = nullptr;
    headers = curl_slist_append(headers, "Content-Type: application/json");
    curl_easy_setopt(curl, CURLOPT_URL, (apiUrl_ + path).c_str());
    curl_easy_setopt(curl, CURLOPT_HTTPHEADER, headers);
    curl_easy_setopt(curl, CURLOPT_POST, 1L);
    curl_easy_setopt(curl, CURLOPT_POSTFIELDS, body.c_str());
    curl_easy_setopt(curl, CURLOPT_WRITEFUNCTION, writeCallback);
    curl_easy_setopt(curl, CURLOPT_WRITEDATA, &response);
    curl_easy_setopt(curl, CURLOPT_TIMEOUT, 10L);
    curl_easy_setopt(curl, CURLOPT_USERAGENT, "akash-auth-cpp/1.0");

    const CURLcode code = curl_easy_perform(curl);
    long statusCode = 0;
    curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &statusCode);
    curl_slist_free_all(headers);
    curl_easy_cleanup(curl);

    if (code != CURLE_OK) {
        throw AuthError(curl_easy_strerror(code), 0);
    }
    if (statusCode >= 400) {
        throw AuthError("HTTP_" + std::to_string(statusCode), statusCode);
    }
    return response;
}

std::string Client::verifyApplication() {
    const std::string response = post("/api/sdk/apps/verify", credentialFields());
    const json payload = json::parse(response);
    requireOk(payload);
    return payload.value("reason", "OK");
}

std::string Client::verifyLicense(const std::string& keyString,
                                  const std::string& deviceId,
                                  const std::string& platform,
                                  const std::string& appVersion) {
    json request = json::parse(credentialFields());
    request["key_string"] = keyString;
    request["device_id"] = deviceId;
    request["platform"] = platform;
    request["app_version"] = appVersion;
    const json payload = json::parse(post("/api/sdk/licenses/verify", request.dump()));
    requireOk(payload);
    return payload.value("reason", "OK");
}

std::string Client::licenseStatus(const std::string& keyString) {
    json request = json::parse(credentialFields());
    request["key_string"] = keyString;
    const json payload = json::parse(post("/api/sdk/licenses/status", request.dump()));
    requireOk(payload);
    return payload.value("reason", "OK");
}

AuthResult Client::authenticate(const std::string& keyString,
                                const std::string& username,
                                const std::string& deviceId,
                                const std::string& platform,
                                const std::string& appVersion) {
    json request = json::parse(credentialFields());
    request["key_string"] = keyString;
    request["username"] = username;
    request["device_id"] = deviceId;
    request["platform"] = platform;
    request["app_version"] = appVersion;
    const json payload = json::parse(post("/api/sdk/auth/login", request.dump()));
    requireOk(payload);
    if (payload.value("reason", "") != "AUTH_OK") {
        throw AuthError(payload.value("reason", "AUTH_FAILED"), 403);
    }
    return AuthResult{
        payload.value("session_token", ""),
        payload.value("application_id", ""),
        payload.value("license_key_id", ""),
        payload.value("device_id", ""),
        payload.value("expires_at", ""),
    };
}

std::string Client::validateSession(const std::string& sessionToken) {
    const json payload = json::parse(
        post("/api/sdk/auth/validate", json{{"session_token", sessionToken}}.dump())
    );
    requireOk(payload);
    return payload.value("reason", "OK");
}

std::string Client::validateDevice(const std::string& sessionToken, const std::string& deviceId) {
    const json payload = json::parse(
        post("/api/sdk/devices/validate",
             json{{"session_token", sessionToken}, {"device_id", deviceId}}.dump())
    );
    requireOk(payload);
    return payload.value("reason", "OK");
}

}  // namespace akash
