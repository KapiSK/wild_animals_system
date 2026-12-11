#ifndef KD_ANALOG_CONFIG_H
#define KD_ANALOG_CONFIG_H

/* mV. ADC reference is regulated VDD; set this to the measured supply. */
#ifndef ADC_VDD_MV
#define ADC_VDD_MV 3300UL
#endif
/* Measure the idle output after warm-up to calibrate each sensor. */
#ifndef PIR_CENTER_MV
#define PIR_CENTER_MV 1100UL
#endif
#ifndef PIR_THRESHOLD_MV
#define PIR_THRESHOLD_MV 220UL
#endif
#ifndef PIR_CONFIRM_SAMPLES
#define PIR_CONFIRM_SAMPLES 3
#endif
#define PIR_WARMUP_SECONDS 35
#define CAMERA_BOOT_MS 3000
#define CAMERA_TIMEOUT_TICKS 1800 /* 100 ms ticks after boot guard */
#define COOLDOWN_WDT_CYCLES 105 /* nominal 2 s each */

#if ADC_VDD_MV < 3000 || ADC_VDD_MV > 3600
#error "Use a regulated 3.0..3.6 V common supply"
#endif
#if PIR_THRESHOLD_MV < 1 || PIR_THRESHOLD_MV >= PIR_CENTER_MV
#error "Threshold must be positive and below center"
#endif
#if PIR_CENTER_MV + PIR_THRESHOLD_MV >= ADC_VDD_MV
#error "Upper threshold must be below ADC reference"
#endif
#if PIR_CONFIRM_SAMPLES < 1 || PIR_CONFIRM_SAMPLES > 255
#error "Confirmation count must be 1..255"
#endif
#define ADC_COUNTS(mv) (((mv) * 1023UL + ADC_VDD_MV / 2UL) / ADC_VDD_MV)
#define PIR_LOW_COUNTS ADC_COUNTS(PIR_CENTER_MV - PIR_THRESHOLD_MV)
#define PIR_HIGH_COUNTS ADC_COUNTS(PIR_CENTER_MV + PIR_THRESHOLD_MV)
#endif
