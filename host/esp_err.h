// replaybench host shim — ESP-IDF error type.
#pragma once
typedef int esp_err_t;
#ifndef ESP_OK
#define ESP_OK 0
#define ESP_FAIL -1
#endif
