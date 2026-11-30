#ifndef AKASH_AUTH_CLIENT_H
#define AKASH_AUTH_CLIENT_H

#include <stdexcept>
#include <string>

namespace akash {

struct AuthResult {
    std::string sessionToken;
    std::string applicationId;
    std::string licenseKeyId;
    std::string deviceId;
    std::string expiresAt;
};

class AuthError : public std::runtime_error {
public:
    AuthError(const std::string& reason, long statusCode);
    std::string reason;
    long statusCode;
};

class Client {
public:
    Client(std::string apiUrl, std::string appId, std::string appSecret = "");

    std::string verifyApplication();
    std::string verifyLicense(const std::string& keyString,
                              const std::string& deviceId,
                              const std::string& platform = "cpp",
                              const std::string& appVersion = "1.0.0");
    std::string licenseStatus(const std::string& keyString);
    AuthResult authenticate(const std::string& keyString,
                            const std::string& username,
                            const std::string& deviceId,
                            const std::string& platform = "cpp",
                            const std::string& appVersion = "1.0.0");
    std::string validateSession(const std::string& sessionToken);
    std::string validateDevice(const std::string& sessionToken, const std::string& deviceId);

private:
    std::string post(const std::string& path, const std::string& body);
    std::string credentialFields() const;

    std::string apiUrl_;
    std::string appId_;
    std::string appSecret_;
};

}  // namespace akash

#endif
