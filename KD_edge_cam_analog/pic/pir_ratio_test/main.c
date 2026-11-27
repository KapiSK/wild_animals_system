/* PIC16LF18313 + EKMC2606812K standalone analog ratio test.
 * RA0 stays LOW; RA4 marks the observation window; RA5 displays the result.
 * Build separately from ../main.c. No interrupts and no ESP power cycle.
 */
#include <xc.h>
#include <stdint.h>
#include "../config.h"
#define _XTAL_FREQ 1000000UL

#pragma config FEXTOSC = OFF, RSTOSC = HFINT1, CLKOUTEN = OFF
#pragma config CSWEN = ON, FCMEN = OFF
#pragma config MCLRE = ON, PWRTE = ON, WDTE = ON
#pragma config LPBOREN = OFF, BOREN = ON, BORV = LOW
#pragma config PPS1WAY = ON, STVREN = ON, DEBUG = OFF
#pragma config WRT = OFF, LVP = ON, CP = OFF, CPD = OFF

#ifndef PIR_THRESHOLD_PERCENT
#define PIR_THRESHOLD_PERCENT 10UL
#endif
#ifndef PIR_WINDOW_MS
#define PIR_WINDOW_MS 3000UL
#endif
#ifndef PIR_SAMPLE_MS
#define PIR_SAMPLE_MS 10UL
#endif
#if PIR_THRESHOLD_PERCENT < 1 || PIR_THRESHOLD_PERCENT > 100
#error "Ratio must be 1..100 percent"
#endif
#if PIR_SAMPLE_MS < 2 || PIR_SAMPLE_MS > 100
#error "Sample interval must be 2..100 ms"
#endif
#if PIR_WINDOW_MS < PIR_SAMPLE_MS || PIR_WINDOW_MS > 10000
#error "Window must be between one sample and 10000 ms"
#endif
#if PIR_WINDOW_MS % PIR_SAMPLE_MS != 0
#error "Window must contain a whole number of samples"
#endif
#define SAMPLE_COUNT (PIR_WINDOW_MS / PIR_SAMPLE_MS)
#define REQUIRED_COUNT ((SAMPLE_COUNT * PIR_THRESHOLD_PERCENT + 99UL) / 100UL)
/* Fosc/4 = 250 kHz, prescaler 1:1; each tick is 4 us. */
#define SAMPLE_TICKS (PIR_SAMPLE_MS * 250UL)

/* Inspect after the window in a supported debugger. No serial output. */
volatile uint16_t adc_last, adc_min, adc_max;
volatile uint16_t outside_count, sample_count;
volatile uint8_t timing_overrun;

static void wait_ms(uint16_t ms) {
    while (ms--) { CLRWDT(); __delay_ms(1); }
}

static void blink(uint8_t count, uint16_t on_ms) {
    while (count--) {
        LATA = 0x20;
        wait_ms(on_ms);
        LATA = 0;
        wait_ms(200);
    }
}

static uint16_t read_pir(void) {
    uint16_t sample;
    ADCON0bits.ADON = 1;
    __delay_us(50);
    ADCON0bits.GO_nDONE = 1;
    /* A stuck conversion is recovered by WDT reset. */
    while (ADCON0bits.GO_nDONE) {}
    sample = ((uint16_t)ADRESH << 8) | ADRESL;
    ADCON0bits.ADON = 0;
    adc_last = sample;
    return sample;
}

static uint8_t outside(uint16_t sample) {
    return sample <= PIR_LOW_COUNTS || sample >= PIR_HIGH_COUNTS;
}

static uint16_t timer_now(void) {
    uint8_t hi, lo;
    do { hi = TMR1H; lo = TMR1L; } while (hi != TMR1H);
    return ((uint16_t)hi << 8) | lo;
}

static void observe(void) {
    uint16_t deadline = (uint16_t)SAMPLE_TICKS;
    uint16_t now, sample;
    sample_count = outside_count = 0;
    adc_min = 1023;
    adc_max = 0;
    timing_overrun = 0;
    T1CON = 0;
    TMR1H = TMR1L = 0;
    LATA = 0x10;
    T1CON = 0x01; /* Fosc/4, 1:1, enabled; gate disabled in init */
    while (sample_count < SAMPLE_COUNT) {
        do { now = timer_now(); CLRWDT(); }
        while ((int16_t)(now - deadline) < 0);
        if ((uint16_t)(now - deadline) >= SAMPLE_TICKS) {
            timing_overrun = 1;
            break;
        }
        sample = read_pir();
        if (sample < adc_min) adc_min = sample;
        if (sample > adc_max) adc_max = sample;
        if (outside(sample)) outside_count++;
        sample_count++;
        /* Include ADC and bookkeeping time in the missed-deadline check. */
        if ((uint16_t)(timer_now() - deadline) >= SAMPLE_TICKS) {
            timing_overrun = 1;
            break;
        }
        deadline += (uint16_t)SAMPLE_TICKS;
    }
    T1CON = 0;
    LATA = 0;
}

void main(void) {
    uint8_t second;
    INTCON = 0;
    LATA = 0;
    ANSELA = 0x04;
    TRISA = 0x0e;
    WPUA = 0;
    CM1CON0 = 0;
    ADCON0 = 0x08;
    ADCON1 = 0x80; /* right justified, Fosc/2, VDD/VSS reference */
    WDTCONbits.WDTPS = 11;
    T1CON = T1GCON = 0;
    blink(3, 200);
    for (second = 0; second < PIR_WARMUP_SECONDS; second++) wait_ms(1000);
    for (;;) {
        /* Re-arm only after a sample strictly inside the voltage window.
         * An out-of-range signal at startup or after display cannot retrigger.
         */
        while (outside(read_pir())) wait_ms(PIR_SAMPLE_MS);
        do { wait_ms(PIR_SAMPLE_MS); } while (!outside(read_pir()));
        observe();
        if (timing_overrun) blink(5, 100);
        else if (outside_count >= REQUIRED_COUNT) blink(1, 1000);
        else blink(2, 100);
    }
}
