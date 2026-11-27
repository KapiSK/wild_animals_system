/* PIC16LF18313 / XC8. Analog PaPIRs controller; ESP firmware is shared. */
#include <xc.h>
#include <stdint.h>
#include "config.h"
#define _XTAL_FREQ 1000000UL

#pragma config FEXTOSC = OFF, RSTOSC = HFINT1, CLKOUTEN = OFF
#pragma config CSWEN = ON, FCMEN = OFF
#pragma config MCLRE = ON, PWRTE = ON, WDTE = ON
#pragma config LPBOREN = OFF, BOREN = ON, BORV = LOW
#pragma config PPS1WAY = ON, STVREN = ON, DEBUG = OFF
#pragma config WRT = OFF, LVP = ON, CP = OFF, CPD = OFF

#define POWER LATAbits.LATA0
#define DONE PORTAbits.RA1
#define SIGNAL LATAbits.LATA4
#define LED LATAbits.LATA5

static void delay_ms(uint16_t ms) {
    while (ms--) {
        CLRWDT();
        __delay_ms(1);
    }
}

static void sleep_tick(void) {
    CLRWDT();
    SLEEP();
    NOP();
    CLRWDT();
}

static uint16_t read_pir(void) {
    uint16_t sample;
    ADCON0bits.ADON = 1;
    __delay_us(50); /* acquisition; verify with actual source impedance */
    ADCON0bits.GO_nDONE = 1;
    /* Do not clear WDT here: a stuck ADC must reset the controller. */
    while (ADCON0bits.GO_nDONE) {}
    sample = ((uint16_t)ADRESH << 8) | ADRESL;
    ADCON0bits.ADON = 0;
    return sample;
}

static void camera_cycle(void) {
    uint16_t tick;
    /* DONE remains an input, with an external pulldown, even during power-off.
       This avoids contention while the ESP supply capacitors discharge. */
    CLRWDT();
    WDTCONbits.WDTPS = 11; /* nominal 2 seconds */
    POWER = 1;
    SIGNAL = 1;
    LED = 1;
    delay_ms(CAMERA_BOOT_MS);
    for (tick = 0; tick < CAMERA_TIMEOUT_TICKS; ++tick) {
        if (DONE) break;
        delay_ms(100);
        if (tick % 5 == 0) LED ^= 1;
    }
    SIGNAL = 0;
    POWER = 0;
    LED = 0;
    for (tick = 0; tick < COOLDOWN_WDT_CYCLES; ++tick) sleep_tick();
    CLRWDT();
    WDTCONbits.WDTPS = 5; /* nominal 32 ms sampling sleep */
}

void main(void) {
    uint8_t hits = 0;
    uint8_t second;
    uint16_t sample;
    /* HFINT1 reset clock is 1 MHz. All interrupts stay disabled. */
    INTCON = 0;
    LATA = 0;
    ANSELA = 0x04; /* RA2/ANA2 only */
    TRISA = 0x0e; /* RA1 DONE, RA2 PIR, RA3 MCLR */
    WPUA = 0;
    CM1CON0 = 0;
    ADCON0 = 0x08; /* CHS=2 (ANA2), ADC off */
    ADCON1 = 0x80; /* right justified, Fosc/2, Vref+=VDD, Vref-=VSS */
    WDTCONbits.WDTPS = 11;
    for (second = 0; second < PIR_WARMUP_SECONDS; ++second) {
        LED = 1;
        delay_ms(50);
        LED = 0;
        delay_ms(950);
    }
    CLRWDT();
    WDTCONbits.WDTPS = 5;
    for (;;) {
        sleep_tick();
        sample = read_pir();
        if (sample <= PIR_LOW_COUNTS || sample >= PIR_HIGH_COUNTS) {
            if (++hits >= PIR_CONFIRM_SAMPLES) {
                camera_cycle();
                hits = 0;
            }
        } else {
            hits = 0;
        }
    }
}
