# AKASH AUTH C++ client

Requires libcurl and nlohmann/json. Link with `-lcurl`.

```cpp
#include "akash_auth_client.h"
#include <iostream>

int main() {
    akash::Client client("http://localhost:8000", "app_...", "");  // secret only in server builds
    try {
        client.verifyLicense("AKSH-XXXX-XXXX-XXXX-XXXX", "stable-device-id");
        auto result = client.authenticate("AKSH-XXXX-XXXX-XXXX-XXXX", "user", "stable-device-id");
        client.validateSession(result.sessionToken);
        client.validateDevice(result.sessionToken, "stable-device-id");
        std::cout << "Authenticated: " << result.applicationId << '\n';
    } catch (const akash::AuthError& error) {
        std::cerr << error.reason << '\n';
        return 1;
    }
}
```

Fail closed on any `AuthError`. Store the session token in an OS-secure store, not a plaintext file.
