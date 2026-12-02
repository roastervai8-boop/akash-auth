#ifndef AKASH_AUTH_CLIENT_H
#define AKASH_AUTH_CLIENT_H

#include "akash_anti_crack.h"

#include <atomic>
#include <functional>
#include <map>
#include <stdexcept>
#include <string>
#include <thread>

namespace akash {

struct AuthResult {
    std::string sessionToken;
    std::string applicationId;
    std::string appId;
    std::string licenseKeyId;
    std::string deviceId;
    std::string appVersion;
    std::string expiresAt;
    int heartbeatIntervalSec = 30;
    long long serverTime = 0;
    std::string nonce;
    std::string signature;
    std::map<std::string, std::string> variables;
};

class AuthError : public std::runtime_error {
public:
    AuthError(const std::string& reason, long statusCode);
    std::string reason;
    long statusCode;
};

class Client {
public:
    Client(std::string apiUrl,
           std::string appId,
           std::string appVersion = "1.0.0",
           std::string signingPublicKeyHex = "",
           std::string appSecret = "");
    ~Client();

    std::string verifyApplication();
    std::string verifyLicense(const std::string& keyString,
                              const std::string& deviceId,
                              const std::string& platform = "windows");
    std::string licenseStatus(const std::string& keyString);
    AuthResult authenticate(const std::string& keyString,
                            const std::string& username,
                            const std::string& deviceId,
                            const std::string& platform = "windows");
    AuthResult heartbeat(const std::string& sessionToken, const std::string& deviceId);
    std::string validateSession(const std::string& sessionToken, const std::string& deviceId = "");
    std::string validateDevice(const std::string& sessionToken, const std::string& deviceId);

    // Main-page anti-bypass scanner: runs /api/sdk/auth/heartbeat continuously on a background
    // thread and invokes onFailure(reason) + terminates if version changes, key is banned, or
    // login was bypassed without a valid server session.
    void startMainPageScanner(const AuthResult& auth,
                              std::function<void(const std::string& reason)> onFailure);
    void stopMainPageScanner();

    static bool verifyEd25519Proof(const std::string& signingPublicKeyHex,
                                   const std::string& appId,
                                   const std::string& appVersion,
                                   const std::string& sessionToken,
                                   const std::string& deviceId,
                                   const std::string& nonce,
                                   long long serverTime,
                                   const std::string& status,
                                   const std::string& signatureHex);

    // Signed-decision verifier (manifest v1.3.0). Every decision endpoint
    // (apps/verify, licenses/verify, licenses/status, devices/validate)
    // returns server_time + echoed nonce + an Ed25519 signature over
    // app_id|app_version|subject|device_id|nonce|server_time|{0|1}:{reason}.
    // Throws AuthError(UNSIGNED_DECISION / INVALID_SERVER_SIGNATURE /
    // STALE_SERVER_TIME / NONCE_MISMATCH) instead of trusting valid=true.
    static void requireSignedDecision(const std::string& signingPublicKeyHex,
                                      const std::string& appId,
                                      const std::string& appVersion,
                                      const std::string& subject,
                                      const std::string& deviceId,
                                      const std::string& sentNonce,
                                      bool valid,
                                      const std::string& reason,
                                      long long serverTime,
                                      const std::string& echoedNonce,
                                      const std::string& signatureHex);

private:
    std::string post(const std::string& path, const std::string& body);
    std::string credentialFields() const;
    static std::string generateNonceHex();

    std::string apiUrl_;
    std::string appId_;
    std::string appVersion_;
    std::string signingPublicKeyHex_;
    std::string appSecret_;
    std::atomic<bool> scannerRunning_{false};
    std::thread scannerThread_;
};

}  // namespace akash

#endif
