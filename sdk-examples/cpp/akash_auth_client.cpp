#include "akash_auth_client.h"

#include <curl/curl.h>
#include <nlohmann/json.hpp>
#include <openssl/evp.h>

#include <chrono>
#include <cstdlib>
#include <iomanip>
#include <random>
#include <sstream>
#include <stdexcept>
#include <utility>
#include <vector>

#ifdef _WIN32
#include <windows.h>
#endif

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

std::vector<unsigned char> hexToBytes(const std::string& hex) {
    if (hex.size() % 2 != 0) return {};
    std::vector<unsigned char> bytes;
    bytes.reserve(hex.size() / 2);
    for (std::size_t i = 0; i < hex.size(); i += 2) {
        unsigned int value = 0;
        std::stringstream ss;
        ss << std::hex << hex.substr(i, 2);
        if (!(ss >> value)) return {};
        bytes.push_back(static_cast<unsigned char>(value));
    }
    return bytes;
}

bool isDebuggerAttached() {
    // Full battery from akash_anti_crack.h: PEB flags, debug port, hardware
    // breakpoints, debugger windows/tools, clock drift. Empty = clean.
    return !akash::antidebug::detectReason().empty();
}

void requireImageIntact() {
    // Self-seal check: a patched .exe fails here on every heartbeat.
    if (akash::selfseal::verify() == akash::selfseal::SealStatus::Tampered) {
        throw AuthError("BINARY_TAMPERED", 403);
    }
}
}  // namespace

AuthError::AuthError(const std::string& reason, long statusCode)
    : std::runtime_error("AKASH AUTH failed: " + reason),
      reason(reason),
      statusCode(statusCode) {}

Client::Client(std::string apiUrl,
               std::string appId,
               std::string appVersion,
               std::string signingPublicKeyHex,
               std::string appSecret)
    : apiUrl_(std::move(apiUrl)),
      appId_(std::move(appId)),
      appVersion_(std::move(appVersion)),
      signingPublicKeyHex_(std::move(signingPublicKeyHex)),
      appSecret_(std::move(appSecret)) {
    curl_global_init(CURL_GLOBAL_DEFAULT);
    // Capture the clean image hash; every later heartbeat re-verifies it.
    akash::selfseal::seal();
}

Client::~Client() {
    stopMainPageScanner();
}

std::string Client::generateNonceHex() {
    std::random_device rd;
    std::mt19937_64 gen(rd());
    std::uniform_int_distribution<unsigned long long> dist;
    std::ostringstream oss;
    oss << std::hex << std::setfill('0') << std::setw(16) << dist(gen) << std::setw(16) << dist(gen);
    return oss.str();
}

bool Client::verifyEd25519Proof(const std::string& signingPublicKeyHex,
                                const std::string& appId,
                                const std::string& appVersion,
                                const std::string& sessionToken,
                                const std::string& deviceId,
                                const std::string& nonce,
                                long long serverTime,
                                const std::string& status,
                                const std::string& signatureHex) {
    const auto nowSec = std::chrono::duration_cast<std::chrono::seconds>(
                            std::chrono::system_clock::now().time_since_epoch())
                            .count();
    if (std::llabs(nowSec - serverTime) > 300) {
        return false;
    }

    const auto pubBytes = hexToBytes(signingPublicKeyHex);
    const auto sigBytes = hexToBytes(signatureHex);
    if (pubBytes.size() != 32 || sigBytes.size() != 64) {
        return false;
    }

    const std::string message =
        appId + "|" + appVersion + "|" + sessionToken + "|" + deviceId + "|" + nonce + "|" +
        std::to_string(serverTime) + "|" + status;

    EVP_PKEY* pkey = EVP_PKEY_new_raw_public_key(EVP_PKEY_ED25519, nullptr, pubBytes.data(), pubBytes.size());
    if (!pkey) return false;

    EVP_MD_CTX* ctx = EVP_MD_CTX_new();
    bool verified = false;
    if (ctx && EVP_DigestVerifyInit(ctx, nullptr, nullptr, nullptr, pkey) == 1) {
        verified = EVP_DigestVerify(
                       ctx,
                       sigBytes.data(),
                       sigBytes.size(),
                       reinterpret_cast<const unsigned char*>(message.data()),
                       message.size()) == 1;
    }
    EVP_MD_CTX_free(ctx);
    EVP_PKEY_free(pkey);
    return verified;
}

void Client::requireSignedDecision(const std::string& signingPublicKeyHex,
                                   const std::string& appId,
                                   const std::string& appVersion,
                                   const std::string& subject,
                                   const std::string& deviceId,
                                   const std::string& sentNonce,
                                   bool valid,
                                   const std::string& reason,
                                   long long serverTime,
                                   const std::string& echoedNonce,
                                   const std::string& signatureHex) {
    // The echoed nonce must match what we sent - a MITM or replayed response
    // cannot know our fresh nonce.
    if (!sentNonce.empty() && echoedNonce != sentNonce) {
        throw AuthError("NONCE_MISMATCH", 403);
    }
    if (signingPublicKeyHex.empty()) {
        return;  // No key embedded: nothing to verify against (legacy mode).
    }
    if (signatureHex.empty()) {
        // valid=true without a signature is exactly what a fake server sends.
        if (valid) throw AuthError("UNSIGNED_DECISION", 403);
        return;  // Unsigned failures are tolerated (older server builds).
    }
    const std::string status = std::string(valid ? "1:" : "0:") + reason;
    if (!verifyEd25519Proof(signingPublicKeyHex, appId, appVersion, subject, deviceId,
                            echoedNonce, serverTime, status, signatureHex)) {
        throw AuthError("INVALID_SERVER_SIGNATURE", 403);
    }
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
    curl_easy_setopt(curl, CURLOPT_USERAGENT, "akash-auth-cpp/2.0");

    const CURLcode code = curl_easy_perform(curl);
    long statusCode = 0;
    curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &statusCode);
    curl_slist_free_all(headers);
    curl_easy_cleanup(curl);

    if (code != CURLE_OK) {
        throw AuthError(curl_easy_strerror(code), 0);
    }
    if (statusCode >= 400) {
        std::string reason = "HTTP_" + std::to_string(statusCode);
        try {
            const json err = json::parse(response);
            if (err.contains("detail") && err["detail"].is_string()) {
                reason = err["detail"].get<std::string>();
            }
        } catch (...) {
        }
        throw AuthError(reason, statusCode);
    }
    return response;
}

std::string Client::verifyApplication() {
    const std::string nonce = generateNonceHex();
    json request = json::parse(credentialFields());
    request["app_version"] = appVersion_;
    request["client_nonce"] = nonce;
    const json payload = json::parse(post("/api/sdk/apps/verify", request.dump()));
    requireSignedDecision(signingPublicKeyHex_, appId_, appVersion_, "", "", nonce,
                          payload.value("valid", false), payload.value("reason", ""),
                          payload.value("server_time", 0LL), payload.value("nonce", ""),
                          payload.value("signature", ""));
    requireOk(payload);
    return payload.value("reason", "OK");
}

std::string Client::verifyLicense(const std::string& keyString,
                                  const std::string& deviceId,
                                  const std::string& platform) {
    const std::string nonce = generateNonceHex();
    json request = json::parse(credentialFields());
    request["key_string"] = keyString;
    request["device_id"] = deviceId;
    request["platform"] = platform;
    request["app_version"] = appVersion_;
    request["client_nonce"] = nonce;
    const json payload = json::parse(post("/api/sdk/licenses/verify", request.dump()));
    requireSignedDecision(signingPublicKeyHex_, appId_, appVersion_, keyString, deviceId, nonce,
                          payload.value("valid", false), payload.value("reason", ""),
                          payload.value("server_time", 0LL), payload.value("nonce", ""),
                          payload.value("signature", ""));
    requireOk(payload);
    return payload.value("reason", "OK");
}

std::string Client::licenseStatus(const std::string& keyString) {
    const std::string nonce = generateNonceHex();
    json request = json::parse(credentialFields());
    request["key_string"] = keyString;
    request["app_version"] = appVersion_;
    request["client_nonce"] = nonce;
    const json payload = json::parse(post("/api/sdk/licenses/status", request.dump()));
    // No device_id is sent here, so the signed message binds an empty device.
    requireSignedDecision(signingPublicKeyHex_, appId_, appVersion_, keyString, "", nonce,
                          payload.value("valid", false), payload.value("reason", ""),
                          payload.value("server_time", 0LL), payload.value("nonce", ""),
                          payload.value("signature", ""));
    requireOk(payload);
    return payload.value("reason", "OK");
}

AuthResult Client::authenticate(const std::string& keyString,
                                const std::string& username,
                                const std::string& deviceId,
                                const std::string& platform) {
    if (isDebuggerAttached()) {
        throw AuthError("DEBUGGER_DETECTED", 403);
    }
    requireImageIntact();
    const std::string nonce = generateNonceHex();
    json request = json::parse(credentialFields());
    request["key_string"] = keyString;
    request["username"] = username;
    request["device_id"] = deviceId;
    request["platform"] = platform;
    request["app_version"] = appVersion_;
    request["client_nonce"] = nonce;

    const json payload = json::parse(post("/api/sdk/auth/login", request.dump()));
    requireOk(payload);
    if (payload.value("reason", "") != "AUTH_OK") {
        throw AuthError(payload.value("reason", "AUTH_FAILED"), 403);
    }
    if (payload.value("app_version", "") != appVersion_) {
        throw AuthError("OUTDATED_VERSION", 403);
    }
    if (payload.value("nonce", "") != nonce) {
        throw AuthError("NONCE_MISMATCH", 403);
    }

    const std::string sessionToken = payload.value("session_token", "");
    const long long serverTime = payload.value("server_time", 0LL);
    const std::string sig = payload.value("signature", "");
    if (!signingPublicKeyHex_.empty() &&
        !verifyEd25519Proof(signingPublicKeyHex_, appId_, appVersion_, sessionToken, deviceId, nonce,
                            serverTime, "AUTH_OK", sig)) {
        throw AuthError("INVALID_SERVER_SIGNATURE", 403);
    }

    AuthResult result;
    result.sessionToken = sessionToken;
    result.applicationId = payload.value("application_id", "");
    result.appId = payload.value("app_id", appId_);
    result.licenseKeyId = payload.value("license_key_id", "");
    result.deviceId = payload.value("device_id", deviceId);
    result.appVersion = payload.value("app_version", appVersion_);
    result.expiresAt = payload.value("expires_at", "");
    result.heartbeatIntervalSec = payload.value("heartbeat_interval_sec", 30);
    result.serverTime = serverTime;
    result.nonce = nonce;
    result.signature = sig;
    if (payload.contains("variables") && payload["variables"].is_object()) {
        for (auto it = payload["variables"].begin(); it != payload["variables"].end(); ++it) {
            if (it.value().is_string()) {
                result.variables[it.key()] = it.value().get<std::string>();
            }
        }
    }
    return result;
}

AuthResult Client::heartbeat(const std::string& sessionToken, const std::string& deviceId) {
    if (sessionToken.empty()) {
        throw AuthError("NO_SESSION_TOKEN", 403);
    }
    if (isDebuggerAttached()) {
        throw AuthError("DEBUGGER_DETECTED", 403);
    }
    requireImageIntact();
    const std::string nonce = generateNonceHex();
    json request = json::parse(credentialFields());
    request["session_token"] = sessionToken;
    request["device_id"] = deviceId;
    request["app_version"] = appVersion_;
    request["client_nonce"] = nonce;

    const json payload = json::parse(post("/api/sdk/auth/heartbeat", request.dump()));
    requireOk(payload);
    if (payload.value("app_version", "") != appVersion_) {
        throw AuthError("OUTDATED_VERSION", 403);
    }
    if (payload.value("nonce", "") != nonce) {
        throw AuthError("NONCE_MISMATCH", 403);
    }
    const long long serverTime = payload.value("server_time", 0LL);
    const std::string sig = payload.value("signature", "");
    if (!signingPublicKeyHex_.empty() &&
        !verifyEd25519Proof(signingPublicKeyHex_, appId_, appVersion_, sessionToken, deviceId, nonce,
                            serverTime, "OK", sig)) {
        throw AuthError("INVALID_SERVER_SIGNATURE", 403);
    }

    AuthResult result;
    result.sessionToken = sessionToken;
    result.applicationId = payload.value("application_id", "");
    result.appId = payload.value("app_id", appId_);
    result.deviceId = payload.value("device_id", deviceId);
    result.appVersion = payload.value("app_version", appVersion_);
    result.heartbeatIntervalSec = payload.value("heartbeat_interval_sec", 30);
    result.serverTime = serverTime;
    result.nonce = nonce;
    result.signature = sig;
    if (payload.contains("variables") && payload["variables"].is_object()) {
        for (auto it = payload["variables"].begin(); it != payload["variables"].end(); ++it) {
            if (it.value().is_string()) {
                result.variables[it.key()] = it.value().get<std::string>();
            }
        }
    }
    return result;
}

void Client::startMainPageScanner(const AuthResult& auth,
                                  std::function<void(const std::string& reason)> onFailure) {
    stopMainPageScanner();
    if (auth.sessionToken.empty() || auth.appVersion != appVersion_) {
        onFailure("LOGIN_BYPASS_DETECTED");
        return;
    }
    scannerRunning_.store(true);
    const int intervalSec = auth.heartbeatIntervalSec > 4 ? auth.heartbeatIntervalSec : 15;
    const std::string token = auth.sessionToken;
    const std::string device = auth.deviceId;

    scannerThread_ = std::thread([this, token, device, intervalSec, onFailure]() {
        while (scannerRunning_.load()) {
            for (int i = 0; i < intervalSec && scannerRunning_.load(); ++i) {
                std::this_thread::sleep_for(std::chrono::seconds(1));
            }
            if (!scannerRunning_.load()) break;
            try {
                heartbeat(token, device);
            } catch (const AuthError& err) {
                scannerRunning_.store(false);
                onFailure(err.reason);
                std::quick_exit(1);
            } catch (...) {
                scannerRunning_.store(false);
                onFailure("SCAN_CONNECTION_LOST");
                std::quick_exit(1);
            }
        }
    });
}

void Client::stopMainPageScanner() {
    scannerRunning_.store(false);
    if (scannerThread_.joinable()) {
        scannerThread_.join();
    }
}

std::string Client::validateSession(const std::string& sessionToken, const std::string& deviceId) {
    json body{{"session_token", sessionToken}, {"app_version", appVersion_}};
    if (!deviceId.empty()) body["device_id"] = deviceId;
    const json payload = json::parse(post("/api/sdk/auth/validate", body.dump()));
    requireOk(payload);
    return payload.value("reason", "OK");
}

std::string Client::validateDevice(const std::string& sessionToken, const std::string& deviceId) {
    const std::string nonce = generateNonceHex();
    const json body{{"app_id", appId_},
                    {"session_token", sessionToken},
                    {"device_id", deviceId},
                    {"app_version", appVersion_},
                    {"client_nonce", nonce}};
    const json payload = json::parse(post("/api/sdk/devices/validate", body.dump()));
    requireSignedDecision(signingPublicKeyHex_, appId_, appVersion_, sessionToken, deviceId, nonce,
                          payload.value("valid", false), payload.value("reason", ""),
                          payload.value("server_time", 0LL), payload.value("nonce", ""),
                          payload.value("signature", ""));
    requireOk(payload);
    return payload.value("reason", "OK");
}

}  // namespace akash
