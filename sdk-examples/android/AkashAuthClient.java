package com.akash.auth;

import android.content.Context;
import android.provider.Settings;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

import org.json.JSONObject;

import java.io.IOException;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.RequestBody;
import okhttp3.Response;

/**
 * AKASH AUTH Android client (akash-auth/v1).
 * Call every method from a background thread, never the main thread.
 * Do not ship APP_SECRET inside an APK.
 */
public final class AkashAuthClient {
    public static final class AuthException extends Exception {
        public final String reason;
        public final int statusCode;

        public AuthException(String reason, int statusCode) {
            super("AKASH AUTH failed: " + reason);
            this.reason = reason;
            this.statusCode = statusCode;
        }
    }

    public static final class AuthResult {
        public final String sessionToken;
        public final String applicationId;
        public final String licenseKeyId;
        public final String deviceId;
        public final String expiresAt;

        private AuthResult(JSONObject json) throws Exception {
            this.sessionToken = json.getString("session_token");
            this.applicationId = json.getString("application_id");
            this.licenseKeyId = json.getString("license_key_id");
            this.deviceId = json.getString("device_id");
            this.expiresAt = json.getString("expires_at");
        }
    }

    private static final MediaType JSON = MediaType.get("application/json; charset=utf-8");

    private final OkHttpClient http;
    private final String apiUrl;
    private final String appId;

    public AkashAuthClient(@NonNull String apiUrl, @NonNull String appId) {
        this.apiUrl = apiUrl.replaceAll("/+$", "");
        this.appId = appId;
        this.http = new OkHttpClient.Builder().callTimeout(10, TimeUnit.SECONDS).build();
    }

    /** Stable device identifier for this installation. */
    @NonNull
    public static String deviceId(@NonNull Context context) {
        String androidId = Settings.Secure.getString(
                context.getContentResolver(), Settings.Secure.ANDROID_ID);
        return androidId == null || androidId.isEmpty() ? "android-unknown-device" : androidId;
    }

    private JSONObject post(@NonNull String path, @NonNull JSONObject payload)
            throws AuthException {
        Request request = new Request.Builder()
                .url(apiUrl + path)
                .post(RequestBody.create(payload.toString(), JSON))
                .build();
        try (Response response = http.newCall(request).execute()) {
            String body = response.body() == null ? "" : response.body().string();
            if (!response.isSuccessful()) {
                throw new AuthException("HTTP_" + response.code(), response.code());
            }
            JSONObject json = new JSONObject(body);
            String reason = json.optString("reason", "");
            if (json.has("valid") && !json.getBoolean("valid")) {
                throw new AuthException(reason, 403);
            }
            if (!reason.isEmpty() && !reason.equals("OK") && !reason.equals("AUTH_OK")
                    && !json.has("valid")) {
                throw new AuthException(reason, 403);
            }
            return json;
        } catch (IOException error) {
            throw new AuthException("NETWORK_ERROR", 0);
        } catch (Exception error) {
            if (error instanceof AuthException) {
                throw (AuthException) error;
            }
            throw new AuthException("INVALID_RESPONSE", 0);
        }
    }

    private JSONObject credentials() throws Exception {
        JSONObject json = new JSONObject();
        json.put("app_id", appId);
        return json;
    }

    @NonNull
    public JSONObject verifyApplication() throws AuthException {
        try {
            return post("/api/sdk/apps/verify", credentials());
        } catch (AuthException error) {
            throw error;
        } catch (Exception error) {
            throw new AuthException("INVALID_REQUEST", 0);
        }
    }

    @NonNull
    public JSONObject verifyLicense(@NonNull String keyString, @NonNull String deviceId,
                                    @Nullable String appVersion) throws AuthException {
        try {
            JSONObject payload = credentials();
            payload.put("key_string", keyString);
            payload.put("device_id", deviceId);
            payload.put("platform", "android");
            if (appVersion != null) {
                payload.put("app_version", appVersion);
            }
            return post("/api/sdk/licenses/verify", payload);
        } catch (AuthException error) {
            throw error;
        } catch (Exception error) {
            throw new AuthException("INVALID_REQUEST", 0);
        }
    }

    @NonNull
    public AuthResult authenticate(@NonNull String keyString, @NonNull String username,
                                   @NonNull String deviceId, @Nullable String appVersion)
            throws AuthException {
        try {
            JSONObject payload = credentials();
            payload.put("key_string", keyString);
            payload.put("username", username);
            payload.put("device_id", deviceId);
            payload.put("platform", "android");
            if (appVersion != null) {
                payload.put("app_version", appVersion);
            }
            // Single-use anti-replay nonce: required by the server, fresh per login.
            payload.put("client_nonce", UUID.randomUUID().toString());
            JSONObject json = post("/api/sdk/auth/login", payload);
            return new AuthResult(json);
        } catch (AuthException error) {
            throw error;
        } catch (Exception error) {
            throw new AuthException("INVALID_RESPONSE", 0);
        }
    }

    @NonNull
    public JSONObject validateSession(@NonNull String sessionToken) throws AuthException {
        try {
            JSONObject payload = new JSONObject();
            payload.put("session_token", sessionToken);
            return post("/api/sdk/auth/validate", payload);
        } catch (AuthException error) {
            throw error;
        } catch (Exception error) {
            throw new AuthException("INVALID_REQUEST", 0);
        }
    }

    @NonNull
    public JSONObject validateDevice(@NonNull String sessionToken, @NonNull String deviceId)
            throws AuthException {
        try {
            JSONObject payload = new JSONObject();
            payload.put("session_token", sessionToken);
            payload.put("device_id", deviceId);
            payload.put("platform", "android");
            return post("/api/sdk/devices/validate", payload);
        } catch (AuthException error) {
            throw error;
        } catch (Exception error) {
            throw new AuthException("INVALID_REQUEST", 0);
        }
    }
}
