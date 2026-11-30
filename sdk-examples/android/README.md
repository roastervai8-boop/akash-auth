# AKASH AUTH Android client

Drop `AkashAuthClient.java` into `app/src/main/java/com/akash/auth/`. Requires OkHttp and AndroidX annotations.

```java
new Thread(() -> {
    try {
        AkashAuthClient client = new AkashAuthClient("http://localhost:8000", "app_...");
        String device = AkashAuthClient.deviceId(context);
        client.verifyLicense("AKSH-XXXX-XXXX-XXXX-XXXX", device, "1.0.0");
        AkashAuthClient.AuthResult auth = client.authenticate(
                "AKSH-XXXX-XXXX-XXXX-XXXX", "user", device, "1.0.0");
        client.validateSession(auth.sessionToken);
        client.validateDevice(auth.sessionToken, device);
    } catch (AkashAuthClient.AuthException error) {
        // deny access and show error.reason
    }
}).start();
```

Never put APP_SECRET in an APK. Store the session token in encrypted SharedPreferences. Use HTTPS for non-local deployments.
