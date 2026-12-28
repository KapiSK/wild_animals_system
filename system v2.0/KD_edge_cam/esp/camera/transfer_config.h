#pragma once

// Optional private overrides (do not commit this file with real credentials).
#if __has_include("transfer_secrets.h")
#include "transfer_secrets.h"
#endif

#ifndef CAMERA_WIFI_PASSWORD
#define CAMERA_WIFI_PASSWORD "wakaW1sat0"
#endif

// 撮影照明: 0 = 強制消灯、1 = CdS自動判定、2 = 撮影中のみ強制点灯（実験用）。
#ifndef CAMERA_FLASH_ENABLED
#define CAMERA_FLASH_ENABLED 2
#endif
static_assert(CAMERA_FLASH_ENABLED == 0 || CAMERA_FLASH_ENABLED == 1 ||
              CAMERA_FLASH_ENABLED == 2,
              "CAMERA_FLASH_ENABLED must be 0 (off), 1 (auto) or 2 (on)");

#define CAMERA_TRANSPORT_HTTP 0
#define CAMERA_TRANSPORT_FTP 1
#define CAMERA_TRANSPORT_SFTP 2
#ifndef CAMERA_TRANSFER_MODE
#ifdef CAMERA_USE_FTP
// Preserve explicitly configured older firmware settings.
#define CAMERA_TRANSFER_MODE CAMERA_USE_FTP
#else
#define CAMERA_TRANSFER_MODE CAMERA_TRANSPORT_FTP
#endif
#endif
#if CAMERA_TRANSFER_MODE < 0 || CAMERA_TRANSFER_MODE > 2
#error "CAMERA_TRANSFER_MODE must be 0 (HTTP), 1 (FTP), or 2 (SFTP)"
#endif
#ifndef CAMERA_SFTP_PORT
#define CAMERA_SFTP_PORT 22
#endif
#ifndef CAMERA_SFTP_USER
#define CAMERA_SFTP_USER "camera-upload"
#endif
#ifndef CAMERA_SFTP_HOST_FINGERPRINT
#define CAMERA_SFTP_HOST_FINGERPRINT "SHA256:fQlXIyT7FawnZd6Q5m3Hhw3IJCxaO/oqK2w7PQOYlmU" // SHA256:... of the Pi ED25519 host key.
#endif
#ifndef CAMERA_SFTP_KEY_PATH
#define CAMERA_SFTP_KEY_PATH "/ssh/camera_ed25519"
#endif
#ifndef CAMERA_SFTP_KEY_PASSPHRASE
#define CAMERA_SFTP_KEY_PASSPHRASE "wakaW1sat0"
#endif
#ifndef CAMERA_SFTP_REMOTE_ROOT
#define CAMERA_SFTP_REMOTE_ROOT "/transfer"
#endif
#ifndef CAMERA_FTP_PORT
#define CAMERA_FTP_PORT 2121
#endif
#ifndef CAMERA_FTP_USER
#define CAMERA_FTP_USER "camera"
#endif
#ifndef CAMERA_FTP_PASSWORD
#define CAMERA_FTP_PASSWORD "wakaW1sat0" // Set in transfer_secrets.h; match the shared account in FTP_ACCOUNTS.
#endif
